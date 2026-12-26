"""Offline test fixture only. No project checkout, URL input or editor hooks."""

import fcntl
import io
import re
import subprocess
from pathlib import Path

from overleaf_sync import PushRejected, Snapshot, TransportError, UnsafeProject, validate_paths


def _ref(branch):
    if branch not in ("main", "master"):
        raise TransportError("Missing or unsupported fixture branch")
    return "refs/heads/" + branch


def _oid(value):
    if not re.fullmatch("[0-9a-f]{40}", value):
        raise TransportError("Invalid fixture object ID")
    return value


class _Repo:
    """Each participant has a separate, disposable bare object store."""

    def __init__(self, root, name, branch=None):
        self.path = root / name
        self._known_blobs = {}
        self.env = {
            "PATH": "/usr/bin:/bin", "HOME": str(root), "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_ATTR_NOSYSTEM": "1", "GIT_ALLOW_PROTOCOL": "file",
            "GIT_TERMINAL_PROMPT": "0", "GIT_CEILING_DIRECTORIES": str(root),
            "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": name + "@example.invalid",
            "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": name + "@example.invalid",
        }
        if branch:
            self.path.mkdir()
            self.git("init", "--bare", "--template=", "--object-format=sha1",
                     "--initial-branch=" + branch)

    def run(self, *args, data=b"", allowed=(0,)):
        command = ["/usr/bin/git", "-c", "core.hooksPath=/dev/null", "-c", "gc.auto=0",
                   "-c", "core.precomposeUnicode=false", "-c", "core.ignoreCase=false", *args]
        try:
            result = subprocess.run(command, cwd=self.path, env=self.env, input=data,
                                    capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise TransportError(f"Fixture Git {args[0]} failed") from exc
        if result.returncode not in allowed:
            raise TransportError(result.stderr.decode(errors="replace").strip())
        return result

    def git(self, *args, **kwargs):
        return self.run(*args, **kwargs).stdout

    def snapshot(self, branch, ref):
        commit, tree = self.git("rev-parse", ref + "^{commit}", ref + "^{tree}").decode().split()
        blobs = {}
        for entry in self.git("ls-tree", "-rz", tree).split(b"\0")[:-1]:
            header, raw_path = entry.split(b"\t", 1)
            mode, kind, oid = header.split()
            try:
                path = raw_path.decode("utf-8")
            except UnicodeDecodeError:
                raise UnsafeProject(f"Invalid UTF-8 path {raw_path!r}") from None
            if mode != b"100644" or kind != b"blob" or path in blobs:
                raise UnsafeProject(f"Unsupported Git entry {mode.decode()} at {path!r}")
            blobs[path] = oid
        validate_paths(blobs)
        # Read raw blobs in one batch. No clean/smudge filters or line conversions.
        output = io.BytesIO(self.git("cat-file", "--batch", data=b"".join(
            oid + b"\n" for oid in blobs.values())))
        files = {}
        for path, expected in blobs.items():
            oid, kind, size = output.readline().split()
            content = output.read(int(size))
            if (oid != expected or kind != b"blob" or len(content) != int(size)
                    or output.read(1) != b"\n"):
                raise TransportError(f"Invalid Git blob at {path!r}")
            files[path] = content
        # Reuse the last read's local object IDs for unchanged figures and sources.
        self._known_blobs = {files[path]: oid.decode() for path, oid in blobs.items()}
        return Snapshot(branch, commit, tree, files)

    def commit(self, branch, files, parent=None, *, message="Edit paper", modes=None):
        # Only the corruption fixture may deliberately bypass path validation.
        if modes is None:
            validate_paths(files)
        root = {}
        for path, content in files.items():
            *folders, name = path.split("/")
            entries = root
            for folder in folders:
                entries = entries.setdefault(folder, {})
            mode = (modes or {}).get(path, "100644")
            if mode == "160000":
                entries[name] = f"160000 commit {parent}"
            else:
                oid = self._known_blobs.get(content)
                if oid is None:
                    oid = self.git("hash-object", "-w", "--stdin", data=content).strip().decode()
                entries[name] = f"{mode} blob {oid}"

        def write_tree(entries):
            records = []
            for name, item in entries.items():
                if isinstance(item, dict):
                    item = "040000 tree " + write_tree(item)
                records.append(f"{item}\t{name}\0".encode("utf-8", "surrogateescape"))
            return self.git("mktree", "-z", data=b"".join(records)).strip().decode()

        tree = write_tree(root)
        parents = ("-p", _oid(parent)) if parent else ()
        commit = self.git("commit-tree", tree, *parents, "-m", message).strip().decode()
        return Snapshot(branch, commit, tree, dict(files))


class _Client(_Repo):
    def __init__(self, root, name, branch=None):
        super().__init__(root, name, branch)
        self._url = (root / "origin").as_uri()
        self.destination = self._url

    def fetch(self, branch=None):
        if branch is None:
            advertised = self.git("ls-remote", "--symref", self._url, "HEAD")
            match = re.search(rb"^ref: refs/heads/(main|master)\tHEAD$", advertised, re.M)
            if not match:
                raise TransportError("Missing or unsupported default branch")
            branch = match[1].decode()
        self.git("fetch", "--no-tags", "--no-recurse-submodules", self._url, _ref(branch))
        return self.snapshot(branch, "FETCH_HEAD")

    def is_ancestor(self, older, newer):
        result = self.run("merge-base", "--is-ancestor", _oid(older), _oid(newer), allowed=(0, 1))
        return result.returncode == 0

    def prepare(self, parent, files):
        return self.commit(parent.branch, files, parent.commit)

    def push(self, snapshot):
        ref = _ref(snapshot.branch)
        commit = _oid(snapshot.commit)
        # Ordinary pushes can race. Only destructive fixture operations are
        # excluded during this check and send. Plain Git would otherwise
        # allow branch creation or restoring the history of a rewound tip.
        with (self.path.parent / "admin.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            advertised = self.git("ls-remote", "--refs", self._url, ref).decode().split()
            if not advertised:
                raise TransportError("Remote branch disappeared")
            history = self.git("rev-list", commit).decode().splitlines()
            if advertised[0] in history[2:]:
                raise UnsafeProject("Remote branch was rolled back")
            result = self.run("push", "--porcelain", self._url, commit + ":" + ref,
                              allowed=(0, 1))
        if result.returncode:
            if re.search(rb"^!\t[^\t]+\t\[rejected\] \((fetch first|non-fast-forward)\)$",
                         result.stdout, re.M):
                raise PushRejected("Remote advanced during push")
            raise TransportError(result.stderr.decode(errors="replace").strip())


class Fixture:
    """Use only in a TemporaryDirectory. No existing repository is accepted."""

    def __init__(self, directory: Path, branch: str, files: dict[str, bytes]):
        self.ref = _ref(branch)
        self.branch = branch
        self.root = directory.resolve() / "fixture-git"
        self.root.mkdir(mode=0o700)
        self.origin = _Repo(self.root, "origin", branch)
        seed = self.origin.commit(branch, files, message="Synthetic paper")
        self.origin.git("update-ref", self.ref, seed.commit)
        self.client = _Client(self.root, "editor", branch)
        self.browser = _Client(self.root, "browser", branch)

    def tip(self):
        return self.origin.snapshot(self.branch, self.ref)

    def head(self):
        return self.origin.git("rev-parse", "--verify", self.ref).strip().decode()

    def count(self):
        return int(self.origin.git("rev-list", "--count", self.ref))

    def publish(self, files):
        revision = self.browser.prepare(self.browser.fetch(), files)
        self.browser.push(revision)
        return revision

    def reopen(self):
        return _Client(self.root, "editor")

    def _replace_tip(self, *args):
        with (self.root / "admin.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.origin.git("update-ref", *args)

    def lose_branch(self):
        self._replace_tip("-d", self.ref)

    def rewind(self, commit):
        self._replace_tip(self.ref, _oid(commit))

    def rewrite(self, files):
        revision = self.origin.commit(self.branch, files, message="Unrelated fixture history")
        self._replace_tip(self.ref, revision.commit)
        return revision

    def unsafe(self, path, mode="100644"):
        current = self.tip()
        if isinstance(path, bytes):
            path = path.decode("utf-8", "surrogateescape")
        files = {**current.files, path: b"../outside"}
        revision = self.origin.commit(self.branch, files, current.commit, modes={path: mode})
        self._replace_tip(self.ref, revision.commit)
        return revision.commit
