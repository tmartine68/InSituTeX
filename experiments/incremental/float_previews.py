"""Measure a labeled figure or table in the diagnostic PDF, after placement."""
import re

import pymupdf

from captions import GAP, TOKEN


# Wrap the finished TeX box without unpacking or reflowing its contents.
# The normal hook runs after float.sty has assembled a restyled float (ACS
# tables in particular). Its [H] path instead ships the box immediately.
# These specials are paint-order delimiters, never part of the saved PDF.
_HOOK = ''.join(line.strip() for line in r"""
\makeatletter
\def\ISXPreviewBegin{\special{pdf:code q 1 g 0 0 .193 .381 re f Q}}
\def\ISXPreviewEnd{\special{pdf:code q 1 g 0 0 .193 .383 re f Q}}
\def\ISXPreviewBox{\setbox\@currbox\vbox{\ISXPreviewBegin\box\@currbox\ISXPreviewEnd}}
\AddToHook{cmd/@largefloatcheck/before}{
    \ifvbox\@currbox
        \begingroup\boxmaxdepth\maxdimen\global\ISXPreviewBox\endgroup
    \fi
}
\@ifpackageloaded{float}{
    \AddToHook{cmd/@endfloatbox/after}{
        \ifx\@currbox\float@box
            \if@flstyle
                \let\ISXOldFloatPre\@fs@pre
                \let\ISXOldFloatPost\@fs@post
                \def\@fs@pre{\ISXPreviewBegin\ISXOldFloatPre}
                \def\@fs@post{\ISXOldFloatPost\ISXPreviewEnd}
            \else
                \ISXPreviewBox
            \fi
        \fi
    }
}{}
\makeatother
""".splitlines()).encode()


def tag_floats(raw):
    begin = re.search(rb'(?m)^[^%\r\n]*?\\begin\{document\}',raw)
    return raw[:begin.end()]+_HOOK+raw[begin.end():] if begin else raw


_LABEL = re.compile(r'\\label\s*\{([A-Za-z0-9_:.+/-]+)\}')


def caption_label(source, caption):
    """Accept a literal label directly inside or immediately after a caption."""
    if source.startswith(r'\caption*',caption.command):
        return
    outside = _LABEL.match(source,GAP.match(source,caption.end+1).end())
    if outside and _LABEL.match(source,GAP.match(source,outside.end()).end()):
        return
    labels = [outside[1]] if outside else []
    depth = 0
    for token in TOKEN.finditer(source,caption.start,caption.end):
        if token[0]=='{':
            depth += 1
        elif token[0]=='}':
            depth -= 1
        elif token[0]==r'\label':
            label = _LABEL.match(source,token.start(),caption.end)
            if depth or not label:
                return
            labels.append(label[1])
    if len(labels)==1:
        return labels[0]


def _boundaries(log):
    for seq,(kind,(x,y,right,bottom)) in enumerate(log):
        if kind=='fill-path' and abs(right-x-.193)<.0002:
            height = round((bottom-y)*1000)
            if height in (381,383):
                yield seq,height


def float_frames(captions, clean, tagged, rect, markers, panels):
    """Associate one verified caption marker pair with one complete float.

    Use the actual paint extent, including rules, notes and multiple panels.
    Never pair objects by proximity to a label, caption text or printed number.
    """
    if not captions:
        return
    edges = list(_boundaries(tagged))
    if not edges or next(_boundaries(clean),None) or [h for _,h in edges]!=[381,383]*(len(edges)//2):
        return
    # Text is verified against the clean glyphs in the caller. Other
    # paint must also be present on the clean page at the same position.
    def graphic(kind,box):
        return kind,tuple(round(v,2) for v in box)
    original = {graphic(k,b) for k,b in clean if not k.endswith('text')}
    for (start,_),(stop,_) in zip(edges[::2],edges[1::2]):
        found = [(key,a,b) for key,a,b,_,_ in captions if start<a<b<stop]
        if len(found)!=1:
            continue
        key,a,b = found[0]
        bounds = pymupdf.Rect()
        text = set()
        body = False
        panel_end = start
        for n in range(start+1,stop):
            # An imported PDF can paint well outside its clipping path.
            # Use the verified TeX image box instead of those raw paths.
            if n<=panel_end:
                continue
            if n in panels:
                panel_end,box = panels[n]
                if box is None or panel_end>=stop:
                    break
                bounds |= pymupdf.Rect(box)
                body = True
                continue
            kind,box = tagged[n]
            if n in markers or not kind.startswith(('fill-','stroke-')):
                continue
            if kind.endswith('text'):
                text.add(n)
            elif graphic(kind,box) not in original:
                break
            ink = pymupdf.Rect(box) & rect
            if not ink.is_empty:
                bounds |= ink
                body |= n<a or n>b
        else:
            if body and not bounds.is_empty:
                yield key,tuple(round(x,2) for x in bounds),text
