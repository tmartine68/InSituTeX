"""Read-only bibliography previews from the same TeX run as the document."""
from bisect import bisect_left
from collections import defaultdict
import re

# Install only in the diagnostic root. This sees the actual \bibitem commands
# read by TeX on each run, including updated .bbl files and manual entries.
# Encode keys as data, never as PDF syntax. DP is a PDF marked-content point.
# Mark the main column before LaTeX combines it with floats, footnotes,
# page headers and footers. Only install this once the bibliography begins.
_HOOK = ''.join(line.strip() for line in r"""
\makeatletter
\ExplSyntaxOn
\str_new:N \l_insitu_bib_str
\cs_new_protected:Npn \ISXBibKey #1 {
    \str_set_convert:Nnnn \l_insitu_bib_str {#1} {} {utf8/hex}
    \edef\ISXBibHex{\l_insitu_bib_str}
}
\ExplSyntaxOff
\def\ISXBibStart#1{
    \ISXBibKey{#1}
    \leavevmode
    \special{pdf:code q 1 g 0 0 .191 .367 re f Q /InSituTeXBib << /Key <\ISXBibHex> >> DP}
    \ignorespaces
}
\def\ISXBibOpt[#1]#2{\ISXBibOriginal[#1]{#2}\ISXBibStart{#2}}
\def\ISXBibPlain#1{\ISXBibOriginal{#1}\ISXBibStart{#1}}
\def\ISXBibItem{\@ifnextchar[\ISXBibOpt\ISXBibPlain}
\def\ISXBibEnd{
    \ifdefined\ISXBibHex
        \unskip
        \special{pdf:code q 1 g 0 0 .191 .369 re f Q /InSituTeXBib << /Key <\ISXBibHex> >> DP}
        \let\ISXBibHex\@undefined
    \fi
}
\def\ISXColumn{
    \ifvoid\@cclv\else
        \setbox\@cclv=\vbox to\ht\@cclv{
            \special{pdf:code q 1 g 0 0 .191 .371 re f Q /InSituTeXBib << /Key <> >> DP}
            \unvbox\@cclv
            \special{pdf:code q 1 g 0 0 .191 .373 re f Q /InSituTeXBib << /Key <> >> DP}
        }
    \fi
}
\def\ISXBibInstall{
    \ifdefined\ISXStarted\else
        \global\let\ISXStarted\relax
        \AddToHook{cmd/@makecol/before}[insitutexbib]{\ISXColumn}
    \fi
    \let\ISXBibOriginal\bibitem
    \let\bibitem\ISXBibItem
    \AddToHook{para/end}[insitutexbib]{\ISXBibEnd}
}
\def\ISXBibRemove{\RemoveFromHook{para/end}[insitutexbib]}
\AddToHook{env/thebibliography/begin}{\ISXBibInstall}
\AddToHook{env/thebibliography/after}{\ISXBibRemove}
\AddToHook{env/mcitethebibliography/begin}{\ISXBibInstall}
\AddToHook{env/mcitethebibliography/after}{\ISXBibRemove}
\makeatother
""".splitlines()).encode()


def tag_bibliography(raw):
    begin = re.search(rb'(?m)^[^%\r\n]*?\\begin\{document\}', raw)
    if not begin:
        return raw
    return raw[:begin.end()] + _HOOK + raw[begin.end():]


_START, _END, _TOP, _BOTTOM = 367, 369, 371, 373
_KEY = re.compile(rb'\.191 \.(367|369|371|373) re f Q /InSituTeXBib << /Key <([0-9a-fA-F]*)> >> DP')


def _bounds(actual, matched, first, stop, label):
    from prose import same_glyph, same_ligature_tail
    if first >= stop:
        return None
    # TeX emits the list label just before the entry begins. Include only
    # the contiguous prefix on that baseline (there is none for author-year).
    x,y = actual[first][3:5]
    while label and first:
        prev = actual[first-1]
        if abs(prev[4]-y) > .2 or prev[3] > x or x-prev[5][2] > 20:
            break
        x = prev[3]
        first -= 1
    boxes = []
    for i in range(first,stop):
        g,h = actual[i],matched[i]
        if h is None or not (same_glyph(g,h) or same_ligature_tail(actual,matched,i)):
            return None
        boxes.append(h[5])
    left,top,right,bottom = zip(*boxes)
    # A single rectangular crop spanning two columns would include the
    # neighboring column's other references.
    if any(t < top[0]-10 for t in top):
        return None
    return min(left),min(top),max(right),max(bottom)


def bibliography_page(page, actual, matched, tag_log):
    """Extract endpoints once, alongside the already-aligned per-page trace."""
    markers = []
    for seq,(kind,(x,y,right,bottom)) in enumerate(tag_log):
        if kind=='fill-path' and abs(right-x-.191)<.0002:
            height = round((bottom-y)*1000)
            if height in (_START,_END,_TOP,_BOTTOM):
                markers.append((seq,height))
    if not any(h in (_START,_END) for _,h in markers):
        return []
    # The keys live in the diagnostic content stream, so editing just a
    # key changes the page cache fingerprint even if all glyphs are identical.
    keys = _KEY.findall(page.read_contents())
    if [int(h) for h,_ in keys] != [height for _,height in markers]:
        return []
    try:
        keys = [bytes.fromhex(k.decode('ascii')).decode() for _,k in keys]
    except ValueError:
        return []
    sequences = [g[-1] for g in actual]
    entries = []
    # An empty key is a column boundary. A complete item has two
    # identical keys, a fragment starts or ends at a column boundary.
    if any(bool(key)!=(h in (_START,_END)) for key,(_,h) in zip(keys,markers)):
        return []
    for i,(start,height) in enumerate(markers[:-1]):
        stop,end = markers[i+1]
        if height not in (_START,_TOP) or end not in (_END,_BOTTOM):
            continue
        box = None
        if keys[i] or keys[i+1]:
            first = bisect_left(sequences,start)
            last = bisect_left(sequences,stop)
            box = _bounds(actual,matched,first,last,height==_START)
        entries.append((keys[i],keys[i+1],box))
    return entries


def bibliography_regions(clean, tagged, bib_pages=None):
    """Map unique rendered keys to clean PDF crops. Never infer from the text."""
    if len(clean)!=len(tagged):
        return {}
    if bib_pages is None:
        from prose import align_page, trace
        bib_pages = []
        for source,page in zip(clean,tagged):
            actual = list(trace(page))
            matched = align_page(actual,list(trace(source)))
            bib_pages.append(bibliography_page(page,actual,matched,page.get_bboxlog()))
    by_key = defaultdict(list)
    # Only join adjacent, verified fragments with matching item keys.
    # Unmatched or duplicate starts invalidate that key throughout the PDF.
    pending = None
    for i,entries in enumerate(bib_pages):
        if not entries:
            pending = None
        for start,end,box in entries:
            crop = [i,*box] if box else None
            if start:
                by_key[start].append([crop] if start==end and crop else None)
            elif pending and pending[0]==end and crop:
                by_key[end][-1] = [pending[1],crop]
            pending = (start,crop) if start and not end and crop else None
    return {key:items[0] for key,items in by_key.items() if len(items)==1 and items[0]}
