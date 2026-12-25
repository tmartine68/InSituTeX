"""The Mac launcher chooses the toolchain before serving any documents."""
from http.client import HTTPResponse
from io import BytesIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import bridge
import live


KEY = '01abcdef' * 8
HOST = '127.0.0.1:18768'


def request(path='/', *, post=False, host=HOST, origin='http://'+HOST):
    """Use the real HTTP parser without starting another listening service."""
    body = b'{"source":"Example."}' if post else b''
    raw = (f'{"POST" if post else "GET"} {path} HTTP/1.1\r\n'
           f'Host: {host}\r\nOrigin: {origin}\r\nConnection: close\r\n'
           f'X-InSituTeX-Runtime: {"0"*64}\r\n'
           f'Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n')
    output = BytesIO()
    sock = SimpleNamespace(makefile=lambda *_: BytesIO(raw.encode()+body),sendall=output.write)
    with patch.object(live.Handler,'log_message'):
        live.Handler(sock,('127.0.0.1',1234),SimpleNamespace(server_port=18768))
    with HTTPResponse(SimpleNamespace(makefile=lambda *_:BytesIO(output.getvalue()))) as response:
        response.begin()
        return response.status, response.headers, response.read()


class RuntimeTests(unittest.TestCase):
    def test_launcher_values(self):
        with patch.dict(os.environ,clear=True):
            self.assertEqual(live.editor_port(),8768)
            self.assertIsNone(bridge.runtime_fingerprint())
            os.environ.update(INSITUTEX_PORT='18768',INSITUTEX_RUNTIME=KEY)
            self.assertEqual(live.editor_port(),18768)
            self.assertEqual(bridge.runtime_fingerprint(),KEY)
            for value in ('0','-1','65536','8768.5','127.0.0.1:8768',''):
                os.environ['INSITUTEX_PORT'] = value
                with self.assertRaises(ValueError):
                    live.editor_port()
            for value in ('../other',KEY.upper(),KEY[:-1],KEY+'\n',''):
                os.environ['INSITUTEX_RUNTIME'] = value
                with self.assertRaises(ValueError):
                    bridge.runtime_fingerprint()
            for name in ('INSITUTEX_ENGINES','INSITUTEX_CACHE'):
                self.assertIsNone(bridge.launcher_path(name))
                for value in ('', '.', '../other', 'relative/path'):
                    os.environ[name] = value
                    with self.assertRaises(ValueError):
                        bridge.launcher_path(name)

    def test_distinct_cache_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)/'Tool Folder'/'cache'
            with patch.object(bridge,'RUNTIME',None), patch.object(bridge,'CACHE_ROOT',None):
                self.assertEqual(bridge.format_cache(base,'clean'),str(base))
            with patch.object(bridge,'RUNTIME',None), patch.object(bridge,'CACHE_ROOT',base):
                self.assertEqual(bridge.format_cache(base,'clean'),str(base/'clean'))
            with patch.object(bridge,'RUNTIME',KEY):
                self.assertEqual(bridge.format_cache(base),str(base/KEY))
                for worker in ('clean','tagged'):
                    folder = Path(bridge.format_cache(base,worker))
                    self.assertEqual(folder,base/KEY/worker)
                    self.assertTrue(folder.is_dir())
            with patch.object(bridge,'RUNTIME','f'*64):
                self.assertNotEqual(bridge.format_cache(base),str(base/KEY))

    def test_relocated_desktop_paths(self):
        # Read the environment at module import, like a fresh desktop server.
        # Neither the launch directory nor the binaries should host user data.
        with tempfile.TemporaryDirectory(prefix='In Situ TeX ') as tmp:
            engines = Path(tmp)/'App Helpers'
            cache = Path(tmp)/'User Cache'
            env = dict(os.environ,INSITUTEX_ENGINES=str(engines),INSITUTEX_CACHE=str(cache),
                       INSITUTEX_RUNTIME=KEY)
            command = """
import checkpoint, live
print(live.BUILD / 'browser')
print(checkpoint.ENGINE)
print(live.format_cache(live.CACHE))
for worker in ('clean','tagged'):
    print(checkpoint.format_cache(checkpoint.CACHE,worker))
"""
            lines = subprocess.check_output([sys.executable,'-EB','-c',command],
                                            cwd=live.HERE,env=env,text=True).splitlines()
            expected = [engines/'tagged-txp/build/browser',engines/'project-txp/build/texpresso-xetex',
                        cache/'tagged'/KEY,cache/'project'/KEY/'clean',cache/'project'/KEY/'tagged']
            self.assertEqual(list(map(Path,lines)),expected)
            self.assertTrue(all(folder.is_dir() for folder in expected[2:]))
            self.assertFalse(engines.exists())
            engine = live.Live()
            engine.dir = Path(tmp)
            with patch.object(engine,'send') as send:
                engine.change(1,0,'a')
                send.assert_called_once_with('change',str(Path(tmp)/'paper.tex'),1,0,'a')

    def test_readiness_only_uses_launcher_key(self):
        header, busy = 'X-InSituTeX-Runtime', 'X-InSituTeX-Busy'
        with patch.object(live,'RUNTIME',None):
            self.assertNotIn(header,request()[1])
        with patch.object(live,'RUNTIME',KEY):
            code, headers, html = request()
            self.assertEqual(code,200)
            self.assertIn(b'In Situ TeX',html)
            self.assertEqual(headers[header],KEY)
            self.assertNotIn(busy,headers)
            with live.lock:
                self.assertEqual(request()[1][busy],'1')
                script = request('/live.js')[1]
                self.assertNotIn(busy,script)
                self.assertNotIn(header,script)

    def test_custom_port_origin_and_export_lock(self):
        locked = []
        def export(source):
            locked.append(live.lock.locked())
            return b'%PDF'
        with patch.object(live,'export_pdf',export):
            self.assertEqual(request('/pdf',post=True,origin='http://127.0.0.1:8768')[0],403)
            self.assertEqual(request('/pdf',post=True,host='127.0.0.1:8768')[0],403)
            self.assertEqual(request('/settings',post=True)[0],403)
            self.assertEqual(request('/pdf',post=True)[2],b'%PDF')
        self.assertEqual(locked,[True])
        self.assertFalse(live.lock.locked())

    def test_export_uses_launcher_search_path(self):
        with tempfile.TemporaryDirectory(prefix='TeX tools ') as tmp:
            exe = Path(tmp)/'xelatex'
            exe.write_text('#!/bin/sh\nprintf selected > paper.pdf\n')
            exe.chmod(0o700)
            with patch.dict(os.environ,PATH=tmp):
                self.assertEqual(live.export_pdf('Example.'),b'selected')
