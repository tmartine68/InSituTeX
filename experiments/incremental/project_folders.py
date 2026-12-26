"""Bind ordinary project files to the private version and Overleaf journals.

All file operations run under Store's writer lock. The renderer sees only
reviewed snapshots. The binding is local to this Mac, never part of a ZIP,
a LaTeX file, or a Git tree.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import unicodedata

from overleaf_exchange import ExchangeError, _metadata, _record
from project_paths import TEXT_SUFFIXES
from project_store import StaleVersion, _blob, _directory, _json, _read, _write
import working_files as disk


def _binding(folder):
    try:
        raw = json.loads(_read(folder, "FOLDER"))
    except FileNotFoundError:
        return None
    path = Path(raw["path"])
    if not path.is_absolute() or not raw["identity"]:
        raise disk.WorkingError("Invalid saved project location.")
    # A move is a single rename. Recover if it finished before the final
    # location record was written. Never choose a replacement directory.
    if "moving" in raw:
        target = Path(raw["moving"])
        if target.is_dir() and disk.identity(target) == raw["identity"]:
            path = target
        elif not path.is_dir() or disk.identity(path) != raw["identity"]:
            raise disk.WorkingError("Check the project folder after an interrupted move.")
        _bind(folder, path, raw["identity"])
    return path, raw["identity"]


def _bind(folder, path, identity, **extra):
    _write(folder, "FOLDER", _json(dict(path=str(path), identity=identity, **extra)))
    os.fsync(folder)


def _changes(binding, state):
    path, identity = binding
    return disk.scan(path, state.hashes, state.root, folder_id=identity)


def write_files(folder, state, hashes):
    """Apply approved bytes before advancing HEAD. Never repair from cache.

    If interrupted before publication, the old snapshot stays available and
    any differences on disk follow the normal external review path. After
    publication Store's existing snapshot recovery completes the transaction.
    """
    binding = _binding(folder)
    if not binding:
        return
    path, identity = binding
    updates = {name: _blob(folder, hashes[name]) if name in hashes else None
               for name in state.hashes.keys() | hashes.keys()
               if state.hashes.get(name) != hashes.get(name)}
    disk.apply(path, state.hashes, updates, state.root, folder_id=identity)


def _name(state, requested):
    value = requested or Path(state.root).stem
    if not isinstance(value, str):
        raise disk.WorkingError("Invalid project name.")
    value = "".join(" " if c in "/:\\" or unicodedata.category(c).startswith("C")
                    else c for c in value)
    value = " ".join(value.split()).strip(". ")
    if not requested and value.lower() in {"main", "root", "document"}:
        value = ""
    return value[:56].rstrip(". ") or "Overleaf project"


def _parent(value):
    if not isinstance(value, str) or not value.startswith("/") or ".." in Path(value).parts:
        raise disk.WorkingError("Choose a project location.")
    return disk.checked_path(value)


def _inside(child, parent):
    # Also protect case-insensitive and normalization-insensitive volumes.
    def parts(p):
        return tuple(unicodedata.normalize("NFD", part.casefold()) for part in p.parts)
    return parts(child)[:len(parent.parts)] == parts(parent)


def _separate(store, parent, target):
    workspace = store.directory.resolve()
    if _inside(target, workspace) or _inside(workspace, target):
        raise disk.WorkingError("Choose a folder outside the private project store.")
    for pid in os.listdir(parent):
        if not re.fullmatch("[0-9a-f]{32}", pid):
            continue
        with _directory(pid, parent) as other:
            try:
                record = json.loads(_read(other, "FOLDER"))
            except FileNotFoundError:
                continue
            for location in {record["path"], record.get("moving", record["path"])}:
                if _inside(target, Path(location)):
                    raise disk.WorkingError("Choose a folder outside other projects.")


def _locate(store, parent, folder, state, binding, message):
    """Never adopt an existing directory based on a name match."""
    destination = _parent(message["parent"])
    name = _name(state, message.get("name"))
    move = False
    if binding:
        old, identity = binding
        if os.path.lexists(old):
            if _changes(binding, state):
                raise disk.WorkingChanged("Review the external edits before moving this project.")
            if destination == old.parent and not message.get("name"):
                return binding
            closest = next(path for path in (destination, *destination.parents) if path.exists())
            move = old.stat().st_dev == closest.stat().st_dev
        if not message.get("name"):
            name = old.name

    for index in range(1, 1001):
        target = destination / (name if index == 1 else f"{name} ({index})")
        if target.exists() or target.is_symlink():
            continue
        _separate(store, parent, target)
        try:
            if move:
                _bind(folder, old, identity, moving=str(target))
                new_id = disk.move(old, target, folder_id=identity)
            else:
                new_id = disk.create(target, state.files)
        except disk.WorkingExists:
            if move:
                _bind(folder, old, identity)
            continue
        _bind(folder, target, new_id)
        return target, new_id
    raise disk.WorkingError("Choose another folder name.")


def _digest(state, binding, changes):
    entries = {key: sha256(value).hexdigest() if value is not None else None
               for key, value in changes.items()}
    return sha256(_json([state.project_id, state.version, state.manifest,
                         str(binding[0]), binding[1], entries])).hexdigest()


@contextmanager
def _exclusive_exchange(folder):
    # Nonblocking because an in-flight sync may be waiting for the writer.
    fd = os.open("exchange.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ExchangeError("busy", "A sync is in progress.") from None
        yield
    finally:
        os.close(fd)


def _adopt(store, folder, state, parent, changes, message, data):
    if message.get("trusted") is not True:
        raise ExchangeError("trust", "Review these files before opening them.")
    if state.draft is not None and message.get("discardDraft") is not True:
        raise ExchangeError("draft", "Preserve the draft before importing changes.")
    if state.root in changes and changes[state.root] is None:
        raise ExchangeError("mainFile", "Restore the main file before continuing.")
    for name, value in changes.items():
        if value is not None and name.endswith(TEXT_SUFFIXES):
            if b"\0" in value:
                raise ExchangeError("encoding", "Expected UTF-8 source.")
            value.decode("utf-8")
    active = state.active
    if active in changes and changes[active] is None:
        active = state.root
    # Reviewing a local addition is not consent to upload it. Require a
    # new first-send decision before Git can send this newly reviewed tree.
    if data["allowPush"] or data["automatic"]:
        data.update(allowPush=False, automatic=False)
        _record(folder, data)
    return store._save_locked(folder, state, parent, changes, active, None, reviewed=True)


def folder_request(exchange, message):
    """Native worker only. The web editor cannot request filesystem paths."""
    store, pid, op = exchange.store, exchange.id, message["op"]
    with _directory(store.directory) as parent:
        if op == "relocate" or "parent" in message:
            fcntl.flock(parent, fcntl.LOCK_EX)
        with store._locked(pid) as folder:
            state, previous = store._current(folder, pid)
            data = _metadata(folder, pid)
            if not state.trusted:
                raise ExchangeError("trust", "Verify the project before setting a folder.")
            if op != "folder" and (type(message.get("version")) is not int
                                   or message["version"] != state.version):
                raise StaleVersion("Review the current version.")
            binding = _binding(folder)
            if (op == "folder" and not binding and "parent" in message) or op == "relocate":
                if not message.get("parent"):
                    raise disk.WorkingError("Choose a project location.")
                binding = _locate(store, parent, folder, state, binding, message)
            if not binding:
                if op != "folder":
                    raise disk.WorkingError("Choose a project location.")
                return dict(folder="", version=state.version, changes=[], digest="", draft=state.draft is not None)
            changes = _changes(binding, state)
            if op == "adopt":
                if not changes or message.get("digest") != _digest(state, binding, changes):
                    raise StaleVersion("Files changed during review.")
                with _exclusive_exchange(folder):
                    state = _adopt(store, folder, state, previous, changes, message, data)
                changes = _changes(binding, state)
            result = dict(folder=str(binding[0]), version=state.version,
                          changes=sorted(changes), digest=_digest(state, binding, changes),
                          draft=state.draft is not None)
    status = exchange.status()
    if status["version"] != result["version"]:
        raise StaleVersion("Project changed during folder scan.")
    return dict(status, **result)
