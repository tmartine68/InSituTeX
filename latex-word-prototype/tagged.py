"""Experimental SwiftLaTeX adapter for trusted, single-file test documents."""
import base64
from collections import Counter
from pathlib import Path
import re
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
PT_TO_BP = 72 / 72.27


def mapped_pages(source, xml, pdf):
    """Require complete literal ASCII words and matching XDV geometry."""
    doc = ET.fromstring(xml)
    result = [[] for _ in pdf]
    files = [(f.get('fid'), f.get('url')) for f in doc.findall('file')]
    pages = doc.findall('page')
    if files != [('0', './main.tex')] or len(pages) != len(pdf):
        return result
    lines = source.splitlines(keepends=True)
    eligible = {}
    offset = 0
    body = False
    for n, raw in enumerate(lines, 1):
        line = raw.rstrip('\r\n')
        if line == r'\begin{document}':
            body = True
        if line == r'\end{document}':
            body = False
        if body and re.fullmatch(r'[A-Za-z][a-zA-Z0-9 .,!?]{4,}', line):
            eligible[n] = (offset, line)
        offset += len(raw)

    hits = {}
    counts = Counter()
    for index, (page, block) in enumerate(zip(pdf, pages)):
        chars = [c for b in page.get_text('rawdict')['blocks']
                 for row in b.get('lines', []) for span in row['spans']
                 for c in span['chars'] if not c['c'].isspace()]
        svg = ET.fromstring(block.text)
        for word in svg.iter('text'):
            tags = word.findall('tspan')
            keys = [(int(t.get('l', 0)), int(t.get('c', 0))) for t in tags]
            counts.update(keys)
            if not tags or keys[0][0] not in eligible:
                continue
            if not word.get('class', '').startswith('native '):
                continue
            x, y = [float(word.get(k))*PT_TO_BP for k in ('x','y')]
            starts = [i for i,c in enumerate(chars)
                      if abs(c['origin'][0]-x)<0.08 and abs(c['origin'][1]-y)<0.08]
            if len(starts) != 1:
                continue
            run = chars[starts[0]:starts[0]+len(tags)]
            n, col = keys[0]
            a, line = eligible[n]
            if len(run) != len(tags) or col < 1 or col-1+len(tags)>len(line):
                continue
            for j,(t,c) in enumerate(zip(tags,run)):
                if (keys[j] != (n,col+j) or t.get('t') != '0' or t.get('f') != '1'
                        or t.text != c['c'] or t.text != line[col-1+j]
                        or abs(c['origin'][1]-y)>0.08):
                    break
            else:
                for key,c in zip(keys,run):
                    hits[key] = (index,c['bbox'])

    for n,(a,line) in eligible.items():
        start = len(source[:a].encode('utf-16-le'))//2
        byte = len(source[:a].encode())
        for word in re.finditer(r'\S+', line):
            keys = [(n,i+1) for i in range(word.start(),word.end())]
            if not all(counts[k] == 1 and k in hits for k in keys):
                continue
            for k in keys:
                page,box = hits[k]
                delta = k[1]-1
                result[page].append(dict(offset=start+delta, start=start+word.start(),
                                         end=start+word.end(), file='main.tex',
                                         byte=byte+delta, box=box))
    return result


def run(args, cwd):
    p = subprocess.run(args, cwd=cwd, capture_output=True, timeout=40)
    if p.returncode:
        raise ValueError((p.stdout+p.stderr).decode(errors='replace')[-1800:])


def render(source):
    start = time.perf_counter()
    with tempfile.TemporaryDirectory() as name:
        work = Path(name)
        (work/'main.tex').write_bytes(source.encode())
        run(['node','experiments/swift.cjs',name], ROOT)
        run(['xdvipdfmx','-q','main.xdv'], work)
        compiled = time.perf_counter()
        pdf = (work/'main.pdf').read_bytes()
        with pymupdf.open(stream=pdf,filetype='pdf') as doc:
            try:
                tagged = mapped_pages(source,(work/'main.html').read_bytes(),doc)
            except ET.ParseError:
                tagged = [[] for _ in doc]
            pages = []
            for page,glyphs in zip(doc,tagged):
                png = page.get_pixmap(matrix=pymupdf.Matrix(1.6,1.6)).tobytes()
                pages.append(dict(width=page.rect.width,height=page.rect.height,glyphs=glyphs,
                                  image='data:image/png;base64,'+base64.b64encode(png).decode()))
        return dict(pages=pages, pdf=base64.b64encode(pdf).decode(),
                    compile_ms=round((compiled-start)*1000), mapped=sum(map(len,tagged)),
                    total_ms=round((time.perf_counter()-start)*1000))
