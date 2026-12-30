"""Local In Situ TeX browser adapter for trusted TeX projects.

The Mac development launcher fingerprints this file to reload the service.
Project hits can span a complete literal escape or ligature. The diagnostic
pass also maps rendered bibliography entries, equations and float references.
"""
import atexit
import base64
from collections import Counter, defaultdict
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from queue import Queue, Empty
import re
import signal
import subprocess
import tempfile
import threading
import time

from checkpoint import Session
from equations import regions
from project import archive, unpack, render_project, search_line
from prose import literal_ranges, prose_environments
from bridge import (BUILD, CACHE, Engine, MAIN, ROOT, RUNTIME, check_page_count,
                    format_cache, resolve_page, source_lookup)

HERE = Path(__file__).resolve().parent
SAMPLE = ROOT / 'latex-word-prototype/sample.tex'


def editor_port():
    port = os.environ.get('INSITUTEX_PORT','8768')
    if not re.fullmatch(r'[1-9][0-9]{0,4}',port) or int(port)>65535:
        raise ValueError('Expected INSITUTEX_PORT between 1 and 65535.')
    return int(port)


def delta(old, new):
    """One splice with UTF-8 byte boundaries, even for adjacent non-BMP characters."""
    start = 0
    limit = min(len(old), len(new))
    while start < limit and old[start] == new[start]:
        start += 1
    tail = 0
    while tail < limit-start and old[-tail-1] == new[-tail-1]:
        tail += 1
    return (len(old[:start].encode()), len(old[start:len(old)-tail].encode()),
            new[start:len(new)-tail])


def printed_lines(frame):
    """Pair read-only TeXpresso text with its same-revision geometry."""
    rows = frame.get('search')
    geometry = frame['geometry']
    if not rows or sum(map(len,rows))!=len(geometry):
        return
    boxes = iter(geometry)
    lines = []
    for codes in rows:
        chars = []
        for code in codes:
            x,_,top,bottom,right = next(boxes)
            # Do not join words across an unknown or unnamed XDV glyph.
            c = chr(code) if 32<=code<=0x10ffff and not 0xd800<=code<=0xdfff else '\ufffd'
            chars.append((c,x,top,right,bottom))
        line = search_line(chars)
        if line and line[0].replace('\ufffd','').strip():
            lines.append(line)
    return lines


def pages_for(raw, frames, files, directory):
    lookup = source_lookup({MAIN: raw})
    candidates = [resolve_page(frame.get('pagetex', []), files, lookup) for frame in frames]
    occurrences = Counter(g.byte for page in candidates for g in page)
    # Intersect the native tags with the same body classification used by
    # projects. Editable title and author glyphs cannot take paragraph breaks.
    source = raw.decode()
    ranges = literal_ranges(source, main=True, include_citations=True,
                            styles=prose_environments(raw), visual=True, author=True)
    spans = ((a,b) for a,b,scope in ranges if scope=='body')
    span = next(spans,None)
    body = bytearray(len(raw))
    # The parser counts Python characters, the engine tags UTF-8 bytes
    # and browser carets use UTF-16. Convert all three in one forward pass.
    units = {}
    pos = offset = 0
    for i,char in enumerate(source):
        if span and i==span[1]:
            span = next(spans,None)
        if span and i>=span[0]:
            body[pos] = 1
        units[pos] = offset
        pos += len(char.encode())
        offset += 1 + (ord(char) > 0xffff)
    formulas = regions(frames, files, source)
    pages = []
    for i, (frame, glyphs) in enumerate(zip(frames, candidates)):
        width, height = frame['size']
        origins = defaultdict(list)
        for x,y,top,bottom,*_ in frame['geometry']:
            origins[round(x),round(y)].append((x,y,top,bottom))
        hits = []
        for g in glyphs:
            if occurrences[g.byte] != 1:
                continue
            matches = [(a,b) for x,y,a,b in origins[round(g.x),round(g.baseline)]
                       if abs(g.x-x)<.015 and abs(g.baseline-y)<.015]
            if len(matches) != 1:
                continue
            top,bottom = matches[0]
            if top >= bottom:
                continue
            hit = [units[g.byte],round(g.x,3),top,round(g.right,3),bottom]
            if body[g.byte]:
                hit.extend((None,1))  # Standalone hits have no project filename.
            hits.append(hit)
        png = (directory/f'page-{i}.png').read_bytes()
        pages.append(dict(width=width/2,height=height/2,hits=hits,equations=formulas[i],
                          image='data:image/png;base64,'+base64.b64encode(png).decode()))
        # Older frontend binaries supply only editable glyphs.
        if lines := printed_lines(frame):
            pages[-1]['search'] = lines
    return pages


def pump(proc, queue):
    try:
        for line in proc.stdout:
            if line.startswith('['):
                queue.put(json.loads(line))
    finally:
        queue.put(None)


class Live(Engine):
    """One serialized engine. Every browser request supplies its complete source."""
    proc = None

    def path(self, file):
        # TeXpresso switches to the directory containing its virtual document.
        # Keep both the initial open and subsequent changes out of the app bundle.
        return str(self.dir/file)

    def start(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='pagetex-')
        self.dir = Path(self.tmp.name).resolve()
        self.files = {}
        self.sequence = 0
        self.queue = Queue()
        env = dict(os.environ, SDL_VIDEODRIVER='dummy', XDG_CACHE_HOME=format_cache(CACHE),
                   PAGETEX_DIR=str(self.dir))
        self.proc = subprocess.Popen([BUILD/'browser','-texlive','-json','-stream',self.path(MAIN)],
            env=env,cwd=self.dir,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,text=True,encoding='utf-8')
        threading.Thread(target=pump,args=(self.proc,self.queue),daemon=True).start()

    def close(self):
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc.stdin.close()
            self.proc.stdout.close()
            self.proc = None
            self.tmp.cleanup()

    def render(self, source):
        started = time.monotonic()
        raw = source.encode()
        digest = sha256(raw).hexdigest()
        if self.proc and self.proc.poll() is not None:
            self.close()
        # Resolve references against TeX's generated auxiliary file before
        # publishing the revision. Skip the extra pass for ordinary prose.
        references = re.search(r'\\(?:(?:eq)?ref|(?:no)?cite[tp]?|citenum)\b',source)
        if not self.proc:
            self.start()
            if references:
                self.send('rerun-once')
            self.send('open', self.path(MAIN), source)
            self.send('resume')
        elif source == self.source:
            return self.result
        else:
            if references:
                self.send('rerun-once')
            self.change(*delta(self.source,source))
        self.sequence += 1
        frames = defaultdict(dict)
        errors = []
        while True:
            try:
                m = self.queue.get(timeout=max(0,12-(time.monotonic()-started)))
            except Empty:
                raise ValueError('Typesetting timed out. Check the source and try again.')
            if m is None:
                raise ValueError('TeXpresso stopped. Check the source and try again.')
            kind = m[0]
            if kind == 'input-file':
                self.files[m[1]] = m[2]
            elif m[:2] == ['append','out'] and re.search(r'(?m)^! ',m[-1]):
                errors.append(m[-1])
            elif kind in ('size','geometry','pagetex','raster','boxes','search'):
                frames[m[1]][kind] = m[2:] if kind=='size' else m[2]
            elif kind == 'complete':
                if m[1]!=self.sequence or m[3]!=digest:
                    raise ValueError('Source revision mismatch. Reapply the source.')
                if errors:
                    raise ValueError('\n'.join(errors)[:1200])
                check_page_count(m[2])
                if any('raster' not in frames[i] for i in range(m[2])):
                    raise ValueError('No complete page was produced. Check the LaTeX source.')
                pages = pages_for(raw,[frames[i] for i in range(m[2])],self.files,self.dir)
                self.source = source
                self.result = dict(pages=pages,hash=digest,sequence=self.sequence,
                                   ms=round((time.monotonic()-started)*1000))
                return self.result


def export_pdf(source):
    with tempfile.TemporaryDirectory(prefix='pagetex-export-') as tmp:
        path = Path(tmp)
        (path/MAIN).write_bytes(source.encode())
        for _ in range(2):
            result = subprocess.run(['xelatex','-halt-on-error','-interaction=nonstopmode',
                                     '-no-shell-escape',MAIN],cwd=tmp,timeout=25,
                                    stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            if result.returncode:
                raise ValueError(result.stdout.decode(errors='replace')[-900:])
        return (path/'paper.pdf').read_bytes()


engine = Live()
project_session = Session()
lock = threading.Lock()


class LocalServer(ThreadingHTTPServer):
    # Release the resident project's compiler processes and page cache on idle.
    last_project = 0

    def service_actions(self):
        if time.monotonic()-self.last_project>300 and lock.acquire(blocking=False):
            try:
                if time.monotonic()-self.last_project>300:
                    project_session.close()
            finally:
                lock.release()


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def reply(self, data, mime='application/json', status=200):
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(data)))
        self.send_header('X-Frame-Options','DENY')
        if self.command=='GET' and self.path=='/':
            if RUNTIME is not None:
                self.send_header('X-InSituTeX-Runtime',RUNTIME)
            if lock.locked():
                self.send_header('X-InSituTeX-Busy','1')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        files = {'/':(HERE/'live.html','text/html; charset=utf-8'),
                 '/bib-fields.js':(HERE/'bib-fields.js','application/javascript; charset=utf-8'),
                 '/library.js':(HERE/'library.js','application/javascript; charset=utf-8'),
                 '/library.css':(HERE/'library.css','text/css; charset=utf-8'),
                 '/citations.js':(HERE/'citations.js','application/javascript; charset=utf-8'),
                 '/hover-preview.js':(HERE/'hover-preview.js','application/javascript; charset=utf-8'),
                 '/label-refs.js':(HERE/'label-refs.js','application/javascript; charset=utf-8'),
                 '/caption-fields.js':(HERE/'caption-fields.js','application/javascript; charset=utf-8'),
                 '/captions.js':(HERE/'captions.js','application/javascript; charset=utf-8'),
                 '/comments.js':(HERE/'comments.js','application/javascript; charset=utf-8'),
                 '/figures.js':(HERE/'figures.js','application/javascript; charset=utf-8'),
                 '/tables.js':(HERE/'tables.js','application/javascript; charset=utf-8'),
                 '/heading-styles.js':(HERE/'heading-styles.js','application/javascript; charset=utf-8'),
                 '/scroll-sync.js':(HERE/'scroll-sync.js','application/javascript; charset=utf-8'),
                 '/spacing.js':(HERE/'spacing.js','application/javascript; charset=utf-8'),
                 '/page-text.js':(HERE/'page-text.js','application/javascript; charset=utf-8'),
                 '/find.js':(HERE/'find.js','application/javascript; charset=utf-8'),
                 '/live.js':(HERE/'live.js','application/javascript; charset=utf-8'),
                 '/sample.tex':(SAMPLE,'text/plain; charset=utf-8')}
        if self.path not in files:
            return self.reply(b'',status=404)
        path,mime=files[self.path]
        self.reply(path.read_bytes(),mime)

    def do_POST(self):
        host = f'127.0.0.1:{self.server.server_port}'
        if (self.path not in ('/render','/pdf','/archive') or self.headers.get('Host')!=host
                or self.headers.get('Origin')!='http://'+host
                or self.headers.get('Content-Type')!='application/json'):
            self.close_connection=True
            return self.reply(b'',status=403)
        try:
            n = int(self.headers.get('Content-Length','0'))
            if not 0<n<16_000_000:
                self.close_connection=True
                raise ValueError('Source too large for this demo.')
            body=json.loads(self.rfile.read(n))
            source=body['source']
            if (not isinstance(source,str) or '\0' in source
                    or (body.get('project') is None and not source.strip())):
                raise ValueError('Expected a nonempty UTF-8 document.')
            if body.get('project') is not None:
                project=body['project']
                if self.path=='/archive':
                    return self.reply(archive(unpack(project,source)[1]),'application/zip')
                with lock:
                    result=render_project(project,source,pdf=self.path=='/pdf',session=project_session)
                    self.server.last_project = time.monotonic()
                if self.path=='/pdf':
                    return self.reply(result,'application/pdf')
                # Send the same compact UTF-8 maps as the managed preview worker.
                return self.reply(json.dumps(dict(result,revision=body['revision']),
                                             ensure_ascii=False,separators=(',',':')).encode())
            if self.path=='/archive' or n>=500000:
                raise ValueError('Expected a project or a single file smaller than 500 KB.')
            if self.path=='/pdf':
                with lock:
                    pdf=export_pdf(source)
                return self.reply(pdf,'application/pdf')
            with lock:
                try:
                    project_session.close()
                    result=engine.render(source)
                except Exception:
                    engine.close()
                    raise
            response=dict(result,revision=body['revision'])
        except (ValueError,OSError,KeyError,TypeError,subprocess.TimeoutExpired) as err:
            response={'error':str(err)}
        self.reply(json.dumps(response,separators=(',',':')).encode())


if __name__=='__main__':
    atexit.register(engine.close)
    def stop(signum, frame):
        raise SystemExit
    signal.signal(signal.SIGTERM,stop)
    atexit.register(project_session.close)
    with LocalServer(('127.0.0.1',editor_port()),Handler) as http:
        print(f'In Situ TeX at http://127.0.0.1:{http.server_port}/ • trusted local documents only',flush=True)
        http.serve_forever()
