"""Test the packaged editor, including both TeX engines, from an empty home.

Run with python3 macos/release/test-runtime.py "/path/to/In Situ TeX.app".
The host interpreter needs only the standard library. MacTeX must be installed.
"""
import argparse
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import subprocess
import tempfile
import time


HOST = '127.0.0.1'


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def test(runtime, work):
    python = [str(runtime/'python/bin/python3'), '-E', '-s', '-B']
    script = runtime/'experiments/incremental/live.py'
    key = secrets.token_hex(32)
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    env = dict(PATH='/Library/TeX/texbin:/usr/bin:/bin:/usr/sbin:/sbin',
               HOME=str(work), TMPDIR=str(work), LANG='en_US.UTF-8',
               TEXMFHOME=str(work/'texmf'), TEXMFVAR=str(work/'var'),
               TEXMFCONFIG=str(work/'config'), XDG_CACHE_HOME=str(work/'cache'),
               INSITUTEX_PORT=str(port), INSITUTEX_RUNTIME=key,
               INSITUTEX_ENGINES=str(runtime/'engines'), INSITUTEX_CACHE=str(work/'TeX cache'))

    def request(path, payload=None):
        connection = HTTPConnection(HOST, port, timeout=75)
        try:
            if payload is None:
                connection.request('GET', path)
            else:
                connection.request('POST', path, json.dumps(payload).encode(), {
                    'Origin': f'http://{HOST}:{port}', 'Content-Type': 'application/json'})
            response = connection.getresponse()
            check(response.status == 200, f'{path} returned {response.status}')
            if path == '/':
                check(response.getheader('X-InSituTeX-Runtime') == key, 'Unexpected listener')
            return response.read()
        finally:
            connection.close()

    def render(payload):
        result = json.loads(request('/render', payload))
        if 'error' in result:
            raise RuntimeError(result['error'])
        check(result['revision'] == payload['revision'] and
              result['hash'] == sha256(payload['source'].encode()).hexdigest(), 'Stale render')
        check(all(p['image'].startswith('data:image/png;base64,iVBOR') for p in result['pages']),
              'Missing rendered page image')
        return result

    def pdf(payload, word):
        data = request('/pdf', payload)
        check(data.startswith(b'%PDF-'), f'Export failed: {data[:200]!r}')
        # Use the bundled PDF reader and verify the edited text, not just a header.
        verify = """import pathlib, pymupdf, sys
if not pathlib.Path(pymupdf.__file__).resolve().is_relative_to(pathlib.Path(sys.argv[1])):
    raise RuntimeError('PyMuPDF loaded from outside the packaged runtime')
with pymupdf.open(stream=sys.stdin.buffer.read(), filetype='pdf') as doc:
    if sys.argv[2] not in doc[-1].get_text():
        raise RuntimeError('Export did not contain the edited text')
"""
        subprocess.run([*python, '-c', verify, str(runtime), word], cwd=work, env=env,
                       input=data, timeout=30, check=True)

    proc = subprocess.Popen([*python, script], cwd=work, env=env, start_new_session=True)
    try:
        deadline = time.monotonic() + 30
        while True:
            check(proc.poll() is None, f'Bundled server exited with {proc.returncode}')
            try:
                html = request('/').decode()
                break
            except ConnectionRefusedError:
                check(time.monotonic() < deadline, 'Bundled server failed to start')
                time.sleep(.1)
        check('src="/live.js"' in html, 'Missing editor script')
        for path in re.findall(r'(?:src|href)="(/[^"]+)"', html):
            check(request(path), f'Empty resource {path}')

        sample = request('/sample.tex').decode()
        before = render(dict(source=sample, revision=1))
        edited = dict(source=sample.replace('molecule', 'crystal', 1), revision=2)
        after = render(edited)
        check(after['sequence'] == before['sequence'] + 1 and
              after['pages'][0]['image'] != before['pages'][0]['image'] and
              any(h[0] == edited['source'].index('crystal') for h in after['pages'][0]['hits']),
              'The sample edit did not update the page and source mapping')
        pdf(edited, 'crystal')
        print('Passed packaged sample render, text edit, source mapping and PDF export.', flush=True)

        main = r"""\documentclass{article}
\begin{document}
First page.
\input{part}
\end{document}
"""
        part = '\\newpage\nBlue letters.\n'
        project = dict(root='main.tex', active='part.tex', files={'main.tex':main, 'part.tex':part})
        before = render(dict(source=part, project=project, revision=3))
        edited = dict(source=part.replace('Blue', 'Green'), project=project, revision=4)
        after = render(edited)
        check(after['checkpoint'] and len(after['pages']) == 2 and
              before['pages'][1]['pixels'] != after['pages'][1]['pixels'] and
              any(h[5] == 'part.tex' and h[0] == edited['source'].index('Green')
                  for h in after['pages'][1]['hits']),
              'The two-file edit did not use checkpoints and the included file mapping')
        pdf(edited, 'Green')
        print('Passed packaged two-file checkpoint edit, source mapping and PDF export.')

        main = main.replace(r'\begin{document}', '\\usepackage{todonotes}\n\\begin{document}')
        note = r'\todo[inline,color=yellow!30]{Review units.}'
        text = part.replace('Blue', note+'Blue')
        project['files'] = {'main.tex':main,'part.tex':text}
        payload = dict(source=text,project=project,revision=5)
        notes = [b for page in render(payload)['pages'] for b in page['comments']]
        start = text.index(note)
        check(len(notes)==1 and notes[0][6:]==['part.tex',start,start+len(note)] and
              text[notes[0][0]:notes[0][5]]=='Review units.',
              'Missing the comment or its exact source range in part.tex')
        pdf(payload, 'Review units.')
        print('Passed packaged comment mapping and PDF export.')
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app', type=Path)
    app = parser.parse_args().app.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix='In Situ TeX test ') as tmp:
        test(app/'Contents/Resources/runtime', Path(tmp).resolve())
