from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import argparse, json, subprocess
from engine import render
ROOT=Path(__file__).resolve().parent
class Handler(BaseHTTPRequestHandler):
    def reply(self,body,kind='application/json',code=200):
        self.send_response(code); self.send_header('Content-Type',kind); self.send_header('Content-Length',str(len(body))); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        names={'/':('index.html','text/html; charset=utf-8'),'/sample.tex':('sample.tex','text/plain; charset=utf-8')}
        if self.path not in names: return self.reply(b'Not found','text/plain',404)
        name,mime=names[self.path]; self.reply((ROOT/name).read_bytes(),mime)
    def do_POST(self):
        if self.path!='/render': return self.reply(b'Not found','text/plain',404)
        if self.headers.get('Content-Type')!='application/json': return self.reply(b'Invalid content type','text/plain',415)
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<500000: raise ValueError('Request too large')
            source=json.loads(self.rfile.read(n))['source']
            if not isinstance(source,str): raise ValueError('Expected string source')
            data=render(source)
        except (ValueError,KeyError,subprocess.TimeoutExpired) as exc: data={'error':str(exc)}
        self.reply(json.dumps(data).encode())
if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('--port',type=int,default=8765); ap.add_argument('--tagged',action='store_true')
    args=ap.parse_args()
    if args.tagged:
        from tagged import render
    print(f'Open http://127.0.0.1:{args.port} (trusted local TeX only)',flush=True)
    ThreadingHTTPServer(('127.0.0.1',args.port),Handler).serve_forever()
