"""Time JSON byte changes through complete grayscale raster and checksum."""
import json, os, subprocess, time, statistics, signal
from contextlib import contextmanager
from pathlib import Path

build = Path('upstream/texpresso/build').resolve()
env = dict(os.environ, SDL_VIDEODRIVER='dummy', XDG_CACHE_HOME=str(build/'cache'))
path = str(Path('.local/paper.tex').resolve())
clock = time.perf_counter
signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError()))

class Session:
    def send(self, *args):
        self.p.stdin.write(json.dumps(args)+'\n')
        self.p.stdin.flush()

    def wait(self, page, old=None):
        signal.alarm(10)
        for line in self.p.stdout:
            if not line.startswith('['): continue
            msg = json.loads(line)
            if msg[0]=='raster' and msg[1]==page and msg[2]!=old:
                signal.alarm(0)
                return msg[2]
        raise RuntimeError('unexpected exit')

@contextmanager
def session(source, page):
    s = Session()
    start = clock()
    s.p = subprocess.Popen([build/'probe','-texlive','-json','-stream',path],
        env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        s.send('open',path,source)
        s.send('resume')
        for i in range(page+1):
            if i: s.send('next-page')
            s.digest = s.wait(i)
        s.initial = round((clock()-start)*1000,2)
        yield s
    finally:
        signal.alarm(0)
        s.p.terminate()
        s.p.wait(timeout=3)

if __name__ == '__main__':
    for count,page in [(1,0),(5,0),(5,2),(5,4)]:
        body = '\\newpage\n'.join(f'Page {i} Alpha.\n'+
            'We measure molecular properties at equilibrium. '*32+'\n' for i in range(count))
        source = '\\documentclass{article}\n\\begin{document}\n'+body+'\\end{document}\n'
        offset = source.index(f'{page} Alpha')+2
        other = source[:offset]+'Z'+source[offset+1:]
        with session(other,page) as ref:
            changed = ref.digest
        with session(source,page) as s:
            original = s.digest
            assert original != changed
            runs = []
            for i in range(20):
                start = clock()
                s.send('change',path,offset,1,'A' if i%2 else 'Z')
                s.digest = s.wait(page,s.digest)
                runs.append(round((clock()-start)*1000,2))
                assert s.digest == (original if i%2 else changed)
            print(json.dumps(dict(pages=count,target=page+1,bytes=len(source),startup_ms=s.initial,
                median_ms=statistics.median(runs),p95_ms=sorted(runs)[18],runs_ms=runs,
                checksums=[original,changed])),flush=True)
