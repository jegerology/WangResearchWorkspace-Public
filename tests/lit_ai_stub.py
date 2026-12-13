"""Isolated synthetic Ollama contract stub. Test code only, not a model."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from time import sleep

from wj_lit_ai import MODELS


class StubHandler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass

    def answer(self,value,code=200,headers=None):
        raw=json.dumps(value,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(raw)))
        for k,v in (headers or {}).items():self.send_header(k,v)
        self.end_headers()
        try:self.wfile.write(raw)
        except (OSError,BrokenPipeError):pass

    def do_GET(self):
        s=self.server;s.requests.append((self.path,None))
        if self.path=='/api/status':
            if s.delay: sleep(s.delay)
            if s.status_missing:self.answer({},404);return
            if s.redirect:
                self.answer({},302,{'Location':'http://example.invalid/never-follow'});return
            self.answer({'cloud':{'disabled':s.cloud_off,'source':'env' if s.cloud_off else 'none'}})
        elif self.path=='/api/tags':
            rows=[]
            for k,(digest,_) in MODELS.items():
                rows.append({'name':k,'model':k,'digest':digest if not s.bad_digest else 'bad',
                             **({'remote_model':'fixture-remote'} if s.remote else {})})
            self.answer({'models':rows if not s.absent else []})
        else:self.answer({'error':'unexpected synthetic route'},404)

    def do_POST(self):
        s=self.server;n=int(self.headers.get('Content-Length',0))
        data=json.loads(self.rfile.read(n));s.requests.append((self.path,data))
        if self.path!='/api/chat':self.answer({},404);return
        if s.too_big:self.answer({'fixture':'x'*110000});return
        msg={'role':'assistant','content':'合成桩回复，不是真模型推理。'}
        if s.tools:msg['tool_calls']=[{}]
        self.answer({'model':data['model'],'done':True,
                     'done_reason':'length' if s.truncate else 'stop','message':msg})


def open_stub():
    s=ThreadingHTTPServer(('127.0.0.1',11434),StubHandler)
    s.requests=[]
    s.cloud_off=True;s.status_missing=False;s.bad_digest=False;s.remote=False;s.absent=False;s.redirect=False
    s.too_big=False;s.tools=False;s.truncate=False;s.delay=0
    return s


if __name__=='__main__':
    with open_stub() as s:
        print('Synthetic Ollama test stub ready',flush=True)
        s.serve_forever()
