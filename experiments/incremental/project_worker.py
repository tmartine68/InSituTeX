"""Local project worker. One pinned project per native window.

The CLI imports a local fixture or approves a specific reviewed version.
The editor can only read, edit, render and export that project. Neither the
store location nor the project ID is taken from the editor message.
"""
import argparse
import base64
from collections import ChainMap
import json
import os
from pathlib import Path
import shutil
import sys

from project_inputs import render_inputs
from project_paths import TEXT_SUFFIXES, UnsafeProject, ensure_render_paths, validate_paths
from project_store import Store, StaleVersion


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
                active=state.active, pending=bool(state.pending))


def _additions(state, changes, added):
    if not isinstance(added, list):
        raise ValueError("Expected an explicit list of new files.")
    validate_paths([*state.files, *added])
    if any(changes.get(path) is None for path in added):
        raise ValueError("A new file has no content.")
    if set(changes).difference(state.files) != set(added):
        raise ValueError("Confirm newly added files before saving.")


def request(store, project_id, message):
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
    result = render_project(project, files[active], pdf=op == "pdf")
    current = store.read(project_id)
    if not current.trusted:
        raise UnsafeProject("Inputs changed during typesetting. Review them before reopening.")
    if state.generation != current.generation:
        raise StaleVersion("Project inputs changed during typesetting. Refresh the page.")
    if op == "pdf":
        return {"bytes": _encode(result)}
    # Source edits can introduce a reference to a previously unused input.
    missing = set(files).difference(message["visible"])
    return dict(result, revision=message["revision"],
                extra=_visible({path: inputs[path] for path in missing}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, default=Path.home() / "Library" /
                        "Application Support" / "In Situ TeX" / "Projects")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("import", help="Copy a local folder without running TeX")
    add.add_argument("folder", type=Path)
    add.add_argument("--root", help="Project-relative main .tex file")
    for command in ("inspect", "trust", "request"):
        sub = commands.add_parser(command)
        sub.add_argument("project_id")
        if command == "trust":
            sub.add_argument("version", type=int)
    args = parser.parse_args()
    try:
        store = Store(args.store)
        if args.command == "request":
            message = json.load(sys.stdin.buffer)
            # A standalone Mac worker may inherit only /usr/bin:/bin.
            # Respect any explicitly selected engine and keep discovery
            # local to render requests. Never modify the Git worker.
            if (sys.platform == "darwin" and message.get("op") in ("render", "pdf")
                    and not shutil.which("xelatex") and os.access("/Library/TeX/texbin/xelatex", os.X_OK)):
                os.environ["PATH"] = "/Library/TeX/texbin:" + (os.environ.get("PATH") or os.defpath)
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
