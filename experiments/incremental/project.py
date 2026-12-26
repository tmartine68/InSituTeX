"""Trusted local projects, compiled in a disposable XeLaTeX directory."""
import base64
import gzip
from concurrent.futures import ThreadPoolExecutor
import json
import shutil
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import subprocess
import tempfile
import time
from unicodedata import normalize
from zipfile import ZipFile

import pymupdf

from bibliography import auxiliary, job_name, prepare, tex_pass
from bridge import MAIN, check_page_count
from equations import regions
from checkpoint import Restart, supports
from project_inputs import dependencies
from project_paths import TEXT_SUFFIXES, ensure_render_paths, validate_paths
from prose import compile_tags, map_prose


def unpack(project, source):
    """Validate the entire input tree before creating any paths on disk."""
    if not isinstance(project, dict) or not isinstance(project.get('files'),dict):
        raise ValueError('Expected project files.')
    root, active = project.get('root'), project.get('active')
    if (not isinstance(root,str) or not root.endswith('.tex') or root not in project['files']
            or not isinstance(active,str) or not active.endswith(('.tex','.bib')) or active not in project['files']):
        raise ValueError('Invalid main or active file.')
    ensure_render_paths(project['files'])
    # A tracked PDF may be an input. Never overwrite it with TeX's product,
    # even if the paths differ in case or Unicode normalization on the Mac.
    validate_paths([*project['files'], job_name(root)+'.pdf'])
    files = {}
    for name,value in project['files'].items():
        if not isinstance(value,str):
            raise ValueError(f'Expected encoded data for {name!r}.')
        if name.endswith(TEXT_SUFFIXES):
            text = source if name==active else value
            if not isinstance(text,str) or '\0' in text:
                raise ValueError(f'Expected UTF-8 text for {name!r}.')
            files[name] = text.encode()
        else:
            files[name] = base64.b64decode(value,validate=True)
    return root,files


def archive(files):
    validate_paths(files)
    out = BytesIO()
    with ZipFile(out,'w') as z:
        for name,data in files.items():
            z.writestr(name,data)
    return out.getvalue()


def sync_boxes(path, names, frames):
    # XeLaTeX writes uncompressed coordinates in scaled points. Ignore
    # packages, auxiliary inputs and any file outside the temporary project.
    tags = {}
    page = None
    base = path.parent.resolve()
    paths = {normalize('NFC',name):name for name in names}
    opener = gzip.open if path.suffix=='.gz' else open
    with opener(path, 'rt', errors='replace') as stream:
        for line in stream:
            if line.startswith('Input:'):
                _,tag,filename = line.rstrip().split(':',2)
                # Accept ./chapters/a.tex and absolute names in the staging
                # directory. A matching basename anywhere else is insufficient.
                file = Path(filename)
                if file.is_absolute():
                    if not file.is_relative_to(base):
                        continue
                    file = file.relative_to(base)
                name = paths.get(normalize('NFC',file.as_posix()))
                if name is not None:
                    tags[int(tag)] = name
            elif line.startswith('{'):
                page = int(line[1:])-1
            elif line.startswith('}'):
                page = None
            elif page is not None and 0<=page<len(frames):
                boxes = frames[page]['boxes']
                if line.startswith(')'):
                    boxes.append([0])
                elif line.startswith(('(','$')):
                    values = list(map(int,re.findall(r'-?\d+',line)))
                    if line[0]=='(':
                        boxes.append([1]+(values if len(values)==7 else [0]*7))
                    elif len(values)==4:
                        boxes.append([2]+values)
    return tags


def search_line(chars):
    """Read-only printed text and a pair of x edges per Unicode code point."""
    text,edges = [],[]
    top,bottom = float('inf'),float('-inf')
    for c,x0,y0,x1,y1 in chars:
        top,bottom = min(top,y0),max(bottom,y1)
        left,right = round(x0,1),round(x1,1)
        # MuPDF may split a ligature into an ink box followed by zero-width
        # components. A match on any component highlights the whole glyph.
        if left==right and edges and left in edges[-2:]:
            left,right = edges[-2:]
        text.append(c)
        edges.extend([left,right]*len(c))
    if text and top<bottom:
        return [''.join(text),round(top,1),round(bottom,1),edges]


def page_text(page,search):
    """Share the clean PDF extraction with equation geometry, never with editing."""
    geometry = []
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    for block in page.get_text('rawdict',flags=flags)['blocks']:
        for line in block.get('lines',[]):
            chars = []
            for span in line['spans']:
                for char in span['chars']:
                    x0,y0,x1,y1 = char['bbox']
                    geometry.append((*char['origin'],y0,y1,x1))
                    if span.get('alpha',255):
                        chars.append((char['c'],x0,y0,x1,y1))
            if line['dir']==(1,0):
                row = search_line(chars)
                if row:
                    search.append(row)
    return geometry


def collect(folder,diagnostic,root,files,previous,records,sync):
    output = folder/(job_name(root)+'.pdf')
    targets = ('hits','equations','citations','captions','cells','figures','comments','search')
    pages,frames = [],[]
    with pymupdf.open(output) as document:
        check_page_count(len(document))
        for page in document:
            if max(page.rect.width,page.rect.height)>1500:
                raise ValueError('Page too large for project mode.')
            pix = page.get_pixmap(matrix=pymupdf.Matrix(1.6,1.6))
            item = dict(width=page.rect.width,height=page.rect.height)
            item.update({key:[] for key in targets})
            old = previous[page.number] if page.number<len(previous) else None
            # Compare actual RGB samples, including embedded figures and
            # fonts. Reused images never imply reused source mappings.
            item['pixels'] = sha256(pix.samples_mv).hexdigest()
            if not isinstance(old,dict) or old.get('pixels')!=item['pixels']:
                item['image'] = 'data:image/png;base64,'+base64.b64encode(pix.tobytes('png')).decode()
            pages.append(item)
            frames.append(dict(boxes=[],geometry=page_text(page,item['search'])))
    tags = sync_boxes(sync, files, frames)
    for name,raw in files.items():
        if not name.endswith('.tex') or name not in tags.values():
            continue
        origins = {tag:MAIN for tag,file in tags.items() if file==name}
        for page,boxes in zip(pages,regions(frames,origins,raw.decode())):
            # Repeated running heads/feet can inherit a display's closing
            # line in SyncTeX. Do not offer jumps in the page margins.
            page['equations'].extend([*box,name] for box in boxes
                if box[2]>page['height']*.08 and box[4]<page['height']*.92)
    try:
        map_prose(records,output,diagnostic/output.name,pages)
    except (subprocess.TimeoutExpired, OSError, ValueError, RuntimeError):
        # A failed diagnostic pass must never replace the clean pages.
        for page in pages:
            page['hits'].clear()
            page['citations'].clear()
            page['captions'].clear()
            page['cells'].clear()
            page['figures'].clear()
            page['comments'].clear()
    for i,item in enumerate(pages):
        geometry = [item[k] for k in ('width','height',*targets)]
        item['mapping'] = sha256(json.dumps(geometry,separators=(',',':')).encode()).hexdigest()
        old = previous[i] if i<len(previous) else None
        if isinstance(old,dict) and old.get('mapping')==item['mapping']:
            for key in targets:
                del item[key]
    return pages


RECOVERABLE = (Restart, OSError, subprocess.SubprocessError, ValueError, RuntimeError)


def stock(root,files,previous,pdf,session=None):
    prime = None
    with (tempfile.TemporaryDirectory(prefix='pagetex-project-') as tmp,
          ThreadPoolExecutor(max_workers=2) as worker):
        folder = Path(tmp)/'clean'
        diagnostic = Path(tmp)/'tagged'
        folder.mkdir()
        for name,data in files.items():
            (folder/name).parent.mkdir(parents=True,exist_ok=True)
            (folder/name).write_bytes(data)
        warnings = prepare(folder,root,files)
        if not pdf:
            seed = auxiliary(folder)
            shutil.copytree(folder,diagnostic,ignore=shutil.ignore_patterns('*.xdv','*.log','*.synctex.gz'))
            # Only TeX runs concurrently. MuPDF stays on the caller thread.
            tags_job = worker.submit(compile_tags,diagnostic,root,files)
            if not warnings and session and seed and supports(root,files):
                try:
                    session.begin(root,seed)
                    prime = worker.submit(session.compile,files)
                except RECOVERABLE:
                    session.close()
        log = tex_pass(folder,root,pdf=True)
        output = folder/(job_name(root)+'.pdf')
        if pdf:
            return output.read_bytes()
        try:
            records = tags_job.result()
        except (subprocess.TimeoutExpired, OSError, ValueError, RuntimeError):
            records = None
        sync = folder/(job_name(root)+'.synctex.gz')
        pages = collect(folder,diagnostic,root,files,previous,records,sync)
        # Admit checkpoints only after comparing every pixel, prose hit
        # and equation region against stock XeLaTeX on the same inputs.
        if prime:
            try:
                compiled = prime.result()
                if not records or auxiliary(folder)!=seed:
                    raise Restart('unstable first pass')
                keys = [dict(pixels=p['pixels'],mapping=p['mapping']) for p in pages]
                check,_ = resumed(compiled,root,files,keys)
                if len(check)!=len(keys) or any('image' in p or 'hits' in p for p in check):
                    session.close()
            except RECOVERABLE:
                session.close()
        if re.search(rb"Warning: Citation .* undefined",log) and not warnings:
            warnings.append('Unresolved citation. Check the keys in your bibliography.')
        # A too-tall float can still produce a PDF, extending into the
        # footer even if all its cells are inside the physical page.
        return pages,warnings,log.count(b'LaTeX Warning: Float too large for page')


def resumed(compiled,root,files,previous):
    folder,diagnostic,records,stats = compiled
    sync = folder/(job_name(root)+'.synctex')
    return collect(folder,diagnostic,root,files,previous,records,sync),stats


def render_project(project, source, pdf=False, session=None):
    start = time.monotonic()
    root,files = unpack(project,source)
    # Manual edits may introduce references which were never seen at import.
    # Check literal paths before any stock or checkpoint I/O. This is separate
    # from archive() so that a broken source can still be saved for recovery.
    names = set(files)
    graphics = set()
    dependencies(files[root].decode(),names,graphics)
    for name,raw in files.items():
        if name!=root and name.endswith(('.tex','.sty','.cls')):
            dependencies(raw.decode(),names,graphics.copy())
    previous = project.get('previous',[])
    if not isinstance(previous,list):
        previous = []
    if pdf:
        return stock(root,files,[],True)
    pages = None
    warnings = []
    stats = None
    oversized = 0
    kind = session.edit_kind(root,files) if session else None
    if kind:
        try:
            pages,stats = resumed(session.compile(files,kind),root,files,previous)
        except RECOVERABLE:
            session.close()
    if pages is None:
        if session:
            session.close()
        try:
            pages,warnings,oversized = stock(root,files,previous,False,session)
        except Exception:
            if session:
                session.close()
            raise
    return dict(pages=pages,hash=sha256(source.encode()).hexdigest(),checkpoint=stats,warnings=warnings,
                oversizedFloats=oversized,
                ms=round((time.monotonic()-start)*1000),sequence=0)
