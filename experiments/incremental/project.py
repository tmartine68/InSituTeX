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
import struct
import subprocess
import tempfile
import time
from unicodedata import normalize
from zipfile import ZipFile
import zlib

import pymupdf

from bibliography import auxiliary, job_name, prepare, tex_pass
from bridge import MAIN, check_page_count
from equation_previews import resolve_references
from equations import regions
from checkpoint import Restart, supports
from page_cache import PageKeys, Revision
from project_inputs import dependencies
from project_paths import TEXT_SUFFIXES, ensure_render_paths, validate_paths
from prose import PreviewProbeError, compile_tags, map_prose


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


TARGETS = ('hits','equations','references','citations','bibliography',
           'captions','cells','figures','comments','search')


def page_png(pix):
    """Lossless RGB scanlines. Favor fast compression for interactive pages."""
    if pix.n!=3 or pix.alpha or pix.stride!=3*pix.width:
        return pix.tobytes('png')

    def chunk(kind,data):
        return (struct.pack('>I',len(data))+kind+data+
                struct.pack('>I',zlib.crc32(data,zlib.crc32(kind))))

    # Filter 0 keeps the original RGB bytes. Blank areas and repeated
    # glyphs compress well even at zlib's fastest level.
    pixels,stride = pix.samples_mv,pix.stride
    rows = b'\0'+b'\0'.join(pixels[i:i+stride] for i in range(0,len(pixels),stride))
    header = struct.pack('>IIBBBBB',pix.width,pix.height,8,2,0,0,0)
    dpi = struct.pack('>IIB',round(pix.xres/.0254),round(pix.yres/.0254),1)
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',header)+chunk(b'pHYs',dpi)+
            chunk(b'IDAT',zlib.compress(rows,1))+chunk(b'IEND',b''))


def mapping_digest(item,i,cache,prior):
    # Cached extraction and verified hit rows are read-only. Require the
    # very same rows, in order, including the source fields. Even one
    # rebased offset creates a new row. Compare smaller object and equation
    # lists as serialized JSON to preserve numeric representation exactly.
    if cache:
        hits = item['hits']
        rest = json.dumps([item[k] for k in ('width','height',*TARGETS)
                           if k not in ('hits','search')],separators=(',',':'))
        for old in prior:
            if i>=len(old.digests):
                continue
            entry = old.digests[i]
            search,rows,metadata,digest = entry
            if (search is item['search'] and metadata==rest and len(hits)==len(rows)
                    and all(a is b for a,b in zip(hits,rows))):
                cache.digests.append(entry)
                return digest
    geometry = [item[k] for k in ('width','height',*TARGETS)]
    digest = sha256(json.dumps(geometry,separators=(',',':')).encode()).hexdigest()
    if cache:
        cache.digests.append((item['search'],tuple(hits),rest,digest))
    return digest


def collect(folder,diagnostic,root,files,previous,records,sync,session=None,stats=None):
    output = folder/(job_name(root)+'.pdf')
    pages,frames = [],[]
    cache = prior = None
    if session:
        cache,prior = Revision(),session.page_cache
        stats.update(reusedPages=0,reusedTraces=0)
    started = time.monotonic()
    with pymupdf.open(output) as document:
        check_page_count(len(document))
        keys = PageKeys(document) if cache else None
        for page in document:
            if max(page.rect.width,page.rect.height)>1500:
                raise ValueError('Page too large for project mode.')
            item = dict(width=page.rect.width,height=page.rect.height)
            item.update({key:[] for key in TARGETS})
            old = previous[page.number] if page.number<len(previous) else None
            have = old.get('pixels') if isinstance(old,dict) else None
            key = keys.key(page) if keys else None
            if cache:
                cache.keys.append(key)
            saved = next((r.pages[page.number,key] for r in prior
                          if (page.number,key) in r.pages),None) if key else None
            if saved and saved[0]==have:
                item['pixels'],item['search'],geometry = saved
                stats['reusedPages'] += 1
            else:
                # The browser may be several revisions behind. Rasterize
                # when it needs the image, even on a server-side cache hit.
                pix = page.get_pixmap(matrix=pymupdf.Matrix(1.6,1.6))
                item['pixels'] = sha256(pix.samples_mv).hexdigest()
                if have!=item['pixels']:
                    item['image'] = 'data:image/png;base64,'+base64.b64encode(page_png(pix)).decode()
                geometry = page_text(page,item['search'])
            if cache:
                cache.characters += len(geometry)
                if key:
                    cache.pages[page.number,key] = item['pixels'],item['search'],geometry
            pages.append(item)
            frames.append(dict(boxes=[],geometry=geometry))
    if cache:
        stats['pageMs'] = round((time.monotonic()-started)*1000)
        started = time.monotonic()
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
        floats = map_prose(records,output,diagnostic/output.name,pages,cache,prior,stats)
        resolve_references(pages,files,floats)
    except (subprocess.TimeoutExpired, OSError, ValueError, RuntimeError):
        # A failed diagnostic pass must never replace the clean pages.
        for page in pages:
            page['hits'].clear()
            page['references'].clear()
            page['citations'].clear()
            page['bibliography'].clear()
            page['captions'].clear()
            page['cells'].clear()
            page['figures'].clear()
            page['comments'].clear()
        if cache:
            cache.traces.clear()
            cache.verified.clear()
    for i,item in enumerate(pages):
        item['mapping'] = mapping_digest(item,i,cache,prior)
    if cache:
        stats['mapMs'] = round((time.monotonic()-started)*1000)
        cache.retain(session.page_cache)
    return pages


def shifted_hits(before, after):
    """Prove an entire hit array is one UTF-16 translation in one file."""
    if len(before)!=len(after) or not before:
        return None
    file = before[0][5]
    delta = after[0][0]-before[0][0]
    if not delta:
        return None
    for a,b in zip(before,after):
        if (a[5]!=file or len(a)!=len(b) or len(a) not in (7,8) or
                a[0]+delta!=b[0] or a[1:7]!=b[1:7] or
                (len(a)==8 and a[7]+delta!=b[7])):
            return None
    return dict(file=file,delta=delta)


def pack_shifts(pages,previous,base,cache):
    """Keep only the map fields required for a future exact comparison."""
    cache.shift_base = [(p['mapping'],p['pixels'],p['search'],p['hits']) for p in pages]
    count = 0
    for item,old,(mapping,pixels,search,hits) in zip(pages,previous,base):
        if (not isinstance(old,dict) or old.get('mapping')!=mapping or
                old.get('pixels')!=pixels or item['pixels']!=pixels or
                item['mapping']==mapping or item['search']!=search):
            continue
        shift = shifted_hits(hits,item['hits'])
        if shift:
            item['shift'] = dict(shift,base=mapping)
            # Object targets may have independent offsets. Always send
            # the freshly verified arrays for these, even if now empty.
            del item['hits'],item['search']
            count += 1
    return count


def omit_unchanged_maps(pages,previous):
    # Transmission and client-side reuse always require exact mapping hashes.
    for i,item in enumerate(pages):
        old = previous[i] if i<len(previous) else None
        if isinstance(old,dict) and old.get('mapping')==item['mapping']:
            for key in TARGETS:
                del item[key]


def same_layout(stock, candidate):
    """Calibrate the checkpoint engine against the independent stock page.

    XeTeX builds can differ by a fraction of a point horizontally even
    with identical RGB samples. Compare only X coordinates numerically.
    Source identities, runs, offsets, object metadata and rows remain exact.
    Never use this comparison to infer the provenance of a later edit.
    """
    if stock['pixels'] != candidate['pixels']:
        return False
    if stock['mapping'] == candidate['mapping']:
        return True
    if any(stock[k]!=candidate[k] for k in ('width','height',*TARGETS)
           if k not in ('hits','equations','search')):
        return False
    for key, tolerance in (('hits',0.020001), ('equations',1/65536)):
        if len(stock[key])!=len(candidate[key]):
            return False
        for a,b in zip(stock[key],candidate[key]):
            if (a[0]!=b[0] or a[2]!=b[2] or a[4:]!=b[4:] or
                    not (abs(a[1]-b[1])<=tolerance and abs(a[3]-b[3])<=tolerance)):
                return False
    # The printed search index quantizes X edges to tenths of a point.
    if len(stock['search'])!=len(candidate['search']):
        return False
    for a,b in zip(stock['search'],candidate['search']):
        if (a[:3]!=b[:3] or len(a[3])!=len(b[3]) or
                not all(abs(x-y)<=0.100001 for x,y in zip(a[3],b[3]))):
            return False
    return True


def calibrate(stock,check,session):
    if len(check)!=len(stock) or not all(map(same_layout,stock,check)):
        session.close()
        return
    # Preserve the independent map on the few pages with rounding noise.
    # Require both original candidate digests at the same physical page
    # before reusing it. Never infer a shifted source offset from pixels.
    for i,(p,q) in enumerate(zip(stock,check)):
        if p['mapping']!=q['mapping'] and len(session.calibration)<8:
            session.calibration[i,q['pixels'],q['mapping']] = {
                k:p[k] for k in ('width','height',*TARGETS,'mapping')}


def restore_calibration(pages,session):
    for i,p in enumerate(pages):
        original = session.calibration.get((i,p['pixels'],p['mapping']))
        if original:
            p.update(original)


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
            try:
                records = tags_job.result()
            except PreviewProbeError:
                # A class may redefine the bibliography or output routine.
                # Keep ordinary editing and the citation picker available.
                # Never read the failed diagnostic's incomplete auxiliary files.
                diagnostic = Path(tmp)/'without-previews'
                shutil.copytree(folder,diagnostic,ignore=shutil.ignore_patterns('*.xdv','*.log','*.synctex.gz'))
                records = compile_tags(diagnostic,root,files,previews=False)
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
                check,_ = resumed(compiled,root,files,pages,session)
                calibrate(pages,check,session)
            except RECOVERABLE:
                session.close()
        if re.search(rb"Warning: Citation .* undefined",log) and not warnings:
            warnings.append('Unresolved citation. Check the keys in your bibliography.')
        # A too-tall float can still produce a PDF, extending into the
        # footer even if all its cells are inside the physical page.
        return pages,warnings,log.count(b'LaTeX Warning: Float too large for page')


def resumed(compiled,root,files,previous,session=None):
    folder,diagnostic,records,stats = compiled
    sync = folder/(job_name(root)+'.synctex')
    return collect(folder,diagnostic,root,files,previous,records,sync,session,stats),stats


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
    compact = project.get('shiftMaps') is True and session is not None
    base = session.page_cache[0].shift_base if compact and session.page_cache else []
    kind = session.edit_kind(root,files) if session else None
    if kind:
        try:
            pages,stats = resumed(session.compile(files,kind),root,files,previous,session)
            restore_calibration(pages,session)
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
    if compact and session.page_cache:
        shifted = pack_shifts(pages,previous,base,session.page_cache[0])
        if stats is not None:
            stats['shiftedPages'] = shifted
    omit_unchanged_maps(pages,previous)
    return dict(pages=pages,hash=sha256(source.encode()).hexdigest(),checkpoint=stats,warnings=warnings,
                oversizedFloats=oversized,
                ms=round((time.monotonic()-start)*1000),sequence=0)
