"""Local project worker. One pinned project per native window.

The CLI imports a local fixture or approves a specific reviewed version.
The editor can only read, edit, render and export that project. Neither the
store location nor the project ID is taken from the editor message.
"""
import argparse
import base64
from collections import ChainMap
from hashlib import sha256
import json
from io import BytesIO
import os
from pathlib import Path
import select
import shutil
import sys
from zipfile import ZipFile

from project_inputs import render_inputs
from project_paths import TEXT_SUFFIXES, UnsafeProject, ensure_render_paths, validate_paths
from project_store import Store, StaleVersion, manifest_digest


class SupersededPreview(StaleVersion):
    """A newer local save arrived while TeX was working on this file."""


def from_snapshot(store, snapshot, *, root=None):
    """Pin a complete phase 1 Git snapshot. Import alone grants no trust."""
    return store.create(snapshot.files, root, upstream={
        "branch": snapshot.branch, "commit": snapshot.commit, "tree": snapshot.tree})


def _encode(data):
    return base64.b64encode(data).decode("ascii")


def _visible(inputs):
    # Images stay in the store. Their names are enough for editor hit targets
    # and for generating non-conflicting names when replacing a figure.
    return {p: data.decode("utf-8") if p.endswith(TEXT_SUFFIXES) else ""
            for p, data in inputs.items()}


def _patch(changes, *, allow_delete=False):
    if not isinstance(changes, dict):
        raise ValueError("Expected explicit file changes.")
    ensure_render_paths(changes)
    result = {}
    for name, value in changes.items():
        if value is None and allow_delete:
            result[name] = None
        elif not isinstance(value, str):
            raise ValueError(f"Invalid change for {name!r}")
        elif name.endswith(TEXT_SUFFIXES):
            result[name] = value.encode("utf-8")
        else:
            result[name] = base64.b64decode(value, validate=True)
    return result


def _info(state):
    return dict(version=state.version, generation=state.generation, root=state.root,
                active=state.active, pending=bool(state.pending), manifest=state.manifest)


def _additions(state, changes, added):
    if not isinstance(added, list):
        raise ValueError("Expected an explicit list of new files.")
    validate_paths([*state.files, *added])
    if any(changes.get(path) is None for path in added):
        raise ValueError("A new file has no content.")
    if set(changes).difference(state.files) != set(added):
        raise ValueError("Confirm newly added files before saving.")


def _paired_edit(store, head, version, message):
    """Bind a speculative render to one exact, existing source replacement.

    The save can land before, during or after typesetting. The editor also
    waits for its own successful save receipt with this same manifest.
    """
    active = message["active"]
    changes = message["changes"]
    if (type(version) is not int or head.version not in (version,version+1) or
            not isinstance(active,str) or not active.endswith(".tex") or
            not isinstance(changes,dict) or changes.keys()!={active} or
            not isinstance(changes[active],str) or message.get("additions")):
        raise StaleVersion("Cannot pair this preview with a local save.")
    base = head if head.version==version else store.read(head.project_id,version)
    if not base.trusted or base.draft is not None or active not in base.hashes:
        raise UnsafeProject("Invalid local edit baseline.")
    hashes = base.hashes.copy()
    hashes[active] = sha256(changes[active].encode()).hexdigest()
    if hashes==base.hashes:
        raise StaleVersion("No edited source for this preview.")
    expected = manifest_digest(hashes)
    if head.version!=version and not _matches_save(head,base,active,expected):
        raise StaleVersion("The saved project differs from the requested preview.")
    return base,expected


def _matches_save(head,base,active,expected):
    return (head.version==base.version+1 and head.generation==base.generation+1 and
            head.root==base.root and head.receipt==base.receipt and head.active==active and
            head.draft is None and head.manifest==expected)


def request(store, project_id, message, *, session=None):
    op = message["op"]
    state = store.read(project_id)
    if not state.trusted:
        raise UnsafeProject("Review and trust this exact project version before opening it.")
    if op == "open":
        # A broken dependency must not lock the author out of the source.
        try:
            visible = _visible(render_inputs(state.files, state.root, state.active))
        except (UnsafeProject, UnicodeError):
            visible = _visible({p: state.files[p] for p in (state.root, state.active)})
        return dict(_info(state), files=visible, draft=state.draft)

    version = message["version"]
    if op == "recovery":
        # The editor may have typed over an older revision. Build its rescue
        # ZIP from that exact snapshot, without touching disk or HEAD.
        base = store.read(project_id, version)
        if not base.trusted:
            raise UnsafeProject("Cannot recover an untrusted version.")
        changes = _patch(message["changes"], allow_delete=True)
        _additions(base, changes, message["additions"])
        active, draft = message["active"], message["draft"]
        files = ChainMap(changes, base.files)
        if draft is not None:
            if not isinstance(draft, str) or active not in files or not active.endswith((".tex", ".bib")):
                raise ValueError("Invalid recovery draft.")
            changes[active] = draft.encode()
        output = BytesIO()
        with ZipFile(output, "w") as archive:
            for name in files:
                data = files[name]
                if data is not None:
                    archive.writestr(name, data)
        return {"bytes": _encode(output.getvalue())}
    expected = None
    if op=="render" and message.get("pairedSave") is True:
        state,expected = _paired_edit(store,state,version,message)
    if type(version) is not int or version != state.version:
        raise StaleVersion("This project changed in another window. Reopen before continuing.")
    if op == "save":
        changes = _patch(message["changes"], allow_delete=True)
        _additions(state, changes, message.get("additions"))
        return _info(store.save(project_id, version, changes, active=message["active"],
                                draft=message["draft"]))
    if op == "archive":
        return {"bytes": _encode(store.archive(project_id, version))}
    if op not in ("render", "pdf"):
        raise ValueError("Unexpected project operation")
    if (type(message.get("revision")) is not int or message["revision"] < 0
            or not isinstance(message.get("visible"), list)
            or not isinstance(message.get("active"), str)
            or not message["active"].endswith((".tex", ".bib"))):
        raise ValueError("Invalid preview revision or active source.")
    ensure_render_paths(message["visible"])

    # A preview may contain unapplied equation, style or comment changes.
    # Overlay these in memory only. Materialize just the referenced inputs
    # in the renderer's disposable directories, including large local images.
    from project import render_project
    active = message["active"]
    changes = _patch(message["changes"])
    _additions(state, changes, message.get("additions", []))
    proposed = ChainMap(changes, state.files)
    inputs = render_inputs(proposed, state.root, active)
    files = {p: data.decode("utf-8") if p.endswith(TEXT_SUFFIXES) else _encode(data)
             for p, data in inputs.items()}
    project = dict(root=state.root, active=active, files=files, previous=message.get("previous"))
    if op=="render" and message.get("shiftMaps") is True:
        project["shiftMaps"] = True
    result = render_project(project, files[active], pdf=op == "pdf",
                            session=session if op == "render" else None)
    current = store.read(project_id)
    if not current.trusted:
        raise UnsafeProject("Inputs changed during typesetting. Review them before reopening.")
    if expected and (current.version==state.version or _matches_save(current,state,active,expected)):
        result["pairedSave"] = dict(version=version+1,manifest=expected)
    elif expected or state.generation != current.generation:
        if (session and op=="render" and active==current.active and
                state.root==current.root and state.receipt==current.receipt and
                state.hashes.keys()==current.hashes.keys() and
                all(n==active or state.hashes[n]==current.hashes[n] for n in state.hashes)):
            raise SupersededPreview("Newer text saved during typesetting. Refresh the page.")
        raise StaleVersion("Project inputs changed during typesetting. Refresh the page.")
    if op == "pdf":
        return {"bytes": _encode(result)}
    # Source edits can introduce a reference to a previously unused input.
    missing = set(files).difference(message["visible"])
    return dict(result, revision=message["revision"],
                extra=_visible({path: inputs[path] for path in missing}))


def _render_reply(store, project_id, line, session):
    try:
        message = json.loads(line.decode("utf-8"))
        if not isinstance(message, dict) or message.get("op") != "render":
            raise ValueError("The preview worker accepts only render requests.")
        result = request(store, project_id, message, session=session)
        return json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()
    except Exception as error:
        # Never return stale pages. For overlapping local typing only, keep
        # the compiler. The next request still rechecks trust, version, all
        # inputs and the exact source prefixes before it can resume.
        if not isinstance(error, SupersededPreview):
            session.close()
        return json.dumps({"error": str(error) or "Local project operation failed."},
                          separators=(",", ":")).encode()


def _save_reply(store, project_id, line):
    try:
        message = json.loads(line.decode("utf-8"))
        if not isinstance(message, dict) or message.get("op") != "save":
            raise ValueError("The save worker accepts only save requests.")
        # Each save reopens the current snapshot. Keep no in-memory project
        # state that could bypass a version check after a sync or external edit.
        result = request(store, project_id, message)
        return json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()
    except Exception as error:
        return json.dumps({"error": str(error) or "Local save failed."},
                          separators=(",", ":")).encode()


def serve(store, project_id, reader, writer, *, saves=False):
    """One project and one operation per private pipe owned by the window."""
    session = None
    if not saves:
        from checkpoint import Session
        session = Session()
    line = bytearray()
    try:
        while True:
            if session and session.tmp and not select.select([reader], [], [], 300)[0]:
                session.close()
                continue
            # read1 consumes one available chunk. Buffered readline could
            # hide the next request from select if two arrive together.
            chunk = reader.read1(65536)
            if not chunk:
                return
            for part in chunk.splitlines(keepends=True):
                line.extend(part)
                if not line.endswith(b"\n"):
                    continue
                body = (_save_reply(store, project_id, line) if saves else
                        _render_reply(store, project_id, line, session))
                line.clear()
                writer.write(f"{len(body)}\n".encode("ascii"))
                writer.write(body)
                writer.flush()
                del body
    finally:
        if session:
            session.close()


def _tex_path():
    # A standalone Mac worker may inherit only /usr/bin:/bin. Respect the
    # selected engine and never change the separate Git worker's path.
    if (sys.platform == "darwin" and not shutil.which("xelatex")
            and os.access("/Library/TeX/texbin/xelatex", os.X_OK)):
        os.environ["PATH"] = "/Library/TeX/texbin:" + (os.environ.get("PATH") or os.defpath)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, default=Path.home() / "Library" /
                        "Application Support" / "In Situ TeX" / "Projects")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("import", help="Copy a local folder without running TeX")
    add.add_argument("folder", type=Path)
    add.add_argument("--root", help="Project-relative main .tex file")
    for command in ("inspect", "trust", "request", "serve", "serve-saves"):
        sub = commands.add_parser(command)
        sub.add_argument("project_id")
        if command == "trust":
            sub.add_argument("version", type=int)
    args = parser.parse_args()
    try:
        store = Store(args.store)
        if args.command in ("serve", "serve-saves"):
            if args.command == "serve":
                _tex_path()
            # Keep request and response pipes private even from TeX subprocesses
            # and native libraries that can write diagnostics to stdout.
            try:
                with (os.fdopen(os.dup(0), "rb") as reader, os.fdopen(os.dup(1), "wb") as writer,
                      open(os.devnull, "r+b") as null):
                    os.dup2(null.fileno(), 0)
                    os.dup2(null.fileno(), 1)
                    serve(store, args.project_id, reader, writer, saves=args.command == "serve-saves")
            except BrokenPipeError:
                pass  # The window closed before reading the receipt.
            return
        elif args.command == "request":
            message = json.load(sys.stdin.buffer)
            if message.get("op") in ("render", "pdf"):
                _tex_path()
            result = request(store, args.project_id, message)
        else:
            if args.command == "import":
                state = store.import_folder(args.folder, args.root)
            elif args.command == "trust":
                state = store.trust(args.project_id, args.version)
            else:
                state = store.read(args.project_id)
            result = dict(_info(state), project_id=state.project_id, trusted=state.trusted,
                          hashes=state.hashes, draft=state.draft is not None)
    except Exception as error:
        if args.command != "request":
            parser.error(str(error))
        result = {"error": str(error) or "Local project operation failed."}
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
