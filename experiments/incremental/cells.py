"""Editable bodies of literal LaTeX alignment cells, in Python string offsets."""
from bisect import bisect_right
from collections import Counter, defaultdict
import re
from typing import NamedTuple

from captions import GAP, RAW, TOKEN, WRAPPERS


class Cell(NamedTuple):
    start: int
    end: int
    table: int
    row: int
    column: int


TABLES = {'tabular','tabular*'}
CONTAINERS = WRAPPERS | {'table','table*'}
# Consume whole control sequences (in particular \&, \%, \{ and \}) before
# testing for separators. Literal runs let us trim only surrounding trivia.
ARGUMENT = re.compile(TOKEN.pattern + r'|[()]',re.S)
CONTENT = re.compile(TOKEN.pattern + r'|&|\$|[^\\%{}&$\[\] \t\r\n]+',re.S)
SEPARATORS = {'&',r'\\',r'\tabularnewline',r'\tabularnewline*'}
RULES = {r'\hline':'', r'\cline':'{', r'\toprule':'[', r'\midrule':'[',
         r'\bottomrule':'[', r'\addlinespace':'[', r'\cmidrule':'[({',
         r'\morecmidrules':'', r'\specialrule':'{{{'}
UNSAFE = {r'\input',r'\include',r'\endinput',r'\noalign',r'\omit',r'\span',
          r'\cr',r'\crcr',r'\multirow',r'\rowcolor',r'\catcode',r'\halign',
          r'\begin',r'\end',r'\else',r'\fi',r'\loop',r'\repeat',r'\foreach'}
DEFINITION = re.compile(r'\\(?:[egx]?def|(?:re)?newcommand|providecommand|DeclareRobustCommand)\b')
# Unknown top-level commands could expand into arbitrary rows. Accept common
# formatting commands and inline math, with the exact command in the editor.
TEXT_COMMANDS = set("""
    textbf textit texttt textrm textsc textsf textsl textup textnormal emph
    underline strut shortstack parbox raisebox makebox hspace vspace newline
    ref pageref eqref cref Cref cite citep citet citenum url href TeX LaTeX
    ensuremath num SI si qty unit AA textsuperscript
""".split())


def _argument(source,pos,opening,limit):
    """Read a required group or optional [] / () argument, respecting braces."""
    pos = GAP.match(source,pos,limit).end()
    if not source.startswith(opening,pos,limit):
        if opening=='{':
            raise ValueError
        return pos,pos
    closing = {'{':'}','[':']','(':')'}[opening]
    depth = 0
    for token in ARGUMENT.finditer(source,pos+1,limit):
        t = token[0]
        if t==closing and depth==0:
            return pos,token.end()
        if t=='{':
            depth += 1
        elif t=='}':
            depth -= 1
            if depth<0:
                break
    raise ValueError


def _skip(source,pos,syntax,limit):
    for opening in syntax:
        _,pos = _argument(source,pos,opening,limit)
    return GAP.match(source,pos,limit).end()


def _row_start(source,pos,limit):
    pos = GAP.match(source,pos,limit).end()
    while (token := TOKEN.match(source,pos,limit)) and token[0] in RULES:
        pos = _skip(source,token.end(),RULES[token[0]],limit)
    return pos


def _multicolumn(source,pos,limit):
    """Keep the span, column format and outer braces out of the editor."""
    a,b = _argument(source,pos,'{',limit)
    count = source[a+1:b-1].strip()
    if not re.fullmatch('[1-9][0-9]{0,4}',count):
        raise ValueError
    _,b = _argument(source,b,'{',limit)
    a,b = _argument(source,b,'{',limit)
    start = GAP.match(source,a+1,b-1).end()
    end,inner = _body(source,start,b-1)
    pos = GAP.match(source,b,limit).end()
    separator = CONTENT.match(source,pos,limit)
    if inner or (separator and separator[0] not in SEPARATORS):
        raise ValueError
    return start,end,int(count),separator


def _body(source,start,limit):
    """Find the last significant token and the next top-level separator."""
    end = start
    depth = 0
    math = None
    for token in CONTENT.finditer(source,start,limit):
        t = token[0]
        if t.startswith('%'):
            continue
        if (token[1] or t in UNSAFE or t in RULES or t==r'\multicolumn' or
                t.startswith(r'\if') or DEFINITION.match(t)):
            raise ValueError
        if t=='{':
            depth += 1
        elif t=='}':
            depth -= 1
            if depth<0:
                raise ValueError
        elif not depth:
            if t in SEPARATORS:
                if math:
                    raise ValueError
                return end,token
            if t==math:
                math = None
            elif t in ('$',r'\('):
                if math:
                    raise ValueError
                math = '$' if t=='$' else r'\)'
            elif not math and t.startswith('\\') and t[1].isalpha() and t[1:].rstrip('*') not in TEXT_COMMANDS:
                raise ValueError
        end = token.end()
    if depth or math:
        raise ValueError
    return end,None


def _cells(source,name,table,pos,limit):
    pos = _skip(source,pos,'{[{' if name=='tabular*' else '[{',limit)
    start = _row_start(source,pos,limit)
    row = column = 1
    while start<limit or column>1:
        token = TOKEN.match(source,start,limit)
        if token and token[0]==r'\multicolumn':
            start,end,width,separator = _multicolumn(source,token.end(),limit)
        else:
            width = 1
            end,separator = _body(source,start,limit)
        yield Cell(start,end,table,row,column)
        if not separator:
            return
        pos = separator.end()
        if separator[0]=='&':
            column += width
            start = GAP.match(source,pos,limit).end()
        else:
            row,column = row+1,1
            if separator[0]==r'\\' and source.startswith('*',pos):
                pos += 1
            start = _row_start(source,_skip(source,pos,'[',limit),limit)


def scan_cells(source,main,styles=frozenset()):
    """Yield a table only after its boundaries and all cells have been read."""
    if 'tabular' not in source:
        return
    active = not main
    env = []
    table = depth = conditional = pos = previous = 0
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
        elif adjacent and not any(e in TABLES for e,_ in env):
            try:
                _,pos = _argument(source,token.start(),'[',len(source))
                previous = pos
            except ValueError:
                return
        elif t in (r'\iffalse',r'\iftrue',r'\ifdefined',r'\ifx',r'\ifnum',r'\ifcase'):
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
                env.append((name,pos))
        elif name=='document' or t==r'\endinput':
            return
        elif name and active:
            if not env or env[-1][0]!=name:
                return
            _,start = env.pop()
            if name in TABLES and all(e in CONTAINERS or e in styles for e,_ in env):
                table += 1
                try:
                    cells = list(_cells(source,name,table,start,token.start()))
                except ValueError:
                    continue
                yield from cells


def ruled_cells(pairs,clean,tagged):
    """Expand verified cell markers only within a matching four-sided grid.

    XeLaTeX emits a vertical stroke per row boundary and horizontal rules
    across the table. A rule alone never establishes source identity.
    """
    def strokes(log):
        return {tuple(round(v,3) for v in box) for kind,box in log if kind=='stroke-path'}
    horizontal = []
    vertical = defaultdict(list)
    for x,y,r,b in strokes(clean) & strokes(tagged):
        if 0<r-x<=2 and b-y>3:
            vertical[y,b].append((x+r)/2)
        elif 0<b-y<=2 and r-x>3:
            horizontal.append((x,(y+b)/2,r))
    frames = {}
    for (top,bottom),columns in vertical.items():
        if len(columns)<2:
            continue
        columns.sort()
        upper = [(x,r) for x,y,r in horizontal if abs(y-top)<.05]
        lower = [(x,r) for x,y,r in horizontal if abs(y-bottom)<.05]
        if not upper or not lower:
            continue
        for key,_,_,(x,y),(end_x,end_y) in pairs:
            if not (top<y<bottom and top<end_y<bottom):
                continue
            j = bisect_right(columns,x)
            if not 0<j<len(columns):
                continue
            left,right = columns[j-1:j+1]
            if left<end_x<right and all(any(a<=left and right<=b for a,b in lines)
                                       for lines in (upper,lower)):
                # Multiple overlapping rectangles offer no unique target.
                frames[key] = None if key in frames else (left,top,right,bottom)
    # A missing internal rule could surround two targets with one box.
    counts = Counter(frames.values())
    return {key:box for key,box in frames.items() if box and counts[box]==1}
