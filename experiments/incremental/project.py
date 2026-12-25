"""Trusted local flat projects, compiled in a disposable XeLaTeX directory."""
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
from zipfile import ZipFile

import pymupdf

from bibliography import auxiliary, prepare, tex_pass
from bridge import MAIN
from equations import regions
from checkpoint import Restart, supports
from prose import compile_tags, map_prose


def unpack(project, source):
    """Only accept explicit flat filenames, never paths on the host."""
    if not isinstance(project, dict) or not isinstance(project.get('files'),dict):
        raise ValueError('Expected project files.')
    root, active = project['root'], project['active']
    if (not isinstance(root,str) or not root.endswith('.tex') or root not in project['files']
            or not isinstance(active,str) or not active.endswith(('.tex','.bib')) or active not in project['files']):
        raise ValueError('Invalid main or active file.')
    files = {}
    seen = set()
    for name,value in project['files'].items():
        if (not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_. -]{0,150}\.(?:tex|bib|bst|pdf|png|jpg|jpeg)',name)
                or name.casefold() in seen or not isinstance(value,str)):
            raise ValueError('Use distinct, simple filenames in a single project folder.')
        seen.add(name.casefold())
        if name.endswith(('.tex','.bib','.bst')):
            files[name] = (source if name==active else value).encode()
        else:
            files[name] = base64.b64decode(value,validate=True)
    if root[:-4]+'.pdf' in files:
        raise ValueError('A figure has the same name as the output PDF.')
    return root,files


def archive(files):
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
    opener = gzip.open if path.suffix=='.gz' else open
    with opener(path, 'rt', errors='replace') as stream:
        for line in stream:
            if line.startswith('Input:'):
                _,tag,filename = line.rstrip().split(':',2)
                file = path.parent/filename
                if file.name in names and file.parent.resolve()==path.parent.resolve():
                    tags[int(tag)] = file.name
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


def collect(folder,diagnostic,root,files,previous,records,sync):
    output = folder/(root[:-4]+'.pdf')
    targets = ('hits','equations','citations','captions','cells','figures')
    pages,frames = [],[]
    with pymupdf.open(output) as document:
        if not 1<=len(document)<=60:
            raise ValueError('Project mode supports 1 to 60 pages.')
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
            frames.append(dict(boxes=[],geometry=[(*c['origin'],c['bbox'][1],c['bbox'][3],c['bbox'][2])
                for block in page.get_text('rawdict',flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)['blocks']
                for line in block.get('lines',[]) for span in line['spans'] for c in span['chars']]))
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
        output = folder/(root[:-4]+'.pdf')
        if pdf:
            return output.read_bytes()
        try:
            records = tags_job.result()
        except (subprocess.TimeoutExpired, OSError, ValueError, RuntimeError):
            records = None
        sync = folder/(root[:-4]+'.synctex.gz')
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
    sync = folder/(root[:-4]+'.synctex')
    return collect(folder,diagnostic,root,files,previous,records,sync),stats


def render_project(project, source, pdf=False, session=None):
    start = time.monotonic()
    root,files = unpack(project,source)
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
