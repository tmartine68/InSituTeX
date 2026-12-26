"""Private Git adapter for a single Overleaf project.

The native worker owns the directory, serializes exchanges and supplies a
Keychain secret over a private channel. Never invoke this module from HTTP.
Only the worker can enable a live exchange. Tests substitute local Git I/O.
"""
from __future__ import annotations

import io
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys


def _credential(args):
    """Called by Git as an isolated Python process. Never persist or prompt."""
    if len(args) != 4 or args[0] != "--credential" or args[3] != "get":
        return
    _, expected, descriptor, _ = args
    fields = {}
    for line in sys.stdin.buffer:
        if line == b"\n":
            break
        name, sep, value = line.rstrip(b"\n").partition(b"=")
        if name.endswith(b"[]"):
            # Multiple advertised authentication schemes are valid.
            continue
        if not sep or name in fields:
            return
        fields[name] = value
    if (fields.get(b"protocol") != b"https" or fields.get(b"host") != b"git.overleaf.com"
            or fields.get(b"path") != expected.encode() or fields.get(b"username") != b"git"):
        return
    with os.fdopen(int(descriptor), "rb") as reader:
        token = reader.read(4097)
    if re.fullmatch(rb"[!-~]{1,4096}", token):
        sys.stdout.buffer.write(b"username=git\npassword=" + token + b"\n\n")


if __name__ == "__main__":
    # -I -S: the helper reads only stdlib modules, never repository code.
    _credential(sys.argv[1:])
    sys.exit()


from email.utils import parsedate_to_datetime
from math import ceil
from time import time

from overleaf_sync import Files, PushRejected, Snapshot
from project_paths import TransportError, UnsafeProject, validate_paths


_RETRY_HEADER = re.compile(rb"^[ \t]*(?:remote:[ \t]*)?retry-after:[ \t]*([^\n]*)$", re.I | re.M)


class TransportFailure(TransportError):
    """No Git output, URL input or subprocess arguments are safe to display."""

    def __init__(self, code, *, retry_after=None):
        self.code = code
        self.retry_after = (retry_after if code in ("rateLimited", "server")
                            and type(retry_after) is int and 0 <= retry_after <= 253_402_300_799 else None)
        super().__init__({
            "invalidHost": "Paste the HTTPS Git URL from Overleaf’s Git panel.",
            "missingGit": "Git is unavailable. Keep editing the local copy.",
            "auth": "Overleaf needs a valid Git authentication token.",
            "readOnly": "Overleaf denied access. Check your project permissions.",
            "offline": "Could not reach Overleaf. Try again later.",
            "server": "Overleaf is temporarily unavailable. Try again later.",
            "rateLimited": "Overleaf is limiting requests. Wait before syncing again.",
            "rejected": "Overleaf declined this update. Check the project before retrying.",
            "unsupported": "This project has a missing or unsupported branch or file layout.",
            "git": "Could not verify the private Git data. Your local files were kept.",
        }[code])


def normalize_url(destination: str) -> str:
    match = isinstance(destination, str) and re.fullmatch(
        r"https://(?:git@)?git\.overleaf\.com/([0-9a-fA-F]{24})", destination)
    if not match:
        raise TransportFailure("invalidHost")
    return "https://git.overleaf.com/" + match[1].lower()


_MAC_GIT = (Path("/Library/Developer/CommandLineTools/usr/bin/git"),
            Path("/Applications/Xcode.app/Contents/Developer/usr/bin/git"))


def probe_git() -> Path:
    # /usr/bin/git is an installer shim on a clean Mac. Never call it there.
    for git in _MAC_GIT if sys.platform == "darwin" else (Path("/usr/bin/git"),):
        helper = git.parent.parent / "libexec/git-core/git-remote-https"
        if (git.is_file() and os.access(git, os.X_OK)
                and (sys.platform != "darwin" or helper.is_file() and os.access(helper, os.X_OK))):
            return git
    raise TransportFailure("missingGit")


def _ref(branch):
    if branch not in ("main", "master"):
        raise TransportFailure("unsupported")
    return "refs/heads/" + branch


def _oid(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{40}", value):
        raise TransportFailure("git")
    return value


def _retry_after(raw):
    """Read only a decimal delay or an HTTP date. Git may omit the header."""
    value = raw.strip()
    if re.fullmatch(rb"[0-9]{1,12}", value):
        return int(value)
    if not re.fullmatch(rb"[A-Za-z]{3}, \d\d [A-Za-z]{3} \d{4} \d\d:\d\d:\d\d GMT", value, re.I):
        return None
    try:
        date = parsedate_to_datetime(value.decode("ascii"))
        return max(0, ceil(date.timestamp() - time()))
    except (ValueError, OverflowError, OSError):
        return None


def _failure(operation, stdout, stderr):
    # Inspect bytes only for classification. Never pass either stream to logs.
    if operation in ("ls-remote", "push", "fetch"):
        diagnostic = stderr + (b"\n" + stdout if operation == "push" else b"")
        # Never enable curl tracing to obtain headers. A Retry-After value
        # such as 401 or 403 must not be mistaken for a permission failure.
        lower = _RETRY_HEADER.sub(b"", diagnostic).lower()
        delays = (_retry_after(value) for value in _RETRY_HEADER.findall(diagnostic))
        delay = max((d for d in delays if d is not None), default=None)
        if re.search(rb"\b401\b|authentication failed|terminal prompts disabled|invalid token"
                     rb"|http basic: access denied", lower):
            return TransportFailure("auth")
        if re.search(rb"\b429\b|too many requests|rate limit(?:ed| exceeded)", lower):
            return TransportFailure("rateLimited", retry_after=delay)
        if re.search(rb"\b403\b|permission denied|access denied|read.only|not allowed to push"
                     rb"|write access (?:denied|not granted)", lower):
            return TransportFailure("readOnly")
        if re.search(rb"\b5\d\d\b|service unavailable|internal server error|bad gateway", lower):
            return TransportFailure("server", retry_after=delay)
        if delay is not None:
            return TransportFailure("rateLimited", retry_after=delay)
        if operation == "push" and re.search(
                rb"^!\t[^\t]+\t\[rejected\] \((fetch first|non-fast-forward|stale info)\)$",
                stdout, re.M):
            return PushRejected("The project advanced before the update was sent")
        if b"couldn't find remote ref" in lower or b"non-fast-forward" in lower:
            return TransportFailure("unsupported")
        if operation == "push" and b"[remote rejected]" in stdout:
            return TransportFailure("rejected")
        return TransportFailure("offline")
    return TransportFailure("git")


def _invoke(command, cwd, env, data, pass_fds):
    with subprocess.Popen(command, cwd=cwd, env=env, pass_fds=pass_fds, start_new_session=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        try:
            stdout, stderr = p.communicate(data, timeout=45)
        except subprocess.TimeoutExpired:
            # Stop remote helpers as well. The coordinator retains any intent.
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise
        return p.returncode, stdout, stderr


class OverleafTransport:
    """Bare object cache, no checkout, user Git config, hooks or filters."""

    def __init__(self, directory: Path, destination: str, token: str):
        self._url = normalize_url(destination)
        if not isinstance(token, str) or not re.fullmatch("[!-~]{1,4096}", token):
            raise TransportFailure("auth")
        self._token = token.encode("ascii")
        self._git = probe_git()
        self._cache = directory.absolute() / "git-cache"
        self._blobs = {}
        if directory.is_symlink() or not directory.is_dir():
            raise TransportFailure("git")
        # Initialize only the minimum bare repository. No template files,
        # stored URL, credentials or config. One cache owns one destination.
        if not self._cache.exists():
            self._cache.mkdir(mode=0o700)
            for name in ("objects", "refs"):
                (self._cache / name).mkdir(mode=0o700)
            (self._cache / "HEAD").write_bytes(b"ref: refs/heads/unused\n")
            (self._cache / "destination").write_text(self._url, encoding="ascii")
        if (self._cache.is_symlink()
                or any(item.is_symlink() for item in self._cache.iterdir())
                or not (self._cache / "destination").is_file()
                or (self._cache / "destination").read_bytes() != self._url.encode("ascii")):
            raise TransportFailure("git")

    @property
    def destination(self):
        return self._url

    def _run(self, *args, data=b"", allowed=(0,)):
        network = args[0] in ("ls-remote", "fetch", "push")
        if network and (normalize_url(self._url) != self._url or self._url not in args):
            raise TransportFailure("invalidHost")
        for name in ("config", "config.worktree", "commondir", "shallow", "info/grafts",
                     "objects/info/alternates", "objects/info/http-alternates", ".netrc", ".gitconfig"):
            if os.path.lexists(self._cache / name):
                raise TransportFailure("git")
        env = {
            "PATH": str(self._git.parent) + ":/usr/bin:/bin", "LC_ALL": "C",
            "HOME": str(self._cache), "GIT_DIR": str(self._cache),
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_ATTR_NOSYSTEM": "1", "GIT_ALLOW_PROTOCOL": "https",
            "GIT_TERMINAL_PROMPT": "0", "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_AUTHOR_NAME": "In Situ TeX", "GIT_AUTHOR_EMAIL": "editor@example.invalid",
            "GIT_COMMITTER_NAME": "In Situ TeX", "GIT_COMMITTER_EMAIL": "editor@example.invalid",
        }
        command = [
            str(self._git), "--bare", "-c", "core.hooksPath=/dev/null", "-c", "gc.auto=0",
            "-c", "core.precomposeUnicode=false", "-c", "core.ignoreCase=false",
            "-c", "credential.helper=", "-c", "http.followRedirects=false",
            "-c", "http.sslVerify=true", "-c", "fetch.fsckObjects=true",
        ]
        reader = None
        try:
            if network:
                # One use per Git command. Only a pipe descriptor travels via
                # argv. Git passes the protocol, host and project ID to get.
                reader, writer = os.pipe()
                with os.fdopen(writer, "wb") as pipe:
                    pipe.write(self._token)
                helper = shlex.join([sys.executable, "-I", "-B", "-S", os.path.abspath(__file__),
                                     "--credential", self._url.rsplit("/", 1)[1], str(reader)])
                command += ["-c", "credential.useHttpPath=true", "-c", "credential.username=git",
                            "-c", "credential.helper=!" + helper]
            status, out, err = _invoke(command + list(args), self._cache, env, data,
                                       () if reader is None else (reader,))
        except subprocess.TimeoutExpired:
            raise TransportFailure("offline" if network else "git") from None
        except OSError:
            raise TransportFailure("git") from None
        finally:
            if reader is not None:
                os.close(reader)
        if status not in allowed:
            raise _failure(args[0], out, err)
        return status, out

    def _bytes(self, *args, **kwargs):
        return self._run(*args, **kwargs)[1]

    def _id(self, *args, **kwargs):
        return _oid(self._bytes(*args, **kwargs).strip().decode("ascii", "replace"))

    def _snapshot(self, branch, commit):
        tree = self._id("rev-parse", "--verify", _oid(commit) + "^{tree}")
        blobs, directories, populated = {}, set(), set()
        listing = self._bytes("ls-tree", "-rzt", tree)
        for entry in listing.split(b"\0")[:-1]:
            header, raw_path = entry.split(b"\t", 1)
            mode, kind, oid = header.split()
            try:
                path = raw_path.decode("utf-8")
            except UnicodeDecodeError:
                raise TransportFailure("unsupported") from None
            if kind == b"tree" and mode == b"040000":
                directories.add(path)
            elif kind == b"blob" and mode == b"100644" and path not in blobs:
                blobs[path] = oid
            else:
                raise UnsafeProject(f"Unsupported Git entry at {path!r}")
            populated.add(path.rpartition("/")[0])
        validate_paths(blobs)
        if not directories.issubset(populated):
            raise TransportFailure("unsupported")
        # Read raw bytes in one batch, never ask Git to apply working-tree
        # conversions. Preserve binary figures, CRLF and absent final newlines.
        output = io.BytesIO(self._bytes("cat-file", "--batch", data=b"".join(
            oid + b"\n" for oid in blobs.values())))
        files = {}
        for path, expected in blobs.items():
            oid, kind, size = output.readline().split()
            content = output.read(int(size))
            if (oid != expected or kind != b"blob" or len(content) != int(size)
                    or output.read(1) != b"\n"):
                raise TransportFailure("git")
            if content.startswith((b"version https://git-lfs.github.com/spec/v1",
                                   b"version https://hawser.github.com/spec/v1")):
                raise UnsafeProject(f"Git LFS is unsupported at {path!r}")
            files[path] = content
        self._blobs = {files[path]: oid.decode() for path, oid in blobs.items()}
        return Snapshot(branch, commit, tree, files)

    def fetch(self, branch: str | None = None) -> Snapshot:
        if branch is None:
            head = self._bytes("ls-remote", "--symref", self._url, "HEAD")
            match = re.search(rb"^ref: refs/heads/(main|master)\tHEAD$", head, re.M)
            if not match:
                raise TransportFailure("unsupported")
            branch = match[1].decode()
        ref = _ref(branch)
        self._bytes("fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
                    "--no-auto-maintenance", self._url, ref + ":" + ref)
        return self._snapshot(branch, self._id("rev-parse", "--verify", ref))

    def is_ancestor(self, older: str, newer: str) -> bool:
        status, _ = self._run("merge-base", "--is-ancestor", _oid(older), _oid(newer), allowed=(0, 1))
        return status == 0

    def prepare(self, parent: Snapshot, files: Files) -> Snapshot:
        _ref(parent.branch)
        _oid(parent.commit)
        validate_paths(files)
        root = {}
        for path, content in files.items():
            *dirs, name = path.split("/")
            entries = root
            for part in dirs:
                entries = entries.setdefault(part, {})
            oid = self._blobs.get(content)
            if oid is None:
                oid = self._id("hash-object", "-w", "--no-filters", "--stdin", data=content)
            entries[name] = "100644 blob " + oid

        def write_tree(entries):
            records = []
            for name, item in entries.items():
                if isinstance(item, dict):
                    item = "040000 tree " + write_tree(item)
                records.append(f"{item}\t{name}\0".encode())
            return self._id("mktree", "-z", data=b"".join(records))

        tree = write_tree(root)
        commit = self._id("commit-tree", tree, "-p", parent.commit, "-m", "Edit in In Situ TeX")
        return Snapshot(parent.branch, commit, tree, dict(files))

    def push(self, snapshot: Snapshot) -> None:
        ref = _ref(snapshot.branch)
        child = _oid(snapshot.commit)
        parent = self._id("rev-parse", "--verify", ref)
        headers = self._bytes("cat-file", "commit", child).partition(b"\n\n")[0]
        parents = [line for line in headers.splitlines() if line.startswith(b"parent ")]
        if (parents != [b"parent " + parent.encode()]
                or self._snapshot(snapshot.branch, child) != snapshot):
            raise TransportFailure("git")
        # Git calls this option a lease. The sole parent check above makes
        # the only allowed write a one-commit fast-forward. The explicit old
        # ID also prevents recreating a deleted branch or restoring a rewind
        # between fetch and send, which a plain non-forced push would allow.
        self._bytes("push", "--porcelain", "--no-follow-tags", "--recurse-submodules=no",
                    "--force-with-lease=" + ref + ":" + parent, self._url, child + ":" + ref)
