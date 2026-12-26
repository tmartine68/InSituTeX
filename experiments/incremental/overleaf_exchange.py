"""Exchange for one managed Mac project. No TeX, Git CLI or credentials.

The exchange lock spans a request. The local writer lock only spans short
transactions. Even an interrupted push leaves the applied project editable.
The native caller approves incoming changes before atomically advancing the
project's files, common ancestor and receipt together.
"""
from __future__ import annotations

import base64
from collections.abc import Callable
from contextlib import contextmanager
import fcntl
import json
from math import ceil
import os
from pathlib import PurePosixPath
import re
from time import time
from uuid import uuid4

from overleaf_sync import PushRejected, Review, Snapshot, TEXT, Transport, merge_tree
from overleaf_transport import OverleafTransport, TransportFailure
from project_inputs import render_inputs
from project_paths import TEXT_SUFFIXES, TransportError, UnsafeProject, validate_paths
from project_store import (Store, StaleVersion, _blob, _checked_upstream, _directory,
                           _json, _put, _read, _write)

INTERVALS = (10, 15, 30, 60)


class ExchangeError(TransportError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _destination(value):
    if not isinstance(value, str) or not re.fullmatch(r"https://git\.overleaf\.com/[0-9a-f]{24}", value):
        raise ExchangeError("invalidHost", "Check the project's Overleaf Git URL.")
    return value


def _deadline_name(destination):
    return "retry-" + _destination(destination).split("/")[-1]


def _retry_until(store, destination):
    # This private file is keyed by endpoint so disconnecting and reopening
    # cannot bypass an explicit server delay. Reads never require a network
    # lock and local editing remains available throughout the cooldown.
    with _directory(store.directory) as parent:
        try:
            deadline = int(_read(parent, _deadline_name(destination)))
        except FileNotFoundError:
            return 0
    return deadline if deadline > time() else 0


@contextmanager
def respect_retry(store, destination):
    """Check and persist Retry-After under the caller's exchange lock."""
    deadline = _retry_until(store, destination)
    if deadline:
        raise TransportFailure("rateLimited", retry_after=max(0, ceil(deadline - time())))
    try:
        yield
    except TransportFailure as exc:
        if exc.retry_after:
            with _directory(store.directory) as parent:
                _write(parent, _deadline_name(destination), str(ceil(time() + exc.retry_after)).encode())
        raise


def _tip(snapshot):
    try:
        return _checked_upstream(dict(branch=snapshot.branch, commit=snapshot.commit, tree=snapshot.tree))
    except ValueError:
        raise ExchangeError("history", "The selected branch or revision is invalid.") from None


def _check_source(files, root, active):
    if root not in files:
        raise ExchangeError("mainFile", "The main file was removed or renamed. Check the project.")
    try:
        inputs = render_inputs(files, root, active if active in files else root)
        for path, data in inputs.items():
            if path.endswith(TEXT_SUFFIXES):
                if b"\0" in data:
                    raise UnicodeError
                data.decode("utf-8")
    except (UnicodeError, UnsafeProject):
        raise ExchangeError("unsupported", "Check source paths and UTF-8 encoding before syncing.") from None


def find(store: Store, destination: str) -> str | None:
    """Reopen existing copies offline. A disconnected project is independent."""
    _destination(destination)
    unreadable = False
    with _directory(store.directory) as parent:
        for pid in os.listdir(parent):
            if not re.fullmatch("[0-9a-f]{32}", pid):
                continue
            try:
                with _directory(pid, parent) as folder:
                    data = _metadata(folder, pid)
            except FileNotFoundError:
                continue
            except (ExchangeError, OSError, ValueError, TypeError, KeyError):
                # A damaged record must not hide a different, verified link.
                # It might still own the destination of a proposed new link.
                unreadable = True
                continue
            if data["connected"] and data["destination"] == destination:
                return pid
    if unreadable:
        raise ExchangeError("history", "Could not verify all saved connections.")
    return None


def link(store: Store, snapshot: Snapshot, destination: str, root: str, *, trusted: bool) -> str:
    """Called only after the native user reviewed this exact download and root."""
    _destination(destination)
    if trusted is not True:
        raise ExchangeError("trust", "Review this project before opening it.")
    _check_source(snapshot.files, root, root)
    with _directory(store.directory) as parent:
        fcntl.flock(parent, fcntl.LOCK_EX)
        if find(store, destination):
            raise ExchangeError("busy", "This project is already linked. Reopen the local version.")
        state = store.create(snapshot.files, root, trusted=True, upstream=_tip(snapshot))
        with store._locked(state.project_id) as folder:
            _record(folder, dict(id=state.project_id, destination=destination,
                                 connected=True, paused=False, allowPush=False,
                                 automatic=False, intervalMinutes=10,
                                 lastSuccess=int(time()), observed=snapshot.commit, review=None, proposal=None,
                                 intent=None, sent=None))
        return state.project_id


def _metadata(folder, pid):
    key = _read(folder, "EXCHANGE").decode("ascii")
    try:
        data = json.loads(_blob(folder, key))
    except (FileNotFoundError, ValueError):
        raise ExchangeError("history", "The saved connection could not be verified.") from None
    if data["id"] != pid or type(data["connected"]) is not bool:
        raise ExchangeError("history", "The stored connection does not belong to this project.")
    _destination(data["destination"])
    # A pre-scheduling project never opts in implicitly.
    data.setdefault("automatic", False)
    data.setdefault("intervalMinutes", 10)
    if (type(data["automatic"]) is not bool or type(data["allowPush"]) is not bool
            or type(data["paused"]) is not bool or type(data["intervalMinutes"]) is not int
            or data["intervalMinutes"] not in INTERVALS):
        raise ExchangeError("history", "The saved sync settings could not be verified.")
    data["previous"] = key
    return data


def _record(folder, data):
    # As with project versions, keep immutable review history outside exports.
    digest = _put(folder, _json(data))
    _write(folder, "EXCHANGE", digest.encode("ascii"))
    data["previous"] = digest


def _conflict(folder, review, path):
    versions = {side: _blob(folder, review[side][path]) if path in review[side] else None
                for side in ("base", "mine", "remote")}
    try:
        if PurePosixPath(path).suffix.lower() not in TEXT or any(
                b"\0" in value for value in versions.values() if value is not None):
            raise UnicodeError
        return dict(binary=False, **{k: v.decode("utf-8") if v is not None else None
                                    for k, v in versions.items()})
    except UnicodeError:
        return dict(binary=True, **{k: base64.b64encode(v).decode("ascii") if v is not None else None
                                   for k, v in versions.items()})


def _ready(review):
    return bool(review and review["conflicts"].keys() == review["choices"].keys())


class Exchange:
    def __init__(self, store: Store, project_id: str, *, live_schedule=False):
        self.store = store
        self.id = project_id
        # Only the native Overleaf worker selects this profile. Demo timers
        # use a simulated clock. A pilot can never schedule a network call.
        self.live_schedule = live_schedule

    def _read(self):
        with self.store._locked(self.id) as folder:
            try:
                data = _metadata(folder, self.id)
            except FileNotFoundError:
                raise ExchangeError("unlinked", "This project has no Overleaf connection.") from None
            state = self.store._current(folder, self.id)[0]
        proposal = data["proposal"]
        if proposal and proposal["ticket"] == state.receipt:
            # A crash after publication needs no repeat transfer or apply.
            data.update(lastSuccess=proposal["time"], proposal=None,
                        intent=None, sent=None, review=None)
        return data, state

    def _write(self, data):
        with self.store._locked(self.id) as folder:
            _record(folder, data)

    @contextmanager
    def _exclusive(self):
        # Do not hold the save lock while waiting for a credential or network.
        with self.store._locked(self.id) as folder:
            fd = os.open("exchange.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW,
                         0o600, dir_fd=folder)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ExchangeError("busy", "This project is already syncing.") from None
            data, state = self._read()
            if not data["connected"]:
                raise ExchangeError("disconnected", "This copy is disconnected.")
            yield data, state
        finally:
            os.close(fd)

    def _next_automatic(self, data):
        if self.live_schedule and data["automatic"]:
            # An interrupted or failed check must not cause a burst on
            # relaunch. This local interval never blocks a manual retry.
            last = max(data["lastSuccess"] or 0, data.get("lastAutomatic", 0))
            return last + 60 * data["intervalMinutes"]
        return None

    def status(self):
        data, state = self._read()
        review, proposal = data["review"], data["proposal"]
        return dict(id=self.id, root=state.root, destination=data["destination"], connected=data["connected"],
                    paused=data["paused"], allowPush=data["allowPush"],
                    automatic=data["automatic"], intervalMinutes=data["intervalMinutes"],
                    nextAutomatic=self._next_automatic(data),
                    retryUntil=_retry_until(self.store, data["destination"]),
                    pending=bool(data["connected"] and (state.pending or data["intent"]
                                 or data["sent"] or review or proposal)),
                    lastSuccess=data["lastSuccess"], branch=state.upstream["branch"],
                    version=state.version, generation=state.generation, draft=state.draft is not None,
                    reviewID=review["id"] if review and not proposal else None,
                    ready=_ready(review) and not proposal,
                    ticket=proposal and proposal["ticket"],
                    changes=proposal["changes"] if proposal else [])

    def configure(self, *, paused=None, allowPush=None, disconnect=False,
                  automatic=None, intervalMinutes=None):
        with self._exclusive() as (data, _):
            if self.live_schedule and automatic is True and not (data["allowPush"] or allowPush is True):
                raise ExchangeError("warning", "Approve sending changes before enabling automatic sync.")
            for key, value in (("paused", paused), ("allowPush", allowPush), ("automatic", automatic)):
                if value is not None:
                    if type(value) is not bool:
                        raise ValueError("Expected an explicit choice.")
                    data[key] = value
            if intervalMinutes is not None:
                if type(intervalMinutes) is not int or intervalMinutes not in INTERVALS:
                    raise ExchangeError("invalid", "Select a supported sync interval.")
                data["intervalMinutes"] = intervalMinutes
            if self.live_schedule and allowPush is False:
                data["automatic"] = False
            if type(disconnect) is not bool:
                raise ValueError("Expected an explicit choice.")
            if disconnect:
                data.update(connected=False, paused=True, automatic=False, allowPush=False,
                            proposal=None, review=None)
            self._write(data)
        return self.status()

    def review(self):
        data, _ = self._read()
        review = data["review"]
        if data["proposal"] or not review:
            raise ExchangeError("review", "There is no pending review.")
        with self.store._locked(self.id) as folder:
            conflicts = [dict(path=path, reason=reason, resolution=review["choices"].get(path),
                              **_conflict(folder, review, path))
                         for path, reason in sorted(review["conflicts"].items())]
        return dict(reviewID=review["id"], conflicts=conflicts)

    def resolve(self, reviewID, choices):
        """Persist even a partial review. Recheck both sides on the next stage."""
        with self._exclusive() as (data, _):
            review = data["review"]
            if data["proposal"] or not review or reviewID != review["id"]:
                raise ExchangeError("stale", "Reopen the current review.")
            if not isinstance(choices, dict) or choices.keys() - review["conflicts"].keys():
                raise ExchangeError("review", "Select a file from this review.")
            with self.store._locked(self.id) as folder:
                for path, item in choices.items():
                    choice = item.get("choice") if isinstance(item, dict) else None
                    if choice in ("mine", "remote"):
                        review["choices"][path] = dict(choice=choice)
                    elif (choice == "combined" and isinstance(item.get("text"), str)
                          and "\0" not in item["text"] and not _conflict(folder, review, path)["binary"]):
                        item["text"].encode("utf-8")
                        review["choices"][path] = dict(choice=choice, text=item["text"])
                    else:
                        raise ExchangeError("review", "Choose a complete version of this file.")
                _record(folder, data)
        return self.status()

    def _pin(self, files):
        validate_paths(files)
        with _directory(self.store.directory) as parent, _directory(self.id, parent) as folder:
            return {path: _put(folder, content) for path, content in files.items()}

    def _merge(self, data, base, current, remote):
        """A saved resolution is valid for only one exact triple of trees."""
        review = data["review"]
        mine = dict(current.files)
        identity = dict(base=base, mine=current.hashes, commit=remote.commit)
        same = (review and all(review[key] == value for key, value in identity.items())
                and review["remote"] == self._pin(remote.files))
        resolutions = None
        if same and _ready(review):
            resolutions = {}
            for path, item in review["choices"].items():
                choice = item["choice"]
                if choice == "combined":
                    resolutions[path] = item["text"].encode("utf-8")
                else:
                    resolutions[path] = (mine if choice == "mine" else remote.files).get(path)
        # Ordinarily most of the manuscript is unchanged, including its
        # large binary assets. Avoid a second read of those immutable blobs.
        with _directory(self.store.directory) as parent, _directory(self.id, parent) as folder:
            original = {path: mine[path] if current.hashes.get(path) == digest else _blob(folder, digest)
                        for path, digest in base.items()}
        result = merge_tree(original, mine, remote, resolved=resolutions, review_renames=True)
        if isinstance(result, Review):
            if not same:
                data.update(review=dict(**identity, id=uuid4().hex, choices={},
                                        conflicts=result.conflicts, remote=self._pin(remote.files)))
                self._write(data)
            return None
        return result

    @staticmethod
    def _guard(data, transport):
        if transport.destination != data["destination"]:
            raise ExchangeError("invalidHost", "The project destination changed. Check the link.")

    def _fetch(self, data, current, transport):
        self._guard(data, transport)
        upstream = current.upstream
        remote = transport.fetch(upstream["branch"])
        self._guard(data, transport)
        validate_paths(remote.files)
        _tip(remote)
        # A tip seen during review or before a cancelled apply may be newer
        # than the baseline. Do not silently accept a rewind to the baseline.
        prior = {upstream["commit"], data.get("observed", upstream["commit"])}
        if (remote.branch != upstream["branch"] or any(
                not transport.is_ancestor(commit, remote.commit) for commit in prior)):
            raise ExchangeError("history", "Check the branch and shared history before syncing.")
        self._guard(data, transport)
        if data.get("observed") != remote.commit:
            data["observed"] = remote.commit
            self._write(data)
        if current.root not in remote.files:
            raise ExchangeError("mainFile", "The main file was removed or renamed. Check the project.")
        return remote

    def _capture(self):
        state = self.store.checked_for_sync(self.id)
        if not state.trusted:
            raise ExchangeError("trust", "Review this project before syncing.")
        if state.draft is not None:
            raise ExchangeError("draft", "Apply or discard the source draft before syncing.")
        return state

    def _propose(self, data, state, remote, result):
        if result is None:
            return
        _check_source(result, state.root, state.active)
        hashes = self._pin(result)
        if self._capture().version != state.version:
            raise ExchangeError("stale", "Edits continued during sync. Sync again when ready.")
        upstream = _tip(remote)
        changes = sorted(p for p in hashes.keys() | state.hashes.keys()
                         if hashes.get(p) != state.hashes.get(p))
        if not changes and upstream == state.upstream:
            data.update(intent=None, sent=None, review=None, lastSuccess=int(time()))
        else:
            baseline = hashes if result == remote.files else self._pin(remote.files)
            data.update(proposal=dict(ticket=uuid4().hex, time=int(time()), upstream=upstream,
                                      baseline=baseline, hashes=hashes,
                                      changes=changes, version=state.version))
        self._write(data)

    def _exchange(self, data, transport, *, captured=None):
        for _ in range(3):
            current = self._capture()
            if captured is not None and current.version != captured:
                # Only send the revision captured while the editor was quiet.
                # Manual retries can still pick up newer local edits.
                raise ExchangeError("stale", "New edits arrived during automatic sync.")
            remote = self._fetch(data, current, transport)
            if self._capture().version != current.version:
                continue
            # A prior push can have landed even if its acknowledgement never
            # arrived. Never resend before checking the entire remote history.
            intent = data["intent"]
            if intent:
                if transport.is_ancestor(intent["commit"], remote.commit):
                    data.update(sent=intent, intent=None)
                elif not transport.is_ancestor(intent["parent"], remote.commit):
                    raise ExchangeError("history", "Could not confirm the previous send.")
                else:
                    data.update(intent=None)
                self._write(data)

            sent = data["sent"]
            base = current.baseline
            if sent:
                if not transport.is_ancestor(sent["commit"], remote.commit):
                    raise ExchangeError("history", "The accepted revision disappeared.")
                base = self.store.read(self.id, sent["version"]).hashes
            result = self._merge(data, base, current, remote)
            self._guard(data, transport)
            if result is None:
                return
            if result == remote.files or sent:
                # A later local edit is never marked sent. Publish the
                # confirmed baseline first and leave the edit queued.
                return self._propose(data, current, remote, result)
            if not data["allowPush"]:
                raise ExchangeError("warning", "Choose whether to send changes through Git.")
            _check_source(result, current.root, current.active)
            proposed = transport.prepare(remote, result)
            _tip(proposed)
            self._guard(data, transport)
            if proposed.files != result or proposed.branch != remote.branch:
                raise ExchangeError("history", "The prepared files or branch changed.")
            if self._capture().version != current.version:
                continue
            # Pin the exact tree and commit before handing the send to Git.
            data.update(intent=dict(version=current.version, commit=proposed.commit,
                                    parent=remote.commit, hashes=self._pin(proposed.files)))
            self._write(data)
            if self._capture().version != current.version:
                continue
            self._guard(data, transport)
            try:
                transport.push(proposed)
            except PushRejected:
                continue
            # Acknowledged commits are part of the observed history, even
            # if the verification fetch fails. Never recreate one after a
            # collaborator has rewound the branch.
            data["observed"] = proposed.commit
            self._write(data)
            tip = self._fetch(data, current, transport)
            if not transport.is_ancestor(proposed.commit, tip.commit):
                raise ExchangeError("history", "Could not confirm the reported send.")
            self._guard(data, transport)
            data.update(sent=data["intent"], intent=None)
            self._write(data)
            latest = self._capture()
            result = self._merge(data, current.hashes, latest, tip)
            return self._propose(data, latest, tip, result)
        raise ExchangeError("stale", "The project kept changing. Sync again when ready.")

    def _background_allowed(self, data, state):
        if data["automatic"] is not True:
            raise ExchangeError("disabled", "Automatic sync is disabled.")
        if data["review"] or (data["proposal"] and data["proposal"]["changes"]):
            # Even fully chosen resolutions need an explicit Sync Now.
            raise ExchangeError("review", "Review incoming changes before syncing again.")
        if not state.trusted:
            raise ExchangeError("trust", "Review this project before syncing.")
        if state.draft is not None:
            raise ExchangeError("draft", "Apply or discard the source draft before syncing.")
        if (self.live_schedule or state.pending) and not data["allowPush"]:
            raise ExchangeError("warning", "Choose whether to send changes through Git.")

    def stage(self, transport: Transport):
        return self.stage_with(lambda: transport)

    def stage_with(self, make_transport: Callable[[], Transport], *, background=False, version=None):
        """Recheck policy *before* starting Git, even after a stale timer tick."""
        with self._exclusive() as (data, state):
            if data["paused"]:
                raise ExchangeError("paused", "Resume this project to sync.")
            if background:
                self._background_allowed(data, state)
            scheduled = background and self.live_schedule
            if (scheduled or version is not None) and (type(version) is not int or version != state.version):
                raise ExchangeError("stale", "The saved project changed before sync began.")
            self.store.checked_for_sync(self.id)
            with respect_retry(self.store, data["destination"]):
                try:
                    if scheduled:
                        now = int(time())
                        if now < self._next_automatic(data):
                            return dict(self.status(), deferred=True)
                        # Claim the slot under the exchange lock, before Git
                        # opens a connection, including across app launches.
                        data["lastAutomatic"] = now
                        self._write(data)
                    transport = make_transport()
                    if background and not self.live_schedule and isinstance(transport, OverleafTransport):
                        raise ExchangeError("disabled", "Unattended access to Overleaf is disabled.")
                    if data["proposal"]:
                        data["proposal"] = None
                        self._write(data)
                    self._exchange(data, transport, captured=version if scheduled else None)
                except TransportError as error:
                    if scheduled and isinstance(error, ExchangeError) and error.code == "stale":
                        # A send that already started has a durable intent or
                        # receipt. The next cycle reconciles it before sending.
                        return dict(self.status(), deferred=True)
                    if isinstance(error, UnsafeProject) or getattr(error, "code", "git") in {
                            "auth", "readOnly", "history", "invalidHost", "mainFile", "unsupported", "git"}:
                        data["paused"] = True
                        self._write(data)
                    raise
        return self.status()

    def apply(self, version: int, ticket: str, *, trusted: bool, background=False):
        with self._exclusive() as (data, current):
            proposal = data["proposal"]
            if data["paused"]:
                raise ExchangeError("paused", "Resume this project to sync.")
            if background:
                self._background_allowed(data, current)
            if (not proposal or proposal["ticket"] != ticket or type(version) is not int
                    or proposal["version"] != version or current.version != version):
                raise ExchangeError("stale", "This proposal is out of date. Sync again.")
            if proposal["changes"] and trusted is not True:
                raise ExchangeError("trust", "Review these changes before applying them.")
            try:
                receipt = self.store.confirm(self.id, version, upstream=proposal["upstream"],
                                             baseline=proposal["baseline"], hashes=proposal["hashes"],
                                             receipt=ticket)
            except StaleVersion:
                raise ExchangeError("stale", "New edits arrived. Sync again.") from None
            result = self.status()
            if result["version"] != receipt.version:
                raise ExchangeError("reload", "Another window saved after this exchange.")
            return result
