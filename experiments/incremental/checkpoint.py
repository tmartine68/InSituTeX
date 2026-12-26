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
from prose import literals, style_environments, tagged_files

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


def prose_edit(old, new, main, styles=frozenset()):
    # Reuse is limited to one splice in a literal text run, never a
    # structural edit. Offsets for actual checkpoint selection are bytes.
    a = 0
    while a<min(len(old),len(new)) and old[a]==new[a]:
        a += 1
    b,c = len(old),len(new)
    while min(b,c)>a and old[b-1]==new[c-1]:
        b -= 1
        c -= 1
    if not re.fullmatch(LITERAL+rb'*',old[a:b]+new[a:c]):
        return False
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
        styles = style_environments(old.get(root,b''))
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

    def close(self):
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

    def convert(self):
        stem = self.root[:-4]
        subprocess.run(['xdvipdfmx','-q','-z','0','-o',stem+'.pdf',stem+'.xdv'],cwd=self.folder,
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20,check=True)


class Session:
    """Serialized by the live server. No compiler state is saved to the project."""
    def __init__(self):
        self.tmp = None
        self.chains = []
        self.before_picker = None

    def close(self):
        self.before_picker = None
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
            job = worker.submit(diagnostic.convert)
            clean.convert()
            job.result()
        # Retain only a source version one literal citation away. Further
        # checkbox changes at that same location can share the original.
        if kind in ('citation','after-cancel'):
            if not self.before_picker or single_edit(self.root,self.before_picker,files)!='citation':
                self.before_picker = before if kind=='citation' else None
        else:
            self.before_picker = None
        return clean.folder,diagnostic.folder,records,stats
