"""Serial, headless TeXpresso test client. Use only with trusted synthetic TeX."""
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
ORIGINAL = ROOT / 'upstream/texpresso/build'
MAIN = 'paper.tex'
MAX_PAGES = 100  # Also enforced before rasterization in browser.patch.
SCALE = 72 / (72.27 * 65536)


def check_page_count(count):
    if count > MAX_PAGES:
        raise ValueError(f'This document has {count} pages. In Situ TeX supports up to {MAX_PAGES} pages.')
    if count < 1:
        raise ValueError('No complete page was produced. Check the LaTeX source.')


def launcher_path(name):
    """Never resolve an executable or cache relative to a document folder."""
    value = os.environ.get(name)
    if value is None:
        return None
    path = Path(value)
    if not path.is_absolute():
        raise ValueError(f'{name} must be an absolute path.')
    return path


ENGINES = launcher_path('INSITUTEX_ENGINES') or ROOT / '.local'
CACHE_ROOT = launcher_path('INSITUTEX_CACHE')
BUILD = ENGINES / 'tagged-txp/build'
CACHE = CACHE_ROOT / 'tagged' if CACHE_ROOT else ORIGINAL / 'cache'


def runtime_fingerprint():
    """Only the desktop launcher supplies this opaque cache and readiness key."""
    value = os.environ.get('INSITUTEX_RUNTIME')
    if value is not None and not re.fullmatch(r'[0-9a-f]{64}',value):
        raise ValueError('Invalid INSITUTEX_RUNTIME fingerprint.')
    return value


RUNTIME = runtime_fingerprint()


def format_cache(base, worker=None):
    # Keep the build-time defaults for standalone runs. A new TeX distribution
    # must generate its own format. Concurrent checkpoint engines cannot safely
    # create the same .fmt and .deps files on the first run.
    if RUNTIME is not None:
        base = base / RUNTIME
    if worker and (RUNTIME is not None or CACHE_ROOT is not None):
        base = base / worker
    base.mkdir(parents=True, exist_ok=True)
    return str(base)


# One byte per direct source character. Escaped symbols, command syntax and
# quotes that can become ligatures are outside this native mapping path.
LITERAL = rb'[A-Za-z0-9 .,!?:;()/@+*=-]'


@dataclass(frozen=True)
class Glyph:
    file: str
    revision: str
    byte: int
    value: int
    x: float
    right: float
    baseline: float

    def splice(self, file, source, replacement):
        if file != self.file or sha256(source).hexdigest() != self.revision:
            raise ValueError('stale or wrong source')
        if not re.fullmatch(LITERAL+rb'*', replacement):
            raise ValueError('unsupported visual replacement')
        return source[:self.byte] + replacement + source[self.byte+1:]


# Keep the original scanner columns. Mask command names, braces, optional
# short headings, trailing labels and comments outside visual edits.
HEADING = re.compile(
    rb' *\\(?:title|author|(?:part|chapter|(?:sub){0,2}section)\*?(?: *\['+LITERAL+rb'+\])?)'
    rb' *\{('+LITERAL+rb'+)\} *(?:\\label *\{[A-Za-z0-9:._-]+\} *)?(?:%.*)?'
)


# Match complete lines of plain prose with one or more literal typewriter
# arguments. Keep each argument at its original scanner column.
TYPEWRITER = re.compile(rb'\\texttt *\{('+LITERAL+rb'*)\}')


def typewriter_row(line):
    if rb'\texttt' not in line:
        return None
    code = line.split(b'%', 1)[0].rstrip(b' \t')
    body = re.sub(rb'^(?:[ \t]|\xc2\xa0)+', b'', code)
    extra = code[:len(code)-len(body)].count(b'\xc2\xa0')
    # A name and address can also share a single author declaration.
    wrapper = re.fullmatch(rb'\\author *\{(.*)\}', body)
    content = wrapper[1] if wrapper else body
    rest = TYPEWRITER.sub(b'', content)
    if rest == content or not re.fullmatch(LITERAL+rb'*(?:\\\\)*', rest):
        return None
    mask = bytearray(b' ' * len(code))
    for arg in TYPEWRITER.finditer(code):
        mask[arg.start(1):arg.end(1)] = arg[1]
    return bytes(mask[extra:]), extra


def author_rows(lines):
    """Allow plain rows only inside a complete, recognized author block.

    Preserve scanner columns by masking indentation. Each leading NBSP
    occupies one scanner column but two UTF-8 bytes. Typewriter arguments
    are resolved separately from names and affiliations.
    """
    result = {}
    pending = None
    for row, line in enumerate(lines, 1):
        code = line.split(b'%', 1)[0].rstrip(b' \t\r\n')
        if pending is None:
            if re.fullmatch(rb'[ \t]*\\author *\{', code):
                pending = {}
            continue
        body = re.sub(rb'^(?:[ \t]|\xc2\xa0)+', b'', code)
        if body == b'}':
            result.update(pending)
            pending = None
            continue
        if re.fullmatch(rb'(?:\\\\)*', body) or body == rb'\and' or typewriter_row(code):
            continue
        match = re.fullmatch(rb'('+LITERAL+rb'+)(?:\\\\)*', body)
        if not match:
            pending = None
            continue
        indent = code[:len(code)-len(body)]
        extra = indent.count(b'\xc2\xa0')
        pending[row] = (b' ' * (len(indent)-extra) + match[1], extra)
    return result


# Mask inline math before checking plain prose. Keep the scanner columns
# of the surrounding text and never authorize a glyph inside the delimiters.
INLINE_MATH = re.compile(rb'\\\([^\r\n$%]*?\\\)|(?<!\\)\$[^$\r\n%]+\$')


def prose_row(line):
    if not line.isascii():
        return None
    # Shift+Return ends a source line with \\{}. The empty group stops
    # LaTeX's option lookahead from consuming the next tagged character.
    # Keep the preceding prose at its original columns, never the break.
    line = re.sub(rb'\\\\(?:\{\})?[ \t]*\Z', b'', line)
    masked = INLINE_MATH.sub(lambda m: b' '*len(m[0]),line)
    masked = re.sub(rb'\(\\ref\{[A-Za-z0-9:._-]+\}\)|\\(?:eq)?ref\{[A-Za-z0-9:._-]+\}',
                    lambda m: b' '*len(m[0]),masked)
    return masked if re.fullmatch(LITERAL+rb'+',masked) else None


def source_lookup(sources):
    """Index the original bytes once per revision, even for a long document."""
    lookup = {}
    for name, source in sources.items():
        revision = sha256(source).hexdigest()
        offset = 0
        lines = source.splitlines(keepends=True)
        authors = author_rows(lines)
        for i, line in enumerate(lines, 1):
            literal = line.rstrip(b'\r\n')
            heading = HEADING.fullmatch(literal)
            if heading:
                masked = b' ' * heading.start(1) + heading[1]
                lookup[name,-i] = (masked, offset, revision)
            elif field := authors.get(i) or typewriter_row(literal):
                masked, extra = field
                lookup[name,-i] = (masked, offset+extra, revision)
            elif prose := prose_row(literal):
                lookup[name,i] = (prose, offset, revision)
            offset += len(line)
    return lookup


def resolve(records, files, sources):
    return resolve_page(records, files, source_lookup(sources))


def resolve_page(records, files, lookup):
    """Validate native run tags against exact bytes, independent of page text."""
    candidates = {}
    rows = set()
    for tag, row, col, y, end, *pairs in records:
        name = files.get(tag)
        if (name,row) not in lookup or col < 1 or not pairs or len(pairs)%2:
            continue
        line, offset, revision = lookup[name,row]
        chars = bytes(pairs[::2])
        start = col-1
        stop = start+len(chars)
        if line[start:stop] != chars:
            continue
        xs = pairs[1::2]+[end]
        if any(a>=b for a,b in zip(xs,xs[1:])):
            continue
        rows.add((name,row))
        for j,c in enumerate(chars):
            key = (name,row,start+j)
            g = Glyph(name,revision,offset+start+j,c,xs[j]*SCALE,xs[j+1]*SCALE,y*SCALE)
            candidates[key] = None if key in candidates else g
    glyphs = []
    for (name,row),(line,_,_) in lookup.items():
        if (name,row) not in rows:
            continue
        for word in re.finditer(rb'\S+',line):
            group = [candidates.get((name,row,i)) for i in range(*word.span())]
            if all(group) and len({g.baseline for g in group})==1 and all(
                    a.right <= b.x+.01 and abs(a.right-b.x)<.02 for a,b in zip(group,group[1:])):
                glyphs.extend(group)
    counts = Counter((g.file,g.byte) for g in glyphs)
    boxes = Counter((g.x,g.baseline) for g in glyphs)
    return [g for g in glyphs if counts[g.file,g.byte]==1 and boxes[g.x,g.baseline]==1]


@dataclass
class Page:
    digest: str
    records: list
    files: dict
    geometry: list

    def check(self, sources):
        glyphs = resolve(self.records,self.files,sources)
        for g in glyphs:
            assert sources[g.file][g.byte] == g.value
            if self.geometry is not None:
                assert sum(abs(x-g.x)<.015 and abs(y-g.baseline)<.015
                           for _,x,y in self.geometry)==1, g
        return glyphs


class Engine:
    def send(self,*args):
        self.proc.stdin.write(json.dumps(args,ensure_ascii=False)+'\n')
        self.proc.stdin.flush()

    def change(self,offset,length,text,file=MAIN):
        self.send('change',self.path(file),offset,length,text)

    @staticmethod
    def path(file):
        return str(ROOT/'.local'/file)

    def wait(self,page,accept=lambda result: True,diagnostic=False):
        signal.alarm(12)
        records = geometry = None
        try:
            for line in self.proc.stdout:
                if not line.startswith('['):
                    continue
                msg = json.loads(line)
                if msg[0]=='input-file':
                    self.files[msg[1]]=msg[2]
                elif msg[:2]==['append','out'] and 'Undefined control sequence' in msg[-1]:
                    if diagnostic:
                        return
                    raise RuntimeError(msg[-1])
                elif msg[0]=='geometry' and msg[1]==page:
                    geometry=msg[2]
                elif msg[0]=='pagetex' and msg[1]==page:
                    records=msg[2]
                elif msg[0]=='raster' and msg[1]==page:
                    result=Page(msg[2],records,self.files.copy(),geometry)
                    records=geometry=None
                    if not diagnostic and accept(result):
                        return result
            raise RuntimeError('TeXpresso exited')
        finally:
            signal.alarm(0)


def timeout(*_):
    raise TimeoutError('No matching TeXpresso page within 12 seconds')


@contextmanager
def session(source,page=0,original=False,geometry=False,extras=None):
    old = signal.signal(signal.SIGALRM,timeout)
    e = Engine()
    e.files = {}
    exe = ORIGINAL/'probe' if original else BUILD/'texpresso'
    env = dict(os.environ,SDL_VIDEODRIVER='dummy',XDG_CACHE_HOME=format_cache(CACHE))
    if geometry:
        env['PAGETEX_GEOMETRY']='1'
    start = time.perf_counter()
    with (ROOT/'.local/txp-run.log').open('w') as log:
        e.proc = subprocess.Popen([exe,'-texlive','-json','-stream',e.path(MAIN)],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,text=True,env=env)
        try:
            for name,content in (extras or {}).items():
                e.send('open',e.path(name),content)
            e.send('open',e.path(MAIN),source)
            e.send('resume')
            for index in range(page+1):
                if index:
                    e.send('next-page')
                e.initial=e.wait(index)
            e.startup=round(1000*(time.perf_counter()-start),2)
            yield e
        finally:
            signal.signal(signal.SIGALRM,old)
            e.proc.terminate()
            try:
                e.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                e.proc.kill()
                e.proc.wait()
            e.proc.stdin.close()
            e.proc.stdout.close()


def fresh(*args,**kwargs):
    with session(*args,**kwargs) as e:
        return e.initial
