"""Formula source ranges from verified page revisions and SyncTeX boxes."""
from collections import defaultdict
import re

from bridge import MAIN, SCALE

ENV = r'(?:equation|align|alignat|gather|multline|flalign|displaymath)\*?'
OPEN = re.compile(r'^[ \t]*(?:\\begin\{('+ENV+r')\}|\\\[|\$\$)')
INLINE = re.compile(r'(?<!\\)(?:\$(?!\$)([^$\n]+?)\$|\\\((.+?)\\\))')


def units(text):
    return len(text.encode('utf-16-le'))//2


def targets(source):
    """Index display closing lines and simple inline pairs by source line."""
    # Index the original JS string, including CRLF and surrogate pairs.
    displays, inline = {}, {}
    closing = None
    start = offset = 0
    for row, line in enumerate(source.splitlines(keepends=True), 1):
        code = re.split(r'(?<!\\)%', line, maxsplit=1)[0]
        base = offset
        offset += units(line)
        if closing is None:
            opening = OPEN.match(code)
            if not opening:
                # Literal prices and inline math may share a line. Mask only
                # unambiguous escaped dollars and retain the original indices.
                masked = re.sub(r'(?<!\\)\\\$', 'xx', code)
                if '$$' not in masked and r'\$' not in masked:
                    for match in INLINE.finditer(masked):
                        a,b = match.span(1 if match[1] is not None else 2)
                        if code[a:b].strip():
                            inline.setdefault(row,[]).append(
                                (base+units(code[:a]),base+units(code[:b])))
                continue
            closing = (r'\end{'+opening[1]+'}' if opening[1] else
                       '$$' if opening[0].endswith('$$') else r'\]')
            code = code[opening.end():]
            base += opening.end()
            start = stop = None
        body, end, tail = code.partition(closing)
        if body.strip():
            if start is None:
                start = base + units(body[:len(body)-len(body.lstrip())])
            stop = base + units(body.rstrip())
        if end:
            if start is not None and not tail.strip():
                displays[row] = (start,stop)
            closing = None
    return displays, inline


def regions(frames, files, source):
    displays, inline = targets(source)
    marks = defaultdict(list)
    result = [[] for _ in frames]
    for page, frame in enumerate(frames):
        stack = []
        for kind,*args in frame.get('boxes',[]):
            if kind == 1:
                stack.append([args,False])
            elif kind == 3 and stack:
                stack[-1][1] = True
            elif kind == 2 and stack:
                f,row,x,y = args
                if files.get(f)==MAIN and row in inline:
                    marks[row].append((page,x,y,stack[-1][0]))
            elif kind == 0 and stack:
                (f,row,x,y,w,h,d), prose = stack.pop()
                if (files.get(f)!=MAIN or row not in displays or prose or
                        w<=0 or h<=0 or any(box[0][:2]==[f,row] for box in stack)):
                    continue
                # An equation and its number may share a wide parent. Do not
                # turn the intervening blank margin into a clickable region.
                left,right,top,bottom = [v*SCALE for v in (x,x+w,y-h,y+d)]
                spans = sorted((gx,min(right,gr)) for gx,gy,_,_,gr in frame['geometry']
                               if left-.1<=gx<right and top-.1<=gy<=bottom+.1 and gr>gx)
                groups = []
                for a,b in spans:
                    if groups and a<=groups[-1][1]+18:
                        groups[-1][1] = max(groups[-1][1],b)
                    else:
                        groups.append([a,b])
                for a,b in groups:
                    result[page].append([displays[row][0],a-2,top-2,b+2,bottom+2,displays[row][1]])
    for row, points in marks.items():
        # Reject nested, reordered or unmatched boundaries.
        if len(points)!=len(inline[row])*2:
            continue
        pairs = list(zip(points[::2],points[1::2]))
        if any(p!=q or y!=v or x>=u or box!=other for
               (p,x,y,box),(q,u,v,other) in pairs):
            continue
        for (start,stop), ((page,x,y,box),(_,right,_,_)) in zip(inline[row],pairs):
            h,d = box[-2:]
            result[page].append([start,x*SCALE,(y-h)*SCALE-1,right*SCALE,(y+d)*SCALE+1,stop])
    return result
