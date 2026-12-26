"""Conservative three-way merge of one ordinary project file.

Only matching bytes, or matching UTF-8 source spans, establish correspondence.
No TeX expansion, newline conversion or automatic conflict resolution.
"""
from bisect import bisect_left
import re
from typing import NamedTuple
import unicodedata


class Conflict(Exception):
    """The caller must keep all three snapshots for review."""


def merge(base: bytes | None, local: bytes | None, remote: bytes | None,
          *, text: bool) -> bytes | None:
    """Return the merged bytes or absence. Raise Conflict for review."""
    if local == remote or remote == base:
        return local
    if local == base:
        return remote
    if base is None:
        raise Conflict("Both authors added different files")
    if local is None or remote is None:
        raise Conflict("One author deleted a file the other edited")
    if not text:
        raise Conflict("Both authors changed an opaque file")

    sources = (base, local, remote)
    if max(map(len, sources)) > 2 * 1024 * 1024:
        raise Conflict("File too large for automatic text comparison")
    if any(b"\0" in s for s in sources):
        raise Conflict("Binary or unsupported text encoding")
    try:
        b, l, r = (s.decode("utf-8") for s in sources)
    except UnicodeDecodeError:
        raise Conflict("Unsupported text encoding") from None
    return _combine(b, l, r, "line", _Budget()).encode("utf-8")


# A command and its literal arguments stay together, including options,
# nested groups and multi-line keys. A numeric value is a single token
# even when the two authors happened to touch different digits.
_TOKEN = re.compile(
    r"(?P<math>\$\$?|\\[(\[]|\\begin\{(?:equation|align|gather|multline|math|displaymath)\*?\})|"
    r"(?P<command>\\[a-zA-Z@]+\*?)|\\.|%[^\r\n]*|"
    r"@\w+\s*[{(]\s*[^,\r\n]+|"
    r"(?:[+−-][ \t]*)?(?:\d+(?:[.,]\d+)*|\.\d+)(?:[EeDd][+−-]?\d+)?|"
    r"\w+(?:(?<=\d)(?:[.,]\d+)+(?:[EeDd][+−-]?\d+)?)?|\r\n?|\n|\S"
)
_GROUP = re.compile(r"\\.|%[^\r\n]*|[{}\[\]]")
_TRIVIA = re.compile(r"\s+|%[^\r\n]*")
_PRIMITIVE = re.compile(r"\s*\\(?:[a-zA-Z@]+|.)[^{\r\n%]*")
_MATH = re.compile(r"\\end\{[a-zA-Z*]+\}|\\.|%[^\r\n]*|\$\$?")
_MARGIN = " \t,.;:!?"
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\U00020000-\U0002ffff]+")
_VALUE_END = re.compile(r"\d(?:\$|\\\))?$")


def _math_end(s, opening):
    start = opening[0]
    end = {r"\(": r"\)", r"\[": r"\]"}.get(start, start.replace(r"\begin", r"\end"))
    for mark in _MATH.finditer(s, opening.end()):
        if mark[0] == end:
            return mark.end()
    raise Conflict("Unclosed math delimiter")


def _arguments(s, pos):
    while True:
        opening = pos
        while gap := _TRIVIA.match(s, opening):
            opening = gap.end()
        if opening == len(s) or s[opening] not in "[{":
            return pos
        stack = [s[opening]]
        for mark in _GROUP.finditer(s, opening + 1):
            c = mark[0]
            if c == "{" or (c == "[" and stack[-1] == "["):
                stack.append(c)
            elif c == "}" or (c == "]" and stack[-1] == "["):
                if stack.pop() != ("{" if c == "}" else "["):
                    raise Conflict("Ambiguous LaTeX group")
                if not stack:
                    pos = mark.end()
                    break
        else:
            raise Conflict("Unclosed LaTeX group")


def _spans(s, level):
    """Yield exact line, token or Unicode character boundaries in s."""
    if level == "character":
        for i in range(len(s)):
            yield i, i + 1
        return

    start = pos = 0
    while m := _TOKEN.search(s, pos):
        pos = m.end()
        if m.lastgroup == "math":
            pos = _math_end(s, m)
        elif m.lastgroup == "command":
            if m[0] in (r"\def", r"\edef", r"\gdef", r"\xdef"):
                definition = _PRIMITIVE.match(s, pos)
                if not definition:
                    raise Conflict("Ambiguous macro definition")
                pos = definition.end()
            pos = _arguments(s, pos)
        if level == "token":
            # Preserve decomposed accents and joined emoji with their base.
            while pos < len(s) and not s[pos].isascii():
                if unicodedata.category(s[pos]).startswith("M") or "🏻" <= s[pos] <= "🏿":
                    pos += 1
                elif s[pos] == "\u200d" and pos + 1 < len(s):
                    pos += 2
                else:
                    break
            if s[m.start():pos] not in _MARGIN:
                yield m.start(), pos
        elif m[0] in ("\r", "\r\n", "\n"):
            yield start, pos
            start = pos
    if level == "line" and start < len(s):
        yield start, len(s)


def _units(s, level):
    spans = []
    for span in _spans(s, level):
        if len(spans) >= 50000:
            raise Conflict("Too many source spans to compare safely")
        spans.append(span)
    return spans


class _Budget:
    """One limit shared by both sides and all refinements in a file."""
    remaining = 400_000


def _anchors(a, b, left, right, budget):
    """Find a unique longest common subsequence of exact source spans.

    For every matching pair, record the longest chain ending there. Visit
    each row backwards so two matches on that row cannot extend each other.
    During traceback, two possible predecessors mean two equally good
    source alignments. Choosing either could relocate an author's edit.
    """
    indices = {}
    for j, (p, q) in enumerate(right):
        indices.setdefault(b[p:q], []).append(j)
    ends, levels = [], []
    for i, (p, q) in enumerate(left):
        matches = indices.get(a[p:q], ())
        budget.remaining -= len(matches)
        if budget.remaining < 0:
            raise Conflict("Too many repeated source spans to compare safely")
        for j in reversed(matches):
            k = bisect_left(ends, j)
            if k == len(ends):
                ends.append(j)
                levels.append([])
            else:
                ends[k] = j
            levels[k].append((i, j))

    i, j = len(left), len(right)
    anchors = []
    for candidates in reversed(levels):
        valid = [(x, y) for x, y in candidates if x < i and y < j]
        if len(valid) != 1:
            raise Conflict("Repeated source has more than one alignment")
        i, j = valid[0]
        anchors.append((i, j))
    return reversed(anchors)


class _Edit(NamedTuple):
    start: int
    end: int
    replacement: str
    grows: bool = False


def _edits(base, other, level, left, budget):
    """Express all gaps between common anchors in base coordinates."""
    right = _units(other, level)
    anchors = _anchors(base, other, left, right, budget)
    p = q = prev_i = prev_j = 0
    for i, j in [*anchors, (len(left), len(right))]:
        end, after = left[i] if i < len(left) else (len(base), len(base))
        stop, following = right[j] if j < len(right) else (len(other), len(other))
        # Spaces and punctuation separate words but make poor anchors.
        # Exclude unchanged margins without rewriting the actual spaces.
        if level == "token":
            while p < end and q < stop and base[p] == other[q] and base[p] in _MARGIN:
                p += 1
                q += 1
            while p < end and q < stop and base[end-1] == other[stop-1] and base[end-1] in _MARGIN:
                end -= 1
                stop -= 1
        old, new = base[p:end], other[q:stop]
        if old != new:
            grows = (j - prev_j > i - prev_i or new.startswith(old) or new.endswith(old)
                     or len(new.rstrip(_MARGIN)) < len(new) and old == old.rstrip(_MARGIN))
            yield _Edit(p, end, new, grows)
        p, q = after, following
        prev_i, prev_j = i + 1, j + 1


def _boundaries(base, changes, level):
    """A replacement can conceal an insertion adjoining the other edit.

    For example, replacing A with B plus a note can cover the same note
    the other author added after A. Emit a shared insertion once, and
    decline adjacent expansions where no unique split is established.
    """
    checked = []
    for edit, side in changes:
        if checked and checked[-1][1] != side:
            prev = checked[-1][0]
            if (prev.grows and edit.grows and prev.end <= edit.start
                    and not base[prev.end:edit.start].strip(_MARGIN)):
                if prev == edit:
                    continue
                if (prev.start == prev.end == edit.start < edit.end
                        and edit.replacement.startswith(prev.replacement)):
                    checked.pop()
                elif (prev.start < prev.end == edit.start == edit.end
                      and prev.replacement.endswith(edit.replacement)):
                    continue
                else:
                    raise Conflict("Competing insertions at a shared boundary")
            # A changed number and a separately changed unit can silently
            # manufacture a third measurement. Do not guess what the
            # following word means or try to convert scientific units.
            elif (level == "token" and prev.end <= edit.start
                  and not base[prev.end:edit.start].strip(" \t~")
                  and _VALUE_END.search(base[prev.start:prev.end])
                  and re.match(r"[ \t~]*[\w°\\]", base[edit.start:edit.end] or edit.replacement)):
                raise Conflict("A value and its possible unit changed together")
        checked.append((edit, side))
    return checked


def _splice(source, start, end, edits):
    out = []
    for edit in edits:
        out.extend((source[start:edit.start], edit.replacement))
        start = edit.end
    out.append(source[start:end])
    return "".join(out)


def _combine(base, local, remote, level, budget):
    left = _units(base, level)
    changes = sorted((edit, side) for side, version in enumerate((local, remote))
                     for edit in _edits(base, version, level, left, budget))
    changes = _boundaries(base, changes, level)
    result = []
    n = 0
    while n < len(changes):
        edit, side = changes[n]
        start, end = edit.start, edit.end
        group = ([], [])
        group[side].append(edit)
        n += 1
        # Coalesce intersecting replacement ranges.
        while n < len(changes):
            next_edit, side = changes[n]
            if next_edit.start >= end:
                break
            group[side].append(next_edit)
            end = max(end, next_edit.end)
            n += 1

        a, b = group
        if not a or not b or a == b:
            result.extend(a or b)
            continue
        old = base[start:end]
        mine, theirs = (_splice(base, start, end, edits) for edits in group)
        if not mine or not theirs:
            raise Conflict("A deleted region was also edited")
        if level == "line":
            finer = "token"
        elif level == "token" and (all(_CJK.fullmatch(t) for t in (old, mine, theirs))
                                   or old.isalpha() and old.lower() == mine.lower() == theirs.lower()):
            # Refine unsegmented text and independent capitalization edits.
            # Avoid creating a new word from competing spelling corrections.
            finer = "character"
        else:
            raise Conflict("Overlapping changes to the same source")
        result.append(_Edit(start, end, _combine(old, mine, theirs, finer, budget)))
    return _splice(base, 0, len(base), result)
