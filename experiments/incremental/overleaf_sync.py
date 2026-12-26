"""Offline three-way exchange. No Git commands, URLs, TeX or editor access.

The fixture journal keeps whole immutable versions for small synthetic papers.
There is deliberately no working tree, project importer or production transport.
"""
from __future__ import annotations

import base64
from contextlib import closing
from dataclasses import asdict, dataclass, replace
import fcntl
import json
from pathlib import Path, PurePosixPath
import sqlite3
from typing import Protocol

from overleaf_merge import Conflict, merge
from project_paths import TransportError, UnsafeProject, validate_paths


class PushRejected(TransportError):
    """Only a definite non-fast-forward rejection permits immediate retry."""


Files = dict[str, bytes]
TEXT = {".tex", ".ltx", ".bib", ".sty", ".cls", ".bst", ".txt", ".md"}


@dataclass(frozen=True)
class Snapshot:
    branch: str
    commit: str
    tree: str
    files: Files


class Transport(Protocol):
    destination: str

    def fetch(self, branch: str | None = None) -> Snapshot: ...
    def is_ancestor(self, older: str, newer: str) -> bool: ...
    def prepare(self, parent: Snapshot, files: Files) -> Snapshot: ...
    def push(self, snapshot: Snapshot) -> None: ...


@dataclass(frozen=True)
class Intent:
    parent: str
    captured: Files
    proposed: Snapshot


@dataclass(frozen=True)
class Review:
    base: Files
    mine: Files
    remote: Snapshot
    conflicts: dict[str, str]


@dataclass(frozen=True)
class State:
    destination: str
    confirmed: Snapshot
    local: Files
    generation: int = 0
    intent: Intent | None = None
    review: Review | None = None
    version: int = 0

    @property
    def pending(self) -> bool:
        return bool(self.intent or self.review or self.local != self.confirmed.files)


def merge_tree(base: Files, mine: Files, remote: Snapshot, *,
               resolved: dict[str, bytes | None] | None = None,
               review_renames: bool = False) -> Files | Review:
    """No partial result, even when the conflicting path sorts last."""
    theirs = remote.files
    result, conflicts = {}, {}
    for files in (base, mine, theirs):
        validate_paths(files)
    # A shared deletion plus differing additions might be a divergent rename
    # or a rename versus a deletion. No identity can be inferred from names.
    added_here = mine.keys() - base.keys()
    added_there = theirs.keys() - base.keys()
    if added_here != added_there:
        for path in base.keys() - mine.keys() - theirs.keys():
            conflicts[path] = "Possible conflicting rename or deletion"
    for path in sorted(base.keys() | mine.keys() | theirs.keys()):
        try:
            content = merge(base.get(path), mine.get(path), theirs.get(path),
                            text=PurePosixPath(path).suffix.lower() in TEXT)
        except Conflict as exc:
            conflicts[path] = str(exc)
        else:
            if content is not None:
                result[path] = content
    if review_renames:
        # A decision about the old name alone cannot decide whether to keep
        # a possible new name. Include candidates in the interactive review
        # without assuming that identical content proves a file identity.
        deleted = base.keys() & conflicts.keys()
        for side, candidates in ((mine, added_here), (theirs, added_there)):
            if deleted - side.keys():
                for path in candidates:
                    if mine.get(path) != theirs.get(path):
                        conflicts.setdefault(path, "Possible new name for a deleted file")
    if resolved:
        # A resolution applies to the entire named file. Never overwrite
        # independent edits in other files, or apply a partial review.
        if conflicts.keys() != resolved.keys():
            raise UnsafeProject("The conflicts changed during review")
        for path, content in resolved.items():
            if content is None:
                result.pop(path, None)
            elif isinstance(content, bytes):
                result[path] = content
            else:
                raise ValueError("Expected a complete file or explicit deletion")
    elif conflicts:
        return Review(base, mine, remote, conflicts)
    validate_paths(result)
    return result


def _decode(data: str) -> State:
    def files(values):
        validate_paths(values)
        return {p: base64.b64decode(b, validate=True) for p, b in values.items()}

    def snapshot(s):
        return Snapshot(s["branch"], s["commit"], s["tree"], files(s["files"]))

    d = json.loads(data)
    i, r = d["intent"], d["review"]
    return State(d["destination"], snapshot(d["confirmed"]), files(d["local"]),
                 d["generation"],
                 i and Intent(i["parent"], files(i["captured"]), snapshot(i["proposed"])),
                 r and Review(files(r["base"]), files(r["mine"]), snapshot(r["remote"]),
                              r["conflicts"]), d["version"])


class _Stale(Exception):
    pass


class Journal:
    """Append-only transactions. A competing save wins over stale proposals."""

    def __init__(self, path: Path):
        self.path = path

    def initialize(self, initial: State) -> None:
        self.path.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE history(version INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        self.append(initial)

    def read(self, version: int | None = None) -> State:
        if not self.path.is_file():
            raise UnsafeProject("Missing synchronization baseline")
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT data FROM history WHERE ? IS NULL OR version = ? "
                             "ORDER BY version DESC LIMIT 1", (version, version)).fetchone()
        if not row:
            raise UnsafeProject("Missing synchronization baseline")
        return _decode(row[0])

    def append(self, previous: State, **changes) -> State:
        state = replace(previous, version=previous.version + 1, **changes)
        data = json.dumps(asdict(state), default=lambda b: base64.b64encode(b).decode("ascii"))
        with closing(sqlite3.connect(self.path)) as db, db:
            try:
                db.execute("INSERT INTO history VALUES (?, ?)", (state.version, data))
            except sqlite3.IntegrityError:
                raise _Stale from None
        return state


class Sync:
    """One synchronous worker per fixture. Local edits can arrive during I/O."""

    def __init__(self, transport: Transport, path: Path):
        self.transport = transport
        self.journal = Journal(path)
        self._check_destination(self.state)

    @classmethod
    def link(cls, transport: Transport, path: Path) -> Sync:
        destination = transport.destination
        initial = transport.fetch()
        if transport.destination != destination:
            raise UnsafeProject("The destination changed during the initial fetch")
        validate_paths(initial.files)
        Journal(path).initialize(State(destination, initial, initial.files))
        return cls(transport, path)

    @property
    def state(self) -> State:
        return self.journal.read()

    def _check_destination(self, state: State):
        if self.transport.destination != state.destination:
            raise UnsafeProject("The destination has changed")

    def edit(self, changes: dict[str, bytes | None]) -> State:
        """Only an explicit None deletes a file. Omitted files are retained."""
        state = self.state
        files = state.local.copy()
        for path, data in changes.items():
            validate_paths([path])
            if data is None:
                files.pop(path, None)
            elif isinstance(data, bytes):
                files[path] = data
            else:
                raise TypeError("Expected bytes or an explicit deletion")
        validate_paths(files)
        if files == state.local:
            return state
        return self.journal.append(state, local=files, generation=state.generation + 1)

    def _fetch(self, state: State) -> Snapshot:
        self._check_destination(state)
        base = state.confirmed
        remote = self.transport.fetch(base.branch)
        validate_paths(remote.files)
        if remote.branch != base.branch or not self.transport.is_ancestor(base.commit, remote.commit):
            raise UnsafeProject("Branch changed or common history was lost")
        self._check_destination(state)
        return remote

    def _accept(self, state: State, remote: Snapshot) -> State:
        # After a send the ancestor is the *captured local* tree, not the
        # earlier common commit. Later typing is never part of that push.
        self._check_destination(state)
        result = remote.files
        if state.intent and state.intent.captured != state.local:
            result = merge_tree(state.intent.captured, state.local, remote)
            if isinstance(result, Review):
                return self.journal.append(state, intent=None, review=result, confirmed=remote)
        if not state.intent and remote == state.confirmed and state.local == result:
            return state
        return self.journal.append(state, intent=None, confirmed=remote, local=result,
                                   generation=state.generation + (state.local != result))

    def _attempt(self) -> State:
        state = self.state
        if state.review:
            return state
        remote = self._fetch(state)
        if self.state.version != state.version:
            raise _Stale
        intent = state.intent
        if intent:
            # Covers a crash on either side of the push and a lost reply.
            if self.transport.is_ancestor(intent.proposed.commit, remote.commit):
                return self._accept(state, remote)
            if not self.transport.is_ancestor(intent.parent, remote.commit):
                raise UnsafeProject("Cannot establish whether the pending commit landed")
            if intent.parent != remote.commit or intent.captured != state.local:
                state = self.journal.append(state, intent=None)
                intent = None
        if not intent:
            result = merge_tree(state.confirmed.files, state.local, remote)
            if isinstance(result, Review):
                return self.journal.append(state, review=result)
            if result == remote.files:
                return self._accept(state, remote)
            proposed = self.transport.prepare(remote, result)
            self._check_destination(state)
            if proposed.files != result or proposed.branch != remote.branch:
                raise UnsafeProject("The staged tree or branch has changed")
            intent = Intent(remote.commit, state.local, proposed)
            state = self.journal.append(state, intent=intent)
        self._check_destination(state)
        if self.state.version != state.version:
            raise _Stale
        try:
            self.transport.push(intent.proposed)
        except PushRejected:
            # Keep the parent pinned until we verify that the next fetched
            # commit really does descend from the previously observed tip.
            raise _Stale from None
        tip = self._fetch(state)
        if not self.transport.is_ancestor(intent.proposed.commit, tip.commit):
            raise UnsafeProject("Could not confirm the reported push")
        return self._accept(self.state, tip)

    def sync(self, *, attempts: int = 3) -> State:
        """Bound races. Leave an uncertain intent on disk until a fresh fetch."""
        # On macOS flock on the database itself interferes with SQLite's locks.
        path = self.journal.path
        with path.with_name(path.name + ".lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise TransportError("Exchange already in progress") from None
            for _ in range(attempts):
                try:
                    return self._attempt()
                except _Stale:
                    continue
        raise TransportError("The project kept changing. Try again later.")
