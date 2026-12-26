"""Ordinary project files on disk. Only the native project store calls this module.

The caller holds the project lock. Individual files and new or relocated
folders publish by atomic rename on the same volume. If a multi-file save is
interrupted, the store can discover the changed files against its previous
snapshot. An external editor need not honor our lock.
"""
from __future__ import annotations

from contextlib import contextmanager, suppress
import ctypes
import errno
from functools import lru_cache
from hashlib import sha256
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import sys
from unicodedata import normalize
from uuid import uuid4

from project_paths import UnsafeProject, validate_paths


class WorkingError(UnsafeProject):
    """The folder cannot be used safely."""


class WorkingExists(WorkingError):
    """The requested folder already exists. Nothing has been moved into it."""


class UnsupportedVolume(WorkingError):
    """The destination cannot safely replace files during a save."""


class WorkingChanged(WorkingError):
    """The previous snapshot no longer describes the files on disk."""


_CHANGED = "The project files changed outside In Situ TeX. Review them before saving."
_FOLDER = "Check the project folder's location, permissions and available space."
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


@contextmanager
def _checked():
    try:
        yield
    except OSError as exc:
        raise WorkingError(_FOLDER) from exc
    except UnsafeProject as exc:
        if isinstance(exc, WorkingError):
            raise
        raise WorkingError(str(exc)) from exc


def checked_path(path):
    path = Path(path)
    if path.anchor != "/" or len(path.parts) < 2 or ".." in path.parts or "\0" in str(path):
        raise WorkingError("Choose an absolute project folder.")
    # macOS aliases used for temporary folders. No user-defined links are followed.
    if sys.platform == "darwin" and path.parts[1] in ("tmp", "var"):
        return Path("/private", *path.parts[1:])
    return path


def _id(info):
    return f"{info.st_dev}:{info.st_ino}"


@contextmanager
def _walk(parts, parent=None, *, make=False, folder_id=None, outside=None):
    """Pin open directories, including each ancestor, without following links."""
    fd = os.open("/", _DIR) if parent is None else os.dup(parent)
    try:
        for part in parts:
            try:
                child = os.open(part, _DIR, dir_fd=fd)
            except FileNotFoundError:
                if not make:
                    raise
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
                else:
                    os.fsync(fd)
                child = os.open(part, _DIR, dir_fd=fd)
            os.close(fd)
            fd = child
            if outside is not None and _id(os.fstat(fd)) == outside:
                raise WorkingError("Choose a destination outside the current project folder.")
        if folder_id is not None and _id(os.fstat(fd)) != folder_id:
            raise WorkingChanged("This project folder was replaced. Check its location.")
        yield fd
    finally:
        os.close(fd)


def identity(path):
    """Use with folder_id to refuse a replacement directory at the same path."""
    with _checked(), _walk(checked_path(path).parts[1:]) as fd:
        return _id(os.fstat(fd))


def _rename(src, name, dst, target, *, exchange=False):
    """Explicit no-replace or exchange. Plain rename can clobber a new file."""
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        fn = libc.renameatx_np
        flags = 2 if exchange else 4  # RENAME_SWAP / RENAME_EXCL
    elif hasattr(libc, "renameat2"):
        fn = libc.renameat2
        flags = 2 if exchange else 1  # RENAME_EXCHANGE / RENAME_NOREPLACE
    else:
        raise WorkingError("Atomic file changes are unavailable on this system.")
    if fn(src, os.fsencode(name), dst, os.fsencode(target), flags):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def _regular(info):
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o111 or info.st_nlink != 1:
        raise WorkingError("Project files must be regular, non-executable files without links.")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _stamp(parent, name):
    return _regular(os.stat(name, dir_fd=parent, follow_symlinks=False))


def _read(parent, name, stamp):
    with os.fdopen(os.open(name, _FILE, dir_fd=parent), "rb") as file:
        if _regular(os.fstat(file.fileno())) != stamp:
            raise WorkingChanged(_CHANGED)
        data = file.read()
        if _regular(os.fstat(file.fileno())) != stamp or _stamp(parent, name) != stamp:
            raise WorkingChanged(_CHANGED)
        return data


@lru_cache(maxsize=4096)
def _digest(parent, name, stamp):
    # Keep hashes only. Include inode and change time to catch a same-size edit
    # with restored mtime or an editor's atomic replacement.
    return sha256(_read(parent, name, stamp)).hexdigest()


_AUXILIARY = (".aux", ".log", ".synctex", ".synctex.gz", ".xdv", ".fls", ".fdb_latexmk",
              ".blg", ".toc", ".lof", ".lot", ".bcf", ".run.xml", ".dvi", ".nav", ".snm",
              ".idx", ".ilg", ".ind", ".bak", ".swp", ".swo", "~")


def _scan(fd, expected, root):
    validate_paths(expected)
    # Files already in the project always take precedence over local output
    # exclusions, including real hidden files, figures and committed .bbl files.
    canonical = {normalize("NFD", name): name for name in expected}
    tracked_dirs = {str(d) for name in canonical for d in PurePosixPath(name).parents}
    main = PurePosixPath(normalize("NFD", root))
    outputs = {str(p.with_suffix(ext)) for p in (main, PurePosixPath(main.name))
               for ext in (".pdf", ".out", ".bbl")}
    seen, changes = set(), {}

    def visit(parent, prefix):
        for name in os.listdir(parent):
            key = normalize("NFD", prefix + name)
            path = canonical.get(key, prefix + name)
            if key not in canonical and key not in tracked_dirs:
                if (name.startswith(".") or name.startswith("#") and name.endswith("#")
                        or name.endswith(_AUXILIARY) or key in outputs):
                    continue
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                if key in canonical:
                    raise WorkingChanged(_CHANGED)
                validate_paths([key])
                with _walk([name], parent) as subdir:
                    visit(subdir, prefix + name + "/")
                continue
            if path in seen:
                raise WorkingError("Two names refer to the same project file.")
            if path not in expected:
                validate_paths([path])
            seen.add(path)
            stamp = _regular(info)
            if path not in expected or _digest(parent, name, stamp) != expected[path]:
                changes[path] = _read(parent, name, stamp)

    visit(fd, "")
    validate_paths(seen)
    changes.update({name: None for name in expected.keys() - seen})
    return changes


def scan(path, expected, root, *, folder_id=None):
    """Read external additions, edits and deletions against a path → SHA-256 map."""
    with _checked(), _walk(checked_path(path).parts[1:], folder_id=folder_id) as fd:
        return _scan(fd, expected, root)


def _temporary():
    return ".insitutex-" + uuid4().hex


def _write(parent, name, data, mode=0o600):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(name, flags, mode, dir_fd=parent), "wb") as output:
        try:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        except BaseException:
            with suppress(OSError):
                os.unlink(name, dir_fd=parent)
            raise


def _publish(parent, name, data, expected):
    """Write one verified file, inspecting any displaced file before removing it."""
    temp = _temporary()
    original = None
    if expected is not None:
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        original = _regular(info)
        if not info.st_mode & 0o222:
            raise WorkingError("A project file is read-only.")
        if _digest(parent, name, original) != expected:
            raise WorkingChanged(_CHANGED)
    if data is not None:
        _write(parent, temp, data, info.st_mode & 0o666 if original else 0o600)
    try:
        if original is None:
            _rename(parent, temp, parent, name)
        else:
            # Exchange keeps the old bytes addressable in case another editor won
            # the race after validation. A deletion first parks the old file.
            swap = data is not None
            _rename(parent, name, parent, temp, exchange=swap)
    except OSError as exc:
        if data is not None:
            with suppress(OSError):
                os.unlink(temp, dir_fd=parent)
        if isinstance(exc, (FileExistsError, FileNotFoundError)):
            raise WorkingChanged(_CHANGED) from exc
        raise
    if original is not None:
        try:
            displaced = _stamp(parent, temp)
            if (displaced[:2] != original[:2] or
                    sha256(_read(parent, temp, displaced)).hexdigest() != expected):
                raise WorkingChanged(_CHANGED)
        except (OSError, WorkingError) as exc:
            try:
                if swap and _digest(parent, name, _stamp(parent, name)) != sha256(data).hexdigest():
                    raise WorkingChanged(_CHANGED)
                _rename(parent, temp, parent, name, exchange=swap)
            except (OSError, WorkingError) as conflict:
                raise WorkingChanged(f"Concurrent changes. A recovery copy remains at {temp}.") from conflict
            if swap:
                os.unlink(temp, dir_fd=parent)
            raise WorkingChanged(_CHANGED) from exc
        os.unlink(temp, dir_fd=parent)
    os.fsync(parent)


def apply(path, expected, changes, root, *, folder_id=None):
    """Update exactly the named files. Stop on drift, including unrelated edits."""
    with _checked(), _walk(checked_path(path).parts[1:], folder_id=folder_id) as fd:
        validate_paths(expected.keys() | changes.keys())
        if _scan(fd, expected, root):
            raise WorkingChanged(_CHANGED)
        for name, data in changes.items():
            if ((data is None and name not in expected)
                    or (data is not None and not isinstance(data, bytes))):
                raise WorkingError("Expected project bytes or an explicit deletion.")
        for name, data in changes.items():
            if data is not None and sha256(data).hexdigest() == expected.get(name):
                continue
            *parts, leaf = name.split("/")
            with _walk(parts, fd, make=data is not None) as parent:
                _publish(parent, leaf, data, expected.get(name))


def _publish_folder(parent, name, dest, target, token):
    if _id(os.stat(name, dir_fd=parent, follow_symlinks=False)) != token:
        raise WorkingChanged("The project folder changed during its move.")
    try:
        _rename(parent, name, dest, target)
    except FileExistsError as exc:
        raise WorkingExists("A folder or file with this name already exists.") from exc
    if _id(os.stat(target, dir_fd=dest, follow_symlinks=False)) != token:
        raise WorkingChanged("The project folder changed during its move.")
    os.fsync(dest)
    if parent != dest:
        os.fsync(parent)


def _check_replacement(folder):
    # A volume can support creating the folder yet reject the exchange used
    # on every subsequent edit. Probe inside our unpublished staging folder.
    first, second = _temporary(), _temporary()
    _write(folder, first, b"a")
    _write(folder, second, b"b")
    try:
        _rename(folder, first, folder, second, exchange=True)
    except OSError as error:
        if error.errno in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EINVAL):
            raise UnsupportedVolume("Choose an APFS volume for this project.") from error
        raise
    os.unlink(first, dir_fd=folder)
    os.unlink(second, dir_fd=folder)


def create(path, files):
    """Publish a complete new folder only if its name remains available."""
    with _checked():
        path = checked_path(path)
        validate_paths(files)
        with _walk(path.parts[1:-1], make=True) as parent:
            try:
                os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise WorkingExists("A folder or file with this name already exists.")
            staged = _temporary()
            os.mkdir(staged, 0o700, dir_fd=parent)
            with _walk([staged], parent) as fd:
                token = _id(os.fstat(fd))
                try:
                    _check_replacement(fd)
                    for name, data in files.items():
                        *parts, leaf = name.split("/")
                        with _walk(parts, fd, make=True) as folder:
                            _write(folder, leaf, data)
                            os.fsync(folder)
                    _publish_folder(parent, staged, parent, path.name, token)
                except BaseException:
                    # Only our hidden staging directory can be cleaned up. Leave
                    # it alone on interpreters without fd-relative deletion.
                    if sys.version_info >= (3, 11) and shutil.rmtree.avoids_symlink_attacks:
                        with suppress(OSError):
                            if _id(os.stat(staged, dir_fd=parent, follow_symlinks=False)) == token:
                                shutil.rmtree(staged, dir_fd=parent)
                    raise
            return token


def move(path, newpath, *, folder_id=None):
    """Preserve all files, including local artifacts, in a same-volume move."""
    with _checked():
        path, newpath = checked_path(path), checked_path(newpath)
        if newpath.is_relative_to(path):
            raise WorkingError("Choose a destination outside the current project folder.")
        with _walk(path.parts[1:-1]) as parent, _walk([path.name], parent, folder_id=folder_id) as fd:
            token = _id(os.fstat(fd))
            with _walk(newpath.parts[1:-1], make=True, outside=token) as dest:
                _publish_folder(parent, path.name, dest, newpath.name, token)
            return token
