"""Find literal float captions without rewriting or expanding TeX source."""
import re
from typing import NamedTuple


FLOATS = {'figure','figure*','table','table*'}
WRAPPERS = {'center','flushleft','flushright','minipage','landscape'}
RAW = {'verbatim','verbatim*','Verbatim','lstlisting','minted','comment',
       'filecontents','filecontents*'}
GAP = re.compile(r'(?:[ \t\r\n]|%[^\r\n]*)*')
# Consume escapes before looking for group delimiters or comments. Also
# consume the control word being defined in e.g. \def\caption{...}.
TOKEN = re.compile(
    r'\\(?:begin|end)\s*\{([^\s{}%]+)\}'
    r'|\\verb(?![A-Za-z@])\*?([^\r\n])[^\r\n]*?\2'
    r'|\\(?:[egx]?def|(?:re)?newcommand|providecommand|DeclareRobustCommand)\*?\s*\\[A-Za-z@]+'
    r'|\\[A-Za-z@]+\*?|\\.|%[^\r\n]*|[{}\[\]]',re.S)


def command_body(source,pos,reject):
    """Read one optional argument and the required balanced braced body."""
    pos = GAP.match(source,pos).end()
    for opening,closing in (('[',']'),('{','}')):
        if not source.startswith(opening,pos):
            continue
        depth = 0
        for token in TOKEN.finditer(source,pos+1):
            t = token[0]
            if t in reject or token[1] in FLOATS:
                return None
            if t==closing and not depth:
                if opening=='{':
                    return pos+1,token.start()
                pos = GAP.match(source,token.end()).end()
                break
            if t=='{':
                depth += 1
            elif t=='}':
                depth -= 1
                if depth<0:
                    return None
        else:
            return None
    return None


class Caption(NamedTuple):
    command: int
    start: int
    end: int
    kind: str


def tag_table_caption(command,first,last):
    r"""Mark the caption where TeX actually puts it, in the probe only.

    float's \restylefloat (used for tables by achemso) stores the caption
    separately until the float is assembled. Use the same handler test as
    caption and hyperref. Loading float alone, [H] and \restylefloat* do
    not imply this behavior. Keep the markers out of moving arguments.

    Expand the local wrapper before ending its group, then execute the
    original command in the table's scope so a following \label still works.
    """
    box = r'\csname @floatcapt\endcsname'
    return (
        r'\begingroup'
        r'\long\def\InSituMark#1{'+first+'#1'+last+'}'
        r'\ifcsname @floatcapt\endcsname\ifcsname float@caption\endcsname'
        r'\expandafter\let\expandafter\InSituHandler\csname float@caption\endcsname'
        r'\expandafter\ifx\csname @float@c@table\endcsname\InSituHandler'
        r'\long\def\InSituMark#1{#1\ifvbox'+box+
        r'\global\setbox'+box+r'\vbox{'+first+r'\unvbox'+box+last+r'}\fi}'
        r'\fi\fi\fi'
        r'\expandafter\endgroup\InSituMark{'+command+'}')


def caption_ranges(source,main):
    """Yield (command start, body start, body end) in Python string offsets."""
    for caption in scan_captions(source,main):
        yield caption.command,caption.start,caption.end


def scan_captions(source,main,styles=frozenset()):
    """Identify captions by their enclosing float, independent of placement.

    The body excludes the outer braces. Wait for a matching float end before
    offering any ranges, and leave macro arguments and subfloats untouched.
    """
    if r'\caption' not in source:
        return
    active = not main
    env, pending = [],[]
    pos = depth = conditional = previous = 0
    option = False
    while token := TOKEN.search(source,pos):
        pos = token.end()
        t,name = token[0],token[1]
        if t.startswith('%'):
            continue
        adjacent = t=='[' and GAP.fullmatch(source,previous,token.start())
        previous = pos
        if conditional:
            if t.startswith(r'\if'):
                conditional += 1
            elif t==r'\fi':
                conditional -= 1
        elif t=='{':
            depth += 1
        elif t=='}':
            depth -= 1
            if depth<0:
                return
        elif depth:
            continue
        elif adjacent:
            option = True
        elif option:
            if t==']':
                option = False
        elif t in (r'\iffalse',r'\iftrue',r'\ifdefined',r'\ifx',r'\ifnum',r'\ifcase'):
            # Never decide at scan time which branch TeX will execute.
            conditional = 1
        elif name and t.startswith(r'\begin'):
            if name in RAW:
                end = r'\end{'+name+'}'
                stop = source.find(end,pos)
                if stop<0:
                    return
                pos = stop+len(end)
            elif name=='document':
                active = True
            elif active:
                env.append(name)
        elif name=='document' or t==r'\endinput':
            return
        elif name and active:
            if not env or env.pop()!=name:
                return
            if name in FLOATS and not any(e in FLOATS for e in env):
                yield from pending
                pending.clear()
        elif (active and t in (r'\caption',r'\caption*')
              and sum(e in FLOATS for e in env)==1
              and all(e in FLOATS or e in WRAPPERS or e in styles for e in env)):
            body = command_body(source,pos,(r'\caption',r'\caption*'))
            if body:
                kind = next(e for e in env if e in FLOATS).rstrip('*')
                # float can consume a trailing [continuation]. A probe
                # inserted before that argument would change its meaning.
                if kind=='table' and source.startswith('[',GAP.match(source,body[1]+1).end()):
                    continue
                pending.append(Caption(token.start(),*body,kind))
                pos = body[1]+1
