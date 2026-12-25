"""A conservative proof of concept: native TeX is the only document state."""
from pathlib import Path
import base64, re, subprocess, tempfile, time, unicodedata
import fitz

PLAIN = re.compile(r"[A-Za-z0-9 .,;:!?()'\-]+")

def regions(source):
    # This is intentionally a narrow grammar, not a general TeX parser.
    begin = source.find(r'\begin{document}')
    end = source.rfind(r'\end{document}')
    if begin < 0 or end < begin: return []
    start = begin + len(r'\begin{document}')
    out=[]
    for m in re.finditer(r'(?m)^[A-Za-z][^\n]*$', source[start:end]):
        s=m.group(); a=start+m.start()
        if PLAIN.fullmatch(s) and len(s.strip()) >= 5:
            out.append((a,a+len(s),s))
    return out

def map_glyphs(source, pages):
    # Exact, unique full-line-source text match over all extracted nonspace glyphs.
    # Whitespace is ignored for line wrapping; ambiguity, hyphenation, altered glyphs
    # or repeated segments disable editing rather than guessing.
    chars=[]
    for page_num,page in enumerate(pages):
        for block in page.get_text('rawdict',flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_LIGATURES)['blocks']:
            for line in block.get('lines',[]):
                for span in line['spans']:
                    for ch in span['chars']:
                        c=unicodedata.normalize('NFKC',ch['c'])
                        if c.isspace(): continue
                        for k in c: chars.append((k,page_num,ch['bbox']))
    flat=''.join(c[0] for c in chars)
    mapped=[[] for _ in pages]
    for a,b,s in regions(source):
        idx=[a+i for i,c in enumerate(s) if not c.isspace()]
        needle=''.join(source[i] for i in idx)
        if not needle: continue
        k=flat.find(needle)
        if k<0 or flat.find(needle,k+1)>=0: continue
        # Duplicate text in source means we cannot establish provenance by matching.
        if sum(1 for _,_,t in regions(source) if ''.join(t.split())==needle)!=1: continue
        for j,offset in enumerate(idx):
            _,pg,box=chars[k+j]
            mapped[pg].append({'offset':offset,'box':list(box),'start':a,'end':b})
    return mapped

def render(source, *, scale=1.6, images=True):
    start=time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='latexword-') as d:
        p=Path(d); (p/'main.tex').write_text(source,encoding='utf-8')
        result=subprocess.run(['pdflatex','-no-shell-escape','-interaction=nonstopmode','-halt-on-error','-synctex=1','main.tex'],cwd=p,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=25)
        compile_ms=round((time.perf_counter()-start)*1000,1)
        if result.returncode: return {'error':result.stdout.decode(errors='replace')[-6000:],'compile_ms':compile_ms}
        pdf=(p/'main.pdf').read_bytes()
        with fitz.open(stream=pdf,filetype='pdf') as doc:
            pages=list(doc); mapped=map_glyphs(source,pages)
            out=[]
            for i,page in enumerate(pages):
                obj={'width':page.rect.width,'height':page.rect.height,'glyphs':mapped[i]}
                if images: obj['image']='data:image/png;base64,'+base64.b64encode(page.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False).tobytes('png')).decode()
                out.append(obj)
        return {'pages':out,'pdf':base64.b64encode(pdf).decode(),'compile_ms':compile_ms,'total_ms':round((time.perf_counter()-start)*1000,1),'mapped':sum(map(len,mapped))}
