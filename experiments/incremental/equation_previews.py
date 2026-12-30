"""Bind verified reference glyphs to the matching rendered display."""
from collections import Counter, defaultdict
import re

from equations import ENV


KEY = r'\{([A-Za-z0-9_:.+/-]+)\}'
REFERENCE = re.compile(r'\\(?:eqref|(?:auto|[cC])?ref\*?)\s*'+KEY)
LABEL = re.compile(r'\\label\s*'+KEY+r'|\\.')
OPEN = re.compile(r'(?:^|(?<=[\r\n]))[ \t]*\\begin\{('+ENV+r')\}\s*')


def masked_source(raw):
    # Keep offsets in the UTF-16 units of the equation map. Consume escaped
    # percent signs and paired backslashes before recognizing TeX comments.
    source = re.sub(r'[\U00010000-\U0010ffff]', 'xx', raw.decode())
    return re.sub(r'\\.|%[^\r\n]*', lambda m: m[0] if m[0][0]=='\\' else ' '*len(m[0]), source)


def crops(boxes):
    # SyncTeX can place the math and its number in separate regions.
    pages = defaultdict(list)
    for page,x,y,right,bottom in boxes:
        pages[page].append((x,y,right,bottom))
    for page,regions in sorted(pages.items()):
        left,top,right,bottom = zip(*regions)
        bounds = min(left),min(top),max(right),max(bottom)
        yield [page,*(round(v,2) for v in bounds)]


def contains_prose(row, pages):
    # When a display starts and ends on the same source line, SyncTeX
    # can also assign the preceding paragraph's lines to it. Their verified
    # glyph centers exclude those lines, even next to a tall fraction.
    for index,x,y,right,bottom in row:
        for kind in ('references','citations','hits'):
            if any(y<(h[2]+h[4])/2<bottom and x<(h[1]+h[3])/2<right
                   for h in pages[index][kind]):
                return True
    return False


def display_labels(env, body, boxes, pages):
    """Keep one display intact, or isolate the referenced row of an AMS group."""
    if env=='displaymath':
        return
    # A row and its equation number share the same SyncTeX parent.
    rows = defaultdict(list)
    for box in boxes:
        rows[box[0],box[2],box[4]].append(box)
    if len(rows)>1:
        rows = {k:r for k,r in rows.items() if not contains_prose(r,pages)}
        boxes = [box for row in rows.values() for box in row]
        if not boxes:
            return
    if env.rstrip('*') in ('align','alignat','flalign','gather'):
        parts = body.split(r'\\')
        if not parts[-1].strip():
            parts.pop()
        if len(parts)!=len(rows):
            # A matrix, split line, or intertext can add extra breaks.
            # Never assign labels to rows based on the printed number.
            return
        groups = zip(parts,(rows[k] for k in sorted(rows)))
    else:
        # Repeated inputs can typeset the same source display twice.
        if env.rstrip('*')=='equation' and len(rows)!=1:
            return
        groups = [(body,boxes)]
    for part,regions in groups:
        if re.search(r'\\(?:notag|nonumber)\b',part):
            continue
        if env.endswith('*') and not re.search(r'\\tag\b',part):
            continue
        labels = [m[1] for m in LABEL.finditer(part) if m[1]]
        if len(labels)==1:
            yield labels[0],list(crops(regions))


def resolve_references(pages, files, floats):
    """Attach page-indexed crops only for unique labels in mapped displays or floats."""
    requested = {row[7] for page in pages for row in page['references']}
    if not requested:
        return
    displays = defaultdict(lambda: defaultdict(list))
    for index,page in enumerate(pages):
        for start,x,y,right,bottom,end,name in page['equations']:
            displays[name][start,end].append((index,x,y,right,bottom))
    counts = Counter()
    destinations = dict(floats or {})
    for name,raw in files.items():
        if not name.endswith('.tex') or rb'\label' not in raw:
            continue
        source = masked_source(raw)
        counts.update(m[1] for m in LABEL.finditer(source) if m[1] in requested)
        if name not in displays:
            continue
        openings = {m.end():m[1] for m in OPEN.finditer(source)}
        for (start,end),boxes in displays[name].items():
            if start in openings and r'\label' in source[start:end]:
                for key,regions in display_labels(openings[start],source[start:end],boxes,pages):
                    destinations[key] = ('equation',regions)
    for page in pages:
        resolved = []
        for row in page['references']:
            key = row[7]
            if counts[key]==1 and key in destinations:
                kind,regions = destinations[key]
                resolved.append([*row,regions,kind])
        page['references'] = resolved
