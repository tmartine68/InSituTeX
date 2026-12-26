"""Discover a render subset from literal project-relative TeX references.

This is a dependency walker for trusted projects, not a TeX interpreter.
Only declared inputs are eligible. Never search the host for a missing file.
"""
from collections import deque
import re

from project_paths import IMAGE_SUFFIXES, UnsafeProject, ensure_render_paths, validate_paths


_BRACED = r"\s*(?:\*\s*)?(?:\[[^\]]*\]\s*)?\{([^{}]+)\}"
_ARGS = re.compile(
    r"\\(includegraphics|bibliography|bibliographystyle|documentclass|"
    r"LoadClass|usepackage|RequirePackage)" + _BRACED)
UNBRACED_INPUT = r'\\input\s+(?P<unbraced>"[^"\r\n]+"|[^\s{}%"\\]+)'
_INPUTS = re.compile(r"\\(?:input|include)" + _BRACED + "|" + UNBRACED_INPUT)
_GRAPHICS = re.compile(r"\\graphicspath\s*\{((?:\s*\{[^{}\\]+\}\s*)+)\}")
_EXT = {"bibliography": ".bib", "bibliographystyle": ".bst",
        "documentclass": ".cls", "LoadClass": ".cls",
        "usepackage": ".sty", "RequirePackage": ".sty"}


def _literal(name):
    name = name.strip().removeprefix("./")
    validate_paths([name])
    return name


def input_paths(code: str):
    """Resolve literal inputs in source order for both staging and tagging."""
    for match in _INPUTS.finditer(code):
        raw = (match[1] or match["unbraced"]).strip()
        # Braced arguments may be computed. A quoted bare path must
        # still pass validation, including any embedded backslash.
        if not raw or (match[1] and ("\\" in raw or "#" in raw)):
            continue
        if raw.startswith('"') and raw.endswith('"'):
            raw = raw[1:-1]
        name = _literal(raw)
        yield name if name.endswith((".tex", ".sty", ".cls")) else name + ".tex"


def uses_natmove(files):
    """Recognize ACS citation handling, including a separate preamble."""
    for name,data in files.items():
        if not name.endswith(('.tex','.cls','.sty')) or not (b'achemso' in data or b'natmove' in data):
            continue
        code = re.sub(r'(?<!\\)%[^\r\n]*','',data.decode())
        for command,value in _ARGS.findall(code):
            if command in ('documentclass','LoadClass','usepackage','RequirePackage'):
                if any(item.strip() in ('achemso','natmove') for item in value.split(',')):
                    return True
    return False


def dependencies(source: str, names: set[str], graphics=None) -> set[str]:
    """Resolve literal names from the project root, never by basename."""
    if graphics is None:
        graphics = set()
    code = re.sub(r"(?<!\\)%[^\r\n]*", "", source)
    for declaration in _GRAPHICS.finditer(code):
        for entry in re.findall(r"\{([^{}]+)\}", declaration[1]):
            if entry != "./":
                graphics.add(_literal(entry.removesuffix("/")) + "/")
    found = {name for name in input_paths(code) if name in names}
    for command, value in _ARGS.findall(code):
        for raw in (value.split(",") if command in _EXT else [value]):
            if not raw.strip() or "\\" in raw or "#" in raw:
                continue
            name = _literal(raw)
            if command == "includegraphics":
                suffixes = ("",) if name.endswith(IMAGE_SUFFIXES) else IMAGE_SUFFIXES
                matches = {prefix + name + ext for prefix in ("", *graphics) for ext in suffixes
                           if prefix + name + ext in names}
                if len(matches) > 1:
                    raise UnsafeProject(f"Multiple images match {name!r}. Specify the full path and extension.")
                found.update(matches)
            else:
                ext = _EXT[command]
                candidate = name if name.endswith(ext) else name + ext
                if candidate in names:
                    found.add(candidate)
    return found


def render_inputs(files, root, active):
    """Read only referenced blobs. Include the active source even if detached."""
    names = set(files)
    validate_paths(names)
    queue = deque([root, active])
    used, graphics, figures = {}, set(), []
    while queue:
        name = queue.popleft()
        if name in used:
            continue
        ensure_render_paths([name])
        if name not in names:
            raise UnsafeProject(f"Missing source {name!r}")
        data = used[name] = files[name]
        if name.endswith((".tex", ".cls", ".sty")):
            source = data.decode("utf-8")
            if r"\includegraphics" in source:
                figures.append(source)
            queue.extend(sorted(dependencies(source, names, graphics)))
    # A class, package or preamble may declare a search path after the
    # referring chapter was visited. Resolve again with the full set.
    if graphics:
        for source in figures:
            for name in dependencies(source, names, graphics):
                if name not in used:
                    ensure_render_paths([name])
                    used[name] = files[name]
    return used
