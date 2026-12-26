"""Project-relative file identities shared by rendering, local storage and sync."""
import re
from typing import Iterable
import unicodedata


class TransportError(Exception):
    """Stop the cycle. A send might have reached the other end."""


class UnsafeProject(TransportError, ValueError):
    """Do not send, check out or apply this tree."""


def validate_paths(paths: Iterable[str]) -> None:
    """Check every path component, including implicit directories, as a set."""
    seen = {}
    for path in paths:
        if not isinstance(path, str) or len(path) > 4096 or path.count("/") >= 128:
            raise UnsafeProject(f"Unsupported project path {path!r}")
        parts = path.split("/")
        prefix = []
        for i, part in enumerate(parts):
            folded = unicodedata.normalize("NFD", part.casefold())
            if (part in ("", ".", "..") or part.endswith((" ", "."))
                    or folded in (".git", "git~1", ".gitmodules")
                    or any(c in "\\:" or unicodedata.category(c) in {"Cc", "Cf", "Cs"}
                           for c in part) or len(part.encode("utf-8")) > 255):
                raise UnsafeProject(f"Unsupported path {path!r}")
            prefix.append(folded)
            key = tuple(prefix)
            is_dir = i < len(parts) - 1
            if key in seen:
                spelling, other = seen[key]
                if not is_dir or spelling != part or not other:
                    raise UnsafeProject(f"Colliding file or directory at {path!r}")
            seen[key] = (part, is_dir)


# The full manifest may contain arbitrary ancillary files. Only simple literal
# filenames can become TeX command arguments or diagnostic graphics targets.
RENDER_PATH = r'(?:\w[\w\u0300-\u036f. -]*/)*\w[\w\u0300-\u036f. -]*'
TEXT_SUFFIXES = ('.tex','.bib','.bst','.sty','.cls')
IMAGE_SUFFIXES = ('.pdf','.png','.jpg','.jpeg')


def ensure_render_paths(paths: Iterable[str]) -> None:
    """Validate the complete render subset, preserving original path spelling."""
    paths = list(paths)
    validate_paths(paths)
    for path in paths:
        if (not path.endswith(TEXT_SUFFIXES + IMAGE_SUFFIXES)
                or not re.fullmatch(RENDER_PATH, path)):
            raise UnsafeProject(f'Unsupported render input {path!r}')
