"""Test the packaged editor, both TeX engines and offline workers in an empty home.

Run with python3 macos/release/test-runtime.py "/path/to/In Situ TeX.app".
The host interpreter needs only the standard library. MacTeX must be installed.
"""
import argparse
from base64 import b64decode
from hashlib import sha256
from http.client import HTTPConnection
from io import BytesIO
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
from zipfile import ZipFile

from bundle import WORKERS, verify_local_editor


HOST = '127.0.0.1'


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def check_find(page, word):
    rows = page.get('search', [])
    check(any(word in text and top < bottom and len(edges) == 2 * len(text)
              for text, top, bottom, edges in rows), 'Missing Find text or geometry for ' + word)


def test_workers(python, editor, work, env, check_pdf):
    # Exercise the installed interpreter and both native worker protocols.
    # No project IDs or credentials from the host.
    store = work/'Offline projects'
    worker = [*python, editor/'overleaf_worker.py', '--store', store]

    def call(command, **message):
        result = subprocess.run(command, cwd=work, env=env, input=json.dumps(message).encode(),
                                stdout=subprocess.PIPE, check=True, timeout=75)
        return json.loads(result.stdout)

    client = [*worker, '--overleaf']
    check(call(client, op='projects') == {'projects': []}, 'Overleaf worker startup failed')
    for mode in ('--pilot', '--simulate'):
        result = subprocess.run([*worker, mode], cwd=work, env=env, input=b'{}',
                                capture_output=True, timeout=20)
        check(result.returncode == 2, 'Packaged worker accepted ' + mode)

    # Exercise missing-Git handling even on the build machine. Block any
    # attempt to launch Git, the installer shim, or a network connection.
    # Seed a synthetic saved link locally instead of fetching a project.
    seed = """
import json, sys
def offline(event, args):
    if event.startswith(('socket.', 'subprocess.', 'os.exec', 'os.spawn', 'os.posix_spawn', 'os.system')):
        raise SystemExit('Unexpected external operation: ' + event)
sys.addaudithook(offline)
sys.path.insert(0, sys.argv[1])
import overleaf_transport
from overleaf_exchange import link
from overleaf_sync import Snapshot
from overleaf_worker import overleaf, response
from project_store import Store
overleaf_transport._MAC_GIT = ()
store = Store(sys.argv[2])
fixture = json.load(sys.stdin)
error = response(store, dict(op='lookup', url=fixture['url']), overleaf)
snapshot = Snapshot('main', '1'*40, '2'*40, {k:v.encode() for k,v in fixture['files'].items()})
pid = link(store, snapshot, fixture['url'], 'main.tex', trusted=True)
print(json.dumps(dict(error=error, id=pid)))
"""
    chapter = 'chapters/body.tex'
    files = {'main.tex': '\\documentclass{article}\r\n\\begin{document}\r\n'
                         '\\input{chapters/body}\r\n\\end{document}\r\n',
             chapter: 'Blue letters.\r\n'}
    fixture = call([*python, '-I', '-c', seed, editor, store],
                   url='https://git.overleaf.com/' + 'a'*24, files=files)
    check(fixture['error'] == {'error': 'missingGit'}, 'Missing Git did not fail safely')
    pid = fixture['id']
    helper = [*python, editor/'project_worker.py', '--store', store]
    project = [*helper, 'request', pid]
    opened = call(project, op='open')
    check(opened.get('files') == files, 'Failed to open a local copy offline')
    files[chapter] = 'Green letters.\r\n\\newpage\r\nGreen office at 15\\%.\r\n'
    saved = call(project, op='save', version=opened['version'], active=chapter, draft=None,
                 changes={chapter:files[chapter]}, additions=[])
    reopened = call(project, op='open')
    check(saved.get('pending') and reopened['version'] == saved['version']
          and reopened['active'] == chapter and reopened['files'] == files,
          'Saved changes missing on offline reopen')
    status = call(client, op='status', id=pid)
    check(status.get('pending') and not status['automatic'] and not status['allowPush'],
          'Local editing must keep manual send approval pending')
    check(call(client, op='sync', id=pid, background=True) == {'error': 'disabled'},
          'Background exchange was enabled by default')
    check(call(client, op='configure', id=pid, automatic=True, intervalMinutes=10) == {'error': 'warning'},
          'Scheduling bypassed first send approval')
    call(client, op='configure', id=pid, automatic=True, intervalMinutes=10, allowPush=True)
    status = call(client, op='status', id=pid)
    check(status['automatic'] and status['allowPush'] and status['nextAutomatic'] == status['lastSuccess'] + 600,
          'Project schedule did not survive worker restart')
    call(client, op='configure', id=pid, automatic=False)
    check(call(client, op='sync', id=pid, background=True) == {'error': 'disabled'},
          'Disabling automatic sync did not stop background exchange')
    payload = dict(active=chapter, version=saved['version'], revision=1, visible=list(files), changes={})
    before = call(project, op='render', **payload)['pages']
    check(len(before) == 2, 'Expected a two-page project')
    page = before[0]
    check_find(page, 'Green')
    check(any(hit[0] == 0 and hit[5] == chapter for hit in page['hits']), 'Missing saved chapter mapping')
    check_pdf(b64decode(call(project, op='pdf', **payload)['bytes'], validate=True), 'Green')
    print('Passed packaged scheduling controls, missing Git, offline save, reopen, render and PDF export.')

    def channel(mode, *messages):
        # The Mac sends newline-delimited JSON and reads byte-counted replies.
        data = b''.join(json.dumps(m).encode() + b'\n' for m in messages)
        output = subprocess.run([*helper, mode, pid], cwd=work, env=env, input=data,
                                stdout=subprocess.PIPE, timeout=90, check=True)
        stream = BytesIO(output.stdout)
        replies = []
        for _ in messages:
            n = int(stream.readline())
            body = stream.read(n)
            check(n > 0 and len(body) == n, 'Truncated worker reply')
            replies.append(json.loads(body))
        check(not stream.read(), 'Unexpected worker output')
        return replies

    # A second space changes source offsets but leaves the printed pages
    # unchanged. Let the preview finish first, then verify the save receipt.
    initial = dict(payload, op='render', shiftMaps=True)
    previous = [dict(mapping=p['mapping'], pixels=p['pixels']) for p in before]
    edit = files[chapter].replace('Green letters', 'Green  letters')
    changes = {chapter: edit}
    update = dict(initial, revision=2, pairedSave=True, previous=previous, changes=changes)
    first, preview = channel('serve', initial, update)
    check(first['pages'][1]['mapping'] == previous[1]['mapping'] and preview.get('checkpoint'),
          'Packaged preview worker did not resume the saved project')
    shifted = preview['pages'][1]
    check(shifted.get('shift') == dict(base=previous[1]['mapping'], file=chapter, delta=1)
          and 'hits' not in shifted, 'Missing compact shift for the second page')
    write = dict(op='save', version=saved['version'], active=chapter, draft=None,
                 changes=changes, additions=[])
    receipt, stale = channel('serve-saves', write, write)
    check(receipt['version'] == saved['version'] + 1 and stale.get('error')
          and preview['pairedSave'] == dict(version=receipt['version'], manifest=receipt['manifest'])
          and call(project, op='open')['files'][chapter] == edit, 'Save and preview diverged')
    reference = call(project, **dict(initial, revision=2, version=receipt['version']))
    check(preview['hash'] == reference['hash'] == sha256(edit.encode()).hexdigest()
          and [(p['pixels'], p['mapping']) for p in preview['pages']]
              == [(p['pixels'], p['mapping']) for p in reference['pages']],
          'Packaged checkpoint differs from an independent render')
    print('Passed persistent preview, compact source maps, paired save and stale-write rejection.')

    # Start with an existing, unsent edit. Materialize the saved bytes and
    # exercise both directions using only the temporary home and workers.
    parent = work/'Documents/Overleaf'
    parent.mkdir(parents=True, exist_ok=True)
    name = 'Example paper'
    folder = parent/name
    # WebKit's managed messages only reach project_worker. Folder access
    # goes through the separate native Overleaf worker.
    for op in ('folder', 'adopt', 'relocate'):
        denied = call(project, op=op, version=receipt['version'], parent=str(parent), name=name)
        check(denied.get('error') and not folder.exists(), 'Folder control leaked through the editor worker')
    info = call(client, op='folder', id=pid, parent=str(parent), name=name)
    check(info.get('folder') == str(folder) and not info['changes']
          and (folder/chapter).read_bytes() == edit.encode()
          and (folder/'main.tex').read_bytes() == files['main.tex'].encode(),
          'Working folder did not preserve the pending project')
    inside = edit.replace('Green  letters', 'Blue letters')
    next_save = call(project, **dict(write, version=receipt['version'], changes={chapter:inside}))
    check(next_save.get('pending') and (folder/chapter).read_bytes() == inside.encode(),
          'A saved page edit did not reach the working folder')
    outside = inside.replace('Blue letters', 'External edit')
    (folder/chapter).write_bytes(outside.encode())
    report = call(client, op='folder', id=pid)
    check(report.get('changes') == [chapter], 'External edit missing from review')
    stale = call(project, **dict(write, version=next_save['version']))
    check(stale.get('error') and (folder/chapter).read_bytes() == outside.encode(),
          'An editor save overwrote external changes')
    rescue = call(project, **dict(write, op='recovery', version=next_save['version']))
    with ZipFile(BytesIO(b64decode(rescue['bytes'], validate=True))) as archive:
        check(archive.read(chapter) == edit.encode() and (folder/chapter).read_bytes() == outside.encode(),
              'The recovery ZIP did not preserve both sides of a simultaneous edit')
    approval = dict(op='adopt', id=pid, version=report['version'], digest=report['digest'])
    check(call(client, **approval).get('error'), 'Imported external changes without approval')
    accepted = call(client, **approval, trusted=True)
    check(accepted.get('changes') == [] and call(project, op='open')['files'][chapter] == outside,
          'Failed to reopen the approved external edit')
    new_parent = work/'Other projects'
    new_parent.mkdir()
    moved = call(client, op='relocate', id=pid, parent=str(new_parent), version=accepted['version'])
    check(Path(moved['folder']).parent == new_parent
          and (Path(moved['folder'])/chapter).read_bytes() == outside.encode()
          and call(client, op='status', id=pid)['pending'],
          'The working folder or pending edits were lost on relocation')
    print('Passed project folder migration, save, external review and relocation.')


def test(runtime, work):
    python = [str(runtime/'python/bin/python3'), '-E', '-s', '-B']
    script = runtime/'experiments/incremental/live.py'
    key = secrets.token_hex(32)
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    # Shadow developer tools, including the git shim that can trigger an
    # installation prompt on a fresh Mac. Record even ignored failures.
    unavailable = work/'unavailable'
    unavailable.mkdir()
    for name in ('git', 'xcrun', 'xcode-select', 'brew', 'python', 'python3'):
        tool = unavailable/name
        tool.write_text('#!/bin/sh\necho "$0" >> "$HOME/unexpected-tools"\nexit 127\n')
        tool.chmod(0o700)
    env = dict(PATH=f'{unavailable}:/Library/TeX/texbin:/usr/bin:/bin:/usr/sbin:/sbin',
               HOME=str(work), TMPDIR=str(work), LANG='en_US.UTF-8',
               TEXMFHOME=str(work/'texmf'), TEXMFVAR=str(work/'var'),
               TEXMFCONFIG=str(work/'config'), XDG_CACHE_HOME=str(work/'cache'),
               INSITUTEX_PORT=str(port), INSITUTEX_RUNTIME=key,
               INSITUTEX_ENGINES=str(runtime/'engines'), INSITUTEX_CACHE=str(work/'TeX cache'))

    def request(path, payload=None, expected=200):
        connection = HTTPConnection(HOST, port, timeout=75)
        try:
            if payload is None:
                connection.request('GET', path)
            else:
                connection.request('POST', path, json.dumps(payload).encode(), {
                    'Origin': f'http://{HOST}:{port}', 'Content-Type': 'application/json'})
            response = connection.getresponse()
            check(response.status == expected, f'{path} returned {response.status}')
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

    def check_pdf(data, word):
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

    test_workers(python, script.parent, work, env, check_pdf)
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
        for name in ('managed.js', *WORKERS):
            request('/' + name, expected=404)
        for op in ('sync', 'overleaf', 'folder', 'adopt', 'relocate'):
            request('/' + op, {'op': op}, expected=403)

        sample = request('/sample.tex').decode()
        before = render(dict(source=sample, revision=1))
        edited = dict(source=sample.replace('molecule', 'crystal', 1), revision=2)
        after = render(edited)
        check_find(after['pages'][0], 'crystal')
        check(after['sequence'] == before['sequence'] + 1 and
              after['pages'][0]['image'] != before['pages'][0]['image'] and
              any(h[0] == edited['source'].index('crystal') for h in after['pages'][0]['hits']),
              'The sample edit did not update the page and source mapping')
        check_pdf(request('/pdf', edited), 'crystal')
        print('Passed packaged sample render, text edit, Find, source mapping and PDF export.', flush=True)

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
        check_find(after['pages'][1], 'Green')
        check(after['checkpoint'] and len(after['pages']) == 2 and
              before['pages'][1]['pixels'] != after['pages'][1]['pixels'] and
              any(h[5] == 'part.tex' and h[0] == edited['source'].index('Green')
                  for h in after['pages'][1]['hits']),
              'The two-file edit did not use checkpoints and the included file mapping')
        check_pdf(request('/pdf', edited), 'Green')
        print('Passed packaged two-file checkpoint edit, Find, source mapping and PDF export.')

        main = r"""\documentclass[12pt]{article}
\usepackage{todonotes,setspace}
\doublespacing
\begin{document}
\input{appendix/a}
\input{chapters/a}
\end{document}
""".replace('\n','\r\n')
        note = r'\todo[inline,color=yellow!30]{Review units.}'
        text = '\\newpage\nAlpha words.\n\nBeta words.\n\n' + note + '\n'
        chapter = 'chapters/a.tex'
        files = {'main.tex':main, 'appendix/a.tex':'Other text.\n', chapter:text.replace('units','data')}
        project = dict(root='main.tex', active=chapter, files=files)
        payload = dict(source=text,project=project,revision=5)
        pages = render(payload)['pages']
        notes = [b for page in pages for b in page['comments']]
        start = text.index(note)
        check(len(notes)==1 and notes[0][6:]==[chapter,start,start+len(note)] and
              text[notes[0][0]:notes[0][5]]=='Review units.',
              'Missing the comment or its exact nested source range')
        heights = {h[0]:h[2] for h in pages[-1]['hits'] if h[5]==chapter}
        gap = heights[text.index('Beta')] - heights[text.index('Alpha')]
        check(abs(gap - 24*72/72.27) < .1, 'Double spacing did not reach the chapter')
        with ZipFile(BytesIO(request('/archive', payload))) as archive:
            expected = {**files, chapter:text}
            check(sorted(archive.namelist()) == sorted(expected) and
                  all(archive.read(name) == data.encode() for name,data in expected.items()),
                  'The export changed project bytes or contained extra files')
        check_pdf(request('/pdf', payload), 'Review units.')
        print('Passed nested comment mapping, double spacing, exact ZIP and PDF export.')
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
    if (work/'unexpected-tools').exists():
        raise RuntimeError('Unexpected developer tool calls: ' + (work/'unexpected-tools').read_text())
    print('Passed local-only service checks without invoking developer tools on PATH.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app', type=Path)
    app = parser.parse_args().app.resolve(strict=True)
    verify_local_editor(app)
    with tempfile.TemporaryDirectory(prefix='In Situ TeX test ') as tmp:
        test(app/'Contents/Resources/runtime', Path(tmp).resolve())
