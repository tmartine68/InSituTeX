"""Bounded, disposable TeXpresso XeTeX checkpoints for static inputs."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import tempfile
import time

from bibliography import auxiliary, bib_inputs, run_bibtex
from bridge import CACHE_ROOT, ENGINES, LITERAL, format_cache
from captions import caption_ranges
from cells import scan_cells
from prose import literal_ranges, literals, prose_environments, tagged_files

BUILD = ENGINES/'project-txp'
ENGINE = BUILD/'build/texpresso-xetex'
CACHE = CACHE_ROOT/'project' if CACHE_ROOT else BUILD/'cache'
BEGIN = rb'\begin{document}'


class Restart(Exception):
    """The stock renderer must establish a new baseline."""


def supports(root, files):
    # Checkpoint source IDs use full paths. Output streams are still flat
    # and package code may have untracked dependencies or write new files.
    if '/' in root or any(name.endswith(('.sty','.cls')) for name in files):
        return False
    sources = [raw for name,raw in files.items() if name.endswith('.tex')]
    # The checkpoint adapter handles static inputs and the ordinary
    # aux/out/bbl streams. Leave other file I/O and dynamic dependencies to stock.
    unsupported = (rb'\\(?:include|includeonly|openin|openout|read|write|inputlineno|'
                   rb'filemoddate|filesize|filedump|mdfivesum|tableofcontents|'
                   rb'makeindex|setmainfont|setsansfont|setmonofont)\b'
                   rb'|\\(?:usepackage|RequirePackage)(?:\[[^]]*\])?\s*\{[^}]*\bfontspec\b')
    return (ENGINE.is_file() and 1<=len(sources)<=64 and files[root].count(BEGIN)==1
            and not any(re.search(unsupported,s) for s in sources))


def _page_break(joined, split):
    """Match one plain paragraph or line break emitted by page-text.js."""
    if not re.fullmatch(rb'[ \t\r\n]*',joined):
        return False
    lines = re.findall(rb'\r\n?|\n',joined)
    if len(lines)>2 or len(set(lines))>1:
        return False
    # At a paragraph end Return keeps the existing separator verbatim.
    tail = joined if len(lines)==2 else b''
    for nl in lines[:1] or (b'\n',b'\r\n',b'\r'):
        if split in (nl+nl+tail,br'\\{}'+nl+tail):
            return True
    # A source paragraph joined by Backspace or Delete can be indented.
    return joined in (b'',b' ') and bool(re.fullmatch(rb'[ \t]*(\r\n?|\n)[ \t]*\1[ \t]*',split))


def _break_edit(old,new,a,b,c,main,styles):
    # Restore the entire separator, including a shared CRLF or spaces
    # stripped by the byte diff. No command, field or comment may be an edge.
    while a and old[a-1] in b' \t\r\n':
        a -= 1
    while b<len(old) and old[b] in b' \t\r\n':
        b += 1
        c += 1
    if not a or b==len(old) or not re.fullmatch(LITERAL+rb'{2}',old[a-1:a]+old[b:b+1]):
        return False
    before,after = old[a:b],new[a:c]
    if not (_page_break(before,after) or _page_break(after,before)):
        return False
    # The parser indexes Unicode characters. The two candidate separators
    # are ASCII and the prefix before them is byte-identical.
    left = len(old[:a].decode())-1
    def body_edges(raw,right):
        found = False
        for lo,hi,scope in literal_ranges(raw.decode(),main,False,styles,visual=True):
            if lo>right:
                break
            if scope=='body':
                if lo<=left<hi:
                    found = True
                if lo<=right<hi:
                    return found
        return False
    return body_edges(old,left+1+len(before)) and body_edges(new,left+1+len(after))


def _splice(old,new):
    """The maximal common prefix, then the nonoverlapping common suffix."""
    # Compare whole slices in C. Rechecking individual bytes in Python
    # is expensive for a long chapter even if a single letter changed.
    a = 0
    high = min(len(old),len(new))
    while a<high:
        mid = (a+high+1)//2
        if old[a:mid]==new[a:mid]:
            a = mid
        else:
            high = mid-1
    suffix = 0
    high = min(len(old),len(new))-a
    while suffix<high:
        mid = (suffix+high+1)//2
        if old[-mid:len(old)-suffix]==new[-mid:len(new)-suffix]:
            suffix = mid
        else:
            high = mid-1
    return a,len(old)-suffix,len(new)-suffix


def prose_edit(old, new, main, styles=frozenset()):
    # Accept one literal splice or a verified change of separator. Actual
    # checkpoint selection still checks the consumed bytes of both passes.
    a,b,c = _splice(old,new)
    if not re.fullmatch(LITERAL+rb'*',old[a:b]+new[a:c]):
        return _break_edit(old,new,a,b,c,main,styles)
    start = len(old[:a].decode())
    return any(lo<=start and start+b-a<=hi for lo,hi in literals(old.decode(),main,styles=styles))


def citation_edit(old, new, main, styles=frozenset()):
    """Accept one literal key-list change or one whole citation splice.

    Check both revisions independently of the UI. The picker may add a
    joining space on either side or remove a preceding nonbreaking space.
    """
    old,new = old.decode(),new.decode()
    start = 0
    while start<min(len(old),len(new)) and old[start]==new[start]:
        start += 1

    def candidates(text):
        for a,b in literals(text,main,include_citations=True,styles=styles):
            if a>start+1:
                break
            if text[a]=='\\' and b>=start-1:
                yield a,b

    before,after = list(candidates(old)),list(candidates(new))
    for a,b in before:
        for c,d in after:
            if (a==c and old[b:]==new[d:] and
                    old[:old.rindex('{',a,b)]==new[:new.rindex('{',c,d)]):
                return True
    for text,other,spans in ((old,new,before),(new,old,after)):
        for a,b in spans:
            if re.search(r'[\\{}]',text[a+1:text.rindex('{',a,b)]):
                continue  # Nonliteral notes can execute arbitrary commands.
            for left in (a,a-1) if a and text[a-1] in ' ~' else (a,):
                for right in (b,b+1) if text[b:b+1]==' ' else (b,):
                    if text[:left]+text[right:]==other:
                        return True
    return False


def wording_edit(old,new,main,ranges):
    """One isolated change to text or numbers inside an existing object."""
    old,new = old.decode(),new.decode()
    for (key,a,b),(other,c,d) in zip(ranges(old,main),ranges(new,main)):
        if key!=other or a!=c or len(old)-b!=len(new)-d or old[:a]!=new[:c] or old[b:]!=new[d:]:
            continue
        # Keep the TeX structure unchanged. New control sequences, grouping,
        # comments or math delimiters go through the full document build.
        syntax = r'\\(?:[A-Za-z@]+|.)|[^A-Za-z0-9 \t.,!?;:()\'"-]'
        return re.findall(syntax,old[a:b])==re.findall(syntax,new[c:d])
    return False


def caption_edit(old,new,main):
    return (rb'\caption' in old and rb'\caption' in new and
            wording_edit(old,new,main,caption_ranges))


def cell_ranges(source,main):
    for cell in scan_cells(source,main):
        yield cell[2:],cell.start,cell.end


def without_citations(seed):
    # Only the classic, literal \citation records are bookkeeping. Never
    # ignore \bibcite labels, page references, bookmarks or the .bbl.
    return {name:re.sub(rb'(?m)^\\citation\{[A-Za-z0-9_:.+/*, -]+\}\r?\n',b'',data)
            if name.endswith('.aux') else data for name,data in seed.items()}


def single_edit(root,old,files):
    changes = [n for n in files if old[n]!=files[n]]
    if len(changes)!=1:
        return None
    name = changes[0]
    if name.endswith('.tex'):
        styles = prose_environments(old.get(root,b''),old)
        if prose_edit(old[name],files[name],name==root,styles):
            return 'prose'
        if caption_edit(old[name],files[name],name==root):
            return 'caption'
        if citation_edit(old[name],files[name],name==root,styles):
            return 'citation'
        if rb'tabular' in old[name] and wording_edit(old[name],files[name],name==root,cell_ranges):
            return 'cell'


class Chain:
    """Each parent waits for its child. Only the deepest parent reads commands."""
    def __init__(self,folder,root,seed):
        self.folder = folder
        folder.mkdir()
        for name,data in seed.items():
            (folder/name).write_bytes(data)
        self.root = root
        self.stack = []
        self.proc = self.sock = self.reader = None
        self.files = {}
        # Keep the converter's subset names stable across edits. Do not
        # change TeX's clock, or override an existing reproducible build.
        self.pdf_epoch = os.environ.get('SOURCE_DATE_EPOCH',str(int(time.time())))
        self.converter = None
        self.standby = None

    def close(self):
        self._stop_converters()
        if self.reader:
            self.reader.close()
        if self.sock:
            self.sock.close()
        if self.proc:
            try:
                self.proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.proc.pid,signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.proc.wait()

    def start(self,files):
        self.names = [self.root]+[n for n in files if n!=self.root and n.endswith('.tex')]
        # First checkpoint must precede LaTeX's read of the auxiliary file.
        # Bibliography renumbering can invalidate even the first page.
        raw = files[self.root]
        self.preamble = raw.rfind(b'\n',0,raw.index(BEGIN))+1
        self.sock,child = socket.socketpair()
        self.sock.settimeout(12)
        with child:
            fd = child.fileno()
            env = dict(os.environ, XDG_CACHE_HOME=format_cache(CACHE, self.folder.name),
                       PAGETEX_FD=str(fd), PAGETEX_FILES='\n'.join(self.names),
                       PAGETEX_BEGIN=str(self.preamble))
            self.proc = subprocess.Popen([ENGINE,'-texlive',self.root],cwd=self.folder,env=env,
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                pass_fds=[fd],start_new_session=True)
        self.reader = self.sock.makefile('rb')

    def resume(self,files,reload_labels):
        # Closed inputs are dependencies in their entirety (-1). Even a
        # parent's partly read input must match, not just the active child.
        changes = [(i,self.files[n],files[n]) for i,n in enumerate(self.names)
                   if self.files[n]!=files[n]]
        for k in reversed(range(len(self.stack))):
            pages,consumed = self.stack[k]
            if reload_labels and (k or pages or consumed[0]!=self.preamble):
                continue
            if any(not (self.seen & (1<<i)) or not 0<=consumed[i]<len(old)
                   or old[:consumed[i]]!=new[:consumed[i]]
                   for i,old,new in changes):
                continue
            self.sock.sendall(b'U'*(len(self.stack)-k-1)+b'R')
            del self.stack[k+1:]
            return pages
        raise Restart('no compatible prefix')

    def run(self,files,reload_labels=False):
        for name,data in files.items():
            if self.files.get(name)!=data:
                if '/' in name:
                    (self.folder/name).parent.mkdir(parents=True,exist_ok=True)
                (self.folder/name).write_bytes(data)
        started = time.monotonic()
        if not self.proc:
            self.start(files)
            reused = 0
        else:
            reused = self.resume(files,reload_labels)
        while True:
            msg = self.reader.readline(2048).split()
            if not msg:
                raise Restart('checkpoint engine stopped')
            if msg[0]==b'P' and len(msg)==len(self.names)+2:
                self.stack.append((int(msg[1]),list(map(int,msg[2:]))))
            elif len(msg)==4 and msg[:2]==[b'D',b'1'] and self.stack:
                self.seen = int(msg[3])
                break
            else:
                raise Restart('unsupported TeX job')
        elapsed = round((time.monotonic()-started)*1000)
        self.files = files
        return reused,elapsed

    def _start_converter(self):
        # The stock converter reads its full configuration and font maps
        # before waiting on stdin. Keep each output separate and outside
        # the TeX directory. No XDV input is supplied speculatively.
        if self.standby:
            return
        with tempfile.NamedTemporaryFile(dir=self.folder.parent,delete=False) as out:
            pending = Path(out.name)
            try:
                proc = subprocess.Popen(
                    ['xdvipdfmx','-q','-z','0'],cwd=self.folder,
                    stdin=subprocess.PIPE,stdout=out,stderr=subprocess.PIPE,
                    env=dict(os.environ,SOURCE_DATE_EPOCH=self.pdf_epoch))
            except OSError:
                pending.unlink(missing_ok=True)
                raise
            if self.converter is None:
                self.converter,self.pending_pdf = proc,pending
            else:
                self.standby = proc,pending

    def _stop_converters(self):
        # Both workers close the session on idle. If the parent dies, its
        # private stdin pipes close and the waiting converters receive EOF.
        while self.converter is not None:
            self._advance_converter()

    def _advance_converter(self):
        if self.converter is not None:
            with self.converter as proc:
                if proc.poll() is None:
                    proc.kill()
            self.converter = None
            self.pending_pdf.unlink(missing_ok=True)
            if self.standby:
                self.converter,self.pending_pdf = self.standby
                self.standby = None

    def _stream_pdf(self,xdv):
        try:
            if self.converter is None:
                self._start_converter()
            if self.converter.poll() is not None:
                return False
            self.converter.communicate(input=xdv.read_bytes(),timeout=20)
            if self.converter.returncode:
                return False
            with self.pending_pdf.open('rb') as pdf:
                if pdf.read(5)!=b'%PDF-':
                    return False
                pdf.seek(-32,os.SEEK_END)
                if not pdf.read().rstrip().endswith(b'%%EOF'):
                    return False
            self.pending_pdf.replace(xdv.with_suffix('.pdf'))
            return True
        except OSError:
            return False
        finally:
            self._advance_converter()

    def convert(self):
        stem = self.root[:-4]
        xdv = self.folder/(stem+'.xdv')
        # Bound the extra input buffer. Large jobs and converters without
        # stdin support keep the original file-based conversion path.
        stream = xdv.stat().st_size <= 32*1024*1024
        if not stream:
            self._stop_converters()
        if not stream or not self._stream_pdf(xdv):
            subprocess.run(['xdvipdfmx','-q','-z','0','-o',stem+'.pdf',stem+'.xdv'],
                           cwd=self.folder,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                           env=dict(os.environ,SOURCE_DATE_EPOCH=self.pdf_epoch),timeout=20,check=True)
        if stream:
            try:
                # Font startup can take longer than a single edit. Rotate
                # two slots so startup overlaps two successive edits.
                while self.standby is None:
                    self._start_converter()
            except OSError:
                pass  # Speculation must never invalidate a successful render.


class Session:
    """Serialized by the live server. No compiler state is saved to the project."""
    def __init__(self):
        self.tmp = None
        self.chains = []
        self.before_picker = None
        self.calibration = {}
        self.page_cache = []

    def close(self):
        self.before_picker = None
        self.calibration.clear()
        self.page_cache.clear()
        for chain in self.chains:
            chain.close()
        self.chains.clear()
        if self.tmp:
            self.tmp.cleanup()
            self.tmp = None

    def begin(self,root,seed):
        self.close()
        if any('/' in name for name in seed):
            raise Restart('checkpoint engine requires flat output streams')
        self.root = root
        self.seed = seed
        self.tmp = tempfile.TemporaryDirectory(prefix='pagetex-resume-')
        for name in ('clean','tagged'):
            self.chains.append(Chain(Path(self.tmp.name)/name,root,seed))

    def edit_kind(self,root,files):
        if not self.tmp or self.root!=root:
            return None
        old = self.chains[0].files
        if old.keys()!=files.keys():
            return None
        if self.before_picker and old==files:
            # A canceled picker can be reopened with precisely the same draft.
            return 'unchanged'
        kind = single_edit(root,old,files)
        if kind:
            return kind
        # After Cancel the compiler may be one citation ahead of the page.
        # Accept one independently verified splice from the pre-picker copy.
        # Both chains still validate *all* changed inputs against the actual
        # suspended state, including the file whose draft was discarded.
        if self.before_picker and single_edit(root,self.before_picker,files):
            return 'after-cancel'

    def refresh_bibliography(self,files,updated,stats,typeset):
        clean,diagnostic = self.chains
        inputs = bib_inputs(updated,self.root)
        if inputs!=bib_inputs(self.seed,self.root) and any(k==b'bibdata' for k,_ in inputs):
            warnings = run_bibtex(clean.folder,self.root,files,inputs)
            if warnings:
                raise Restart('check BibTeX diagnostics')
            bbl = self.root[:-4]+'.bbl'
            updated = auxiliary(clean.folder)
            if updated.get(bbl)!=self.seed.get(bbl):
                # Regenerate the labels from the real .bbl. A sorted list
                # can change numbers *before* the edited citation.
                _,elapsed = clean.run(files,reload_labels=True)
                stats['texMs'] += elapsed
                stats['passes'] += 1
                seed = auxiliary(clean.folder)
                if bib_inputs(seed,self.root)!=inputs:
                    raise Restart('bibliography inputs changed again')
                (diagnostic.folder/bbl).unlink(missing_ok=True)
                for name,data in seed.items():
                    (diagnostic.folder/name).write_bytes(data)
                if typeset(reload_labels=True)!=seed:
                    raise Restart('unstable bibliography labels')
                return seed
        if without_citations(updated)!=without_citations(self.seed):
            raise Restart('references or page numbers changed')
        return updated

    def compile(self,files,kind=None):
        tagged,records = tagged_files(self.root,files)
        clean,diagnostic = self.chains
        stats = dict(texMs=0,passes=0)
        if kind=='unchanged':
            return clean.folder,diagnostic.folder,records,dict(stats,prefix=0,citation=True)
        before = clean.files

        def typeset(reload_labels=False):
            job = worker.submit(diagnostic.run,tagged,reload_labels)
            pages,elapsed = clean.run(files,reload_labels)
            tag_pages,tag_ms = job.result()
            stats['prefix'] = min(pages,tag_pages)
            stats['texMs'] += max(elapsed,tag_ms)
            stats['passes'] += 1
            return auxiliary(clean.folder)

        with ThreadPoolExecutor(max_workers=1) as worker:
            updated = typeset()
            if kind in ('citation','after-cancel'):
                stats['citation'] = True
                updated = self.refresh_bibliography(files,updated,stats,typeset)
                log = (clean.folder/(self.root[:-4]+'.log')).read_bytes()
                if re.search(rb'Warning: Citation .* undefined|undefined citations',log):
                    raise Restart('check unresolved citation')
                self.seed = updated
            elif kind=='caption' and updated!=self.seed:
                # Hyperref can store the long caption in a \newlabel used
                # by \nameref on an earlier page. Reload the actual labels
                # in both engines, without publishing the intermediate PDF.
                if bib_inputs(updated,self.root)!=bib_inputs(self.seed,self.root):
                    raise Restart('caption changed bibliography inputs')
                for name,data in updated.items():
                    (diagnostic.folder/name).write_bytes(data)
                if typeset(reload_labels=True)!=updated:
                    raise Restart('unstable caption references')
                self.seed = updated
            elif updated!=self.seed:
                raise Restart('references or page numbers changed')
            started = time.monotonic()
            job = worker.submit(diagnostic.convert)
            clean.convert()
            job.result()
            stats['convertMs'] = round((time.monotonic()-started)*1000)
        # Retain only a source version one literal citation away. Further
        # checkbox changes at that same location can share the original.
        if kind in ('citation','after-cancel'):
            if not self.before_picker or single_edit(self.root,self.before_picker,files)!='citation':
                self.before_picker = before if kind=='citation' else None
        else:
            self.before_picker = None
        return clean.folder,diagnostic.folder,records,stats
