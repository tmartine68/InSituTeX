import json, threading, unittest, urllib.request
from http.server import ThreadingHTTPServer
from server import Handler
from pathlib import Path
class HTTPTest(unittest.TestCase):
    def test_api(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler); th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
        try:
            url=f'http://127.0.0.1:{server.server_port}'; html=urllib.request.urlopen(url).read(); self.assertIn(b'PageTeX',html)
            s=urllib.request.urlopen(url+'/sample.tex').read().decode(); i=s.index('molecule'); s=s[:i]+'small '+s[i:]; req=urllib.request.Request(url+'/render',data=json.dumps({'source':s}).encode(),headers={'Content-Type':'application/json'}); result=json.load(urllib.request.urlopen(req)); self.assertNotIn('error',result); self.assertTrue(any(g['offset']==i for p in result['pages'] for g in p['glyphs'])); self.assertTrue(result['pages'][0]['image'].startswith('data:image/png;base64,'))
        finally:server.shutdown(); server.server_close(); th.join()
if __name__=='__main__':unittest.main()
