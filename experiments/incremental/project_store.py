"""Durable local projects, independent of the renderer and the Git transport.

Only the caller chooses the private storage directory and local import folder.
Project IDs are opaque. Manuscript paths are manifest keys, never store paths.
Each version references immutable raw files by SHA-256. A complete, durable
next manifest is the intent to advance HEAD, even if the process dies first.
"""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import fcntl
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
from uuid import uuid4
from zipfile import ZipFile

from project_paths import UnsafeProject, validate_paths


class RootChoice(ValueError):
    def __init__(self, candidates):
        self.candidates = sorted(candidates)
        super().__init__("Choose the main .tex file explicitly. Candidates: "
                         + (", ".join(self.candidates) or "none detected"))


class StaleVersion(ValueError):
    """Reopen or reconcile newer saved work before trying to save again."""


@dataclass(frozen=True)
class State:
    project_id: str
    version: int
    generation: int
    root: str
    active: str
    draft: str | None
    trusted: bool
    files: Mapping[str, bytes]
    hashes: dict[str, str]
    manifest: str
    pending: tuple[str, ...]
    deleted: tuple[str, ...]
    upstream: dict[str, str] | None
    baseline: dict[str, str]
    receipt: str | None


def _choose(files, root):
    if root is None:
        candidates = [name for name, data in files.items() if name.endswith(".tex")
                      and re.search(rb"(?m)^[ \t]*\\documentclass\b", data.removeprefix(b"\xef\xbb\xbf"))]
        if len(candidates) != 1:
            raise RootChoice(candidates)
        return candidates[0]
    if not isinstance(root, str) or not root.endswith(".tex") or root not in files:
        raise ValueError(f"Missing main .tex file {root!r}")
    return root


def _checked_upstream(upstream):
    if upstream is None:
        return None
    if (not isinstance(upstream, dict) or set(upstream) != {"branch", "commit", "tree"}
            or upstream["branch"] not in ("main", "master")
            or not all(isinstance(oid, str) and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", oid)
                       for oid in (upstream["commit"], upstream["tree"]))
            or len(upstream["commit"]) != len(upstream["tree"])):
        raise ValueError("Expected the branch, commit and tree of the imported project")
    return dict(upstream)


_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


@contextmanager
def _directory(path, parent=None):
    descriptor = os.open(path, _DIRECTORY, dir_fd=parent)
    try:
        yield descriptor
    finally:
        os.close(descriptor)


def _read(folder, name):
    with os.fdopen(os.open(name, _READ, dir_fd=folder), "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise UnsafeProject(f"Expected a regular file at {name!r}")
        return handle.read()


def _write(folder, name, data):
    """Publish whole files from the same directory, with the writer lock held."""
    temporary = "tmp-" + uuid4().hex
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    with os.fdopen(os.open(temporary, flags, 0o600, dir_fd=folder), "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, name, src_dir_fd=folder, dst_dir_fd=folder)
    os.fsync(folder)


def _json(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def manifest_digest(hashes):
    """Identity of the complete project, including unrendered assets."""
    return sha256(_json(hashes)).hexdigest()


def _blob(folder, digest):
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid content identifier")
    data = _read(folder, digest)
    if sha256(data).hexdigest() != digest:
        raise ValueError("Saved content failed verification. Open a previous version.")
    return data


def _put(folder, data):
    digest = sha256(data).hexdigest()
    try:
        _blob(folder, digest)
    except FileNotFoundError:
        _write(folder, digest, data)
        _blob(folder, digest)
    return digest


class _Files(Mapping[str, bytes]):
    """Pin immutable object IDs. Listing the tree never reads large assets."""

    def __init__(self, directory, project_id, hashes):
        self._directory = directory
        self._project_id = project_id
        self._hashes = hashes.copy()

    def __getitem__(self, path):
        digest = self._hashes[path]
        with _directory(self._directory) as parent, _directory(self._project_id, parent) as folder:
            return _blob(folder, digest)

    def __contains__(self, path):
        return path in self._hashes

    def __iter__(self):
        return iter(self._hashes)

    def __len__(self):
        return len(self._hashes)


def _snapshot(folder, project_id, version):
    encoded = _read(folder, f"snapshot-{version}")
    checksum, data = encoded.split(b"\n", 1)
    digest = sha256(data).hexdigest()
    if digest.encode() != checksum:
        raise ValueError("Saved manifest failed verification")
    record = json.loads(data)
    if record["version"] != version or record["project_id"] != project_id:
        raise ValueError("Unrelated project version")
    validate_paths(record["hashes"])
    return record, digest


def _load(directory, folder, record):
    hashes = record["hashes"]
    files = _Files(directory, record["project_id"], hashes)
    draft = record["draft"]
    if draft is not None:
        draft = _blob(folder, draft).decode()
    # Local-only projects compare against the original import. Linked
    # projects advance the common ancestor atomically with the local files.
    original = record.get("baseline")
    if original is None:
        original = _snapshot(folder, record["project_id"], 1)[0]["hashes"]
    else:
        validate_paths(original)
    pending = tuple(sorted(name for name in original.keys() | hashes.keys()
                           if original.get(name) != hashes.get(name)))
    return State(record["project_id"], record["version"], record["generation"],
                 record["root"], record["active"], draft, record["trusted"], files,
                 hashes, manifest_digest(hashes), pending,
                 tuple(sorted(original.keys() - hashes.keys())), record["upstream"],
                 original, record.get("receipt"))


@contextmanager
def _input_folder(folder, workspace):
    """Walk even the selected folder's ancestors without following links."""
    path = Path(folder).absolute()
    if path.anchor != "/" or ".." in path.parts:
        raise UnsafeProject(f"Invalid import folder {path!s}")
    # macOS puts its temporary directory below the /var → /private/var
    # system alias. Open the real tree explicitly, never follow the alias.
    if sys.platform == "darwin" and path.parts[1:2] in (("var",), ("tmp",)):
        path = Path("/private", *path.parts[1:])
    with ExitStack() as stack:
        descriptor = stack.enter_context(_directory("/"))
        for component in path.parts[1:]:
            try:
                descriptor = stack.enter_context(_directory(component, descriptor))
            except OSError as error:
                raise UnsafeProject(f"Inaccessible or linked folder {component!r} in {path!s}") from error
            if os.path.samestat(os.fstat(descriptor), workspace):
                raise UnsafeProject("Do not import the private project store")
        yield descriptor


def _local_inputs(folder, workspace, prefix=""):
    """A folder import reads regular files without following even inner links."""
    files = {}
    names = os.listdir(folder)
    validate_paths(prefix + name for name in names)
    for name in names:
        path = prefix + name
        item = os.stat(name, dir_fd=folder, follow_symlinks=False)
        mode = item.st_mode
        if stat.S_ISDIR(mode):
            if os.path.samestat(item, workspace):
                raise UnsafeProject(f"Folder contains the private project store at {path!r}")
            with _directory(name, folder) as subdir:
                files.update(_local_inputs(subdir, workspace, path + "/"))
        elif not stat.S_ISREG(mode) or mode & 0o111:
            raise UnsafeProject(f"Unsupported file type or permissions at {path!r}")
        elif name != ".DS_Store" and not name.endswith(
                (".aux", ".log", ".synctex", ".synctex.gz", ".xdv", ".fls", ".fdb_latexmk",
                 ".blg", ".toc", ".lof", ".lot", ".bcf", ".run.xml", ".dvi", ".nav", ".snm",
                 ".bak", ".swp", ".swo", "~")):
            files[path] = _read(folder, name)
    return files


class Store:
    def __init__(self, directory: Path):
        self.directory = Path(directory).absolute()
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)

    @contextmanager
    def _locked(self, project_id, create=False):
        if not isinstance(project_id, str) or not re.fullmatch(r"[0-9a-f]{32}", project_id):
            raise ValueError("Invalid project ID")
        with _directory(self.directory) as parent:
            if create:
                os.mkdir(project_id, mode=0o700, dir_fd=parent)
                os.fsync(parent)
            with _directory(project_id, parent) as folder:
                # The lock covers recovery, expected-version check and publication
                # across all windows and processes. Closing the fd releases it.
                fcntl.flock(folder, fcntl.LOCK_EX)
                yield folder

    def _publish(self, folder, version, digest):
        _write(folder, "HEAD", _json([version, digest]))

    def _current(self, folder, project_id, requested=None):
        try:
            version, expected = json.loads(_read(folder, "HEAD"))
        except FileNotFoundError:
            version, expected = 0, None
        if type(version) is not int or version < 0:
            raise ValueError("Invalid project head")
        if requested is not None:
            if type(requested) is not int or not 1 <= requested <= version:
                raise ValueError("Unknown saved version")
            version = requested
        else:
            # A killed worker may have persisted the entire next snapshot but
            # not yet flipped the pointer. Reverify the parent and new blobs.
            try:
                candidate, digest = _snapshot(folder, project_id, version + 1)
            except FileNotFoundError:
                if not version:
                    raise ValueError("Incomplete project import") from None
            else:
                previous, digest_before = (_snapshot(folder, project_id, version) if version
                                           else ({"hashes": {}}, None))
                if candidate["parent"] != expected or digest_before != expected:
                    raise ValueError("Unrelated pending save")
                for path, key in candidate["hashes"].items():
                    if previous["hashes"].get(path) != key:
                        _blob(folder, key)
                if candidate.get("receipt") != previous.get("receipt"):
                    for key in set(candidate["baseline"].values()) - set(candidate["hashes"].values()):
                        _blob(folder, key)
                state = _load(self.directory, folder, candidate)
                self._publish(folder, state.version, digest)
                return state, digest
        record, digest = _snapshot(folder, project_id, version)
        if requested is None and digest != expected:
            raise ValueError("Project head failed verification")
        return _load(self.directory, folder, record), digest

    def read(self, project_id: str, version: int | None = None) -> State:
        with self._locked(project_id) as folder:
            return self._current(folder, project_id, version)[0]

    def _commit(self, folder, record):
        data = _json(record)
        digest = sha256(data).hexdigest()
        version = record["version"]
        _write(folder, f"snapshot-{version}", digest.encode() + b"\n" + data)
        state = _load(self.directory, folder, record)
        self._publish(folder, version, digest)
        return state

    def create(self, files: dict[str, bytes], root: str | None = None, *, trusted=False,
               upstream=None) -> State:
        """Use an explicit, complete input tree. Never compile during import."""
        files = dict(files)
        validate_paths(files)
        if not all(isinstance(data, bytes) for data in files.values()):
            raise ValueError("Expected original project bytes")
        root = _choose(files, root)
        upstream = _checked_upstream(upstream)
        project_id = uuid4().hex
        with self._locked(project_id, create=True) as folder:
            hashes = {name: _put(folder, data) for name, data in files.items()}
            return self._commit(folder, dict(project_id=project_id, version=1, generation=0,
                                             root=root, active=root, draft=None, trusted=trusted is True,
                                             upstream=upstream, hashes=hashes, parent=None))

    def import_folder(self, folder: Path, root: str | None = None, *, trusted=False) -> State:
        """Only for a local input folder explicitly selected by the caller."""
        workspace = self.directory.stat()
        with _input_folder(folder, workspace) as source:
            files = _local_inputs(source, workspace)
        root = _choose(files, root)
        # Ordinary project-root compilation emits this PDF. An explicit
        # imported Git tree, unlike a local folder, already defines its inputs.
        job = PurePosixPath(root).stem
        for suffix in (".pdf", ".out", ".bbl"):
            files.pop(job + suffix, None)
        return self.create(files, root, trusted=trusted)

    def save(self, project_id: str, expected_version: int, changes: dict[str, bytes | None],
             *, active: str, draft: str | None, external=False) -> State:
        """Apply only explicit additions, replacements and deletions to the full manifest."""
        with self._locked(project_id) as folder:
            state, parent = self._current(folder, project_id)
            if type(expected_version) is not int or expected_version != state.version:
                raise StaleVersion("Another save changed this project. Reopen before editing.")
            return self._save_locked(folder, state, parent, changes, active, draft, external=external)

    def _save_locked(self, folder, state, parent, changes, active, draft, *,
                     external=False, reviewed=False):
        from project_folders import write_files

        project_id = state.project_id
        changes = dict(changes)
        hashes = state.hashes.copy()
        for name, data in changes.items():
            validate_paths([name])
            if data is None:
                if name not in hashes:
                    raise ValueError(f"Cannot delete missing file {name!r}")
                del hashes[name]
            elif isinstance(data, bytes):
                hashes[name] = sha256(data).hexdigest()
            else:
                raise ValueError(f"Expected bytes or explicit deletion for {name!r}")
        validate_paths(hashes)
        if state.root not in hashes:
            raise ValueError("Cannot remove the main file")
        if not isinstance(active, str) or active not in hashes or not active.endswith((".tex", ".bib")):
            raise ValueError(f"Invalid active source {active!r}")
        if draft is not None and not isinstance(draft, str):
            raise ValueError("Expected draft source text")
        changed = hashes != state.hashes
        if not changed and active == state.active and draft == state.draft:
            return state
        for name, data in changes.items():
            if data is not None and hashes[name] != state.hashes.get(name):
                _put(folder, data)
        draft_hash = None if draft is None else _put(folder, draft.encode())
        if not reviewed:
            write_files(folder, state, hashes)
        return self._commit(folder, dict(
            project_id=project_id, version=state.version + 1, parent=parent,
            generation=state.generation + changed, hashes=hashes, root=state.root,
            active=active, draft=draft_hash, trusted=state.trusted and not (external and changed),
            upstream=state.upstream, receipt=state.receipt,
            baseline=state.baseline if state.receipt else None))

    def checked_for_sync(self, project_id):
        """Pin the last reviewed version only if disk still agrees."""
        from project_folders import write_files

        with self._locked(project_id) as folder:
            state, _ = self._current(folder, project_id)
            write_files(folder, state, state.hashes)
            return state

    def confirm(self, project_id, expected_version, *, upstream, baseline, hashes, receipt):
        """Publish a reviewed exchange. Both manifests reference pinned blobs.

        Receipt identifies the consumed proposal even if the worker dies
        before it can retire the exchange journal entry.
        """
        upstream = _checked_upstream(upstream)
        validate_paths(hashes)
        validate_paths(baseline)
        with self._locked(project_id) as folder:
            state, parent = self._current(folder, project_id)
            if type(expected_version) is not int or expected_version != state.version:
                raise StaleVersion("The project changed during review. Sync again.")
            if (not state.trusted or state.draft is not None or not state.upstream
                    or not upstream or state.upstream["branch"] != upstream["branch"]
                    or state.root not in hashes or state.root not in baseline
                    or not re.fullmatch("[0-9a-f]{32}", receipt) or receipt == state.receipt):
                raise UnsafeProject("Cannot apply the reviewed exchange to this project.")
            for key in (set(baseline.values()) | set(hashes.values())) - set(state.hashes.values()):
                _blob(folder, key)
            from project_folders import write_files
            write_files(folder, state, hashes)
            return self._commit(folder, dict(
                project_id=project_id, version=state.version + 1, parent=parent,
                generation=state.generation + (hashes != state.hashes), hashes=hashes,
                root=state.root, active=state.active if state.active in hashes else state.root,
                trusted=True, draft=None, upstream=upstream, baseline=baseline, receipt=receipt))

    def trust(self, project_id: str, expected_version: int) -> State:
        """Call after explicit review of this exact version, before typesetting."""
        with self._locked(project_id) as folder:
            state, parent = self._current(folder, project_id)
            if type(expected_version) is not int or expected_version != state.version:
                raise StaleVersion("The project changed. Review the new version before trusting it.")
            if state.trusted:
                return state
            record, _ = _snapshot(folder, project_id, state.version)
            return self._commit(folder, dict(record, version=state.version + 1, parent=parent, trusted=True))

    def archive(self, project_id: str, version: int) -> bytes:
        """Export just the applied project at the requested immutable version."""
        state = self.read(project_id, version)
        output = BytesIO()
        with ZipFile(output, "w") as archive:
            for name, data in state.files.items():
                archive.writestr(name, data)
        return output.getvalue()
