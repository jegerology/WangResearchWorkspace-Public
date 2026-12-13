"""PDF selection + local-only adapter integration; always uses synthetic Ollama stub."""
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from http.client import HTTPConnection
from contextlib import closing
from threading import Thread
from time import monotonic
import io
import json
import unittest

from app import Store, WorkspaceServer, Conflict
from lit_ai_stub import open_stub
from lit_fixture import sample_pdf
from wj_literature import new_article
from wj_lit_ai import KEY, MODELS, _local_json, LocalModelUnavailable

MODEL=next(iter(MODELS))


class LocalReadingModelTest(unittest.TestCase):
    def setUp(self):
        td=TemporaryDirectory();self.addCleanup(td.cleanup)
        self.store=Store(Path(td.name)/'本机选区验证')
        self.app=WorkspaceServer(0,self.store)
        self.stub=open_stub()
        for server in (self.app,self.stub):
            thread=Thread(target=server.serve_forever,daemon=True);thread.start()
            self.addCleanup(self.stop,server,thread)
        r=self.call('GET','/_launch/'+self.app.launch_key,cookie=False)
        self.cookie=r[1]['Set-Cookie'].split(';',1)[0]
        source=sample_pdf([['Read this illustrative active site sentence only.',
                            'PRIVATE-WHOLE-PAGE-SENTINEL'],['Other physical page.']])
        f=self.store.import_file('synthetic.pdf',io.BytesIO(source),len(source),index_text=False)
        self.i=new_article(self.store,{'file_id':f['id']},Conflict)['id']
        p=self.call('GET','/api/lit/page?id='+self.i+'&page=1')[2]
        phrase='active site sentence'
        n=p['body'].index(phrase)
        self.selection={'operation':'translate','article_id':self.i,'page':1,'start':n,'end':n+len(phrase),
                        'quote':phrase,'text_hash':p['text_hash'],'confirmed_local':True}

    def stop(self,server,thread):
        server.shutdown();thread.join(3);server.server_close()

    def call(self,method,path,args=None,cookie=True,origin=None):
        h={}
        if cookie:h['Cookie']=self.cookie
        if method=='POST':h.update(Origin=origin or self.app.origin,**{'Content-Type':'application/json'})
        d=None if args is None else json.dumps(args).encode()
        with closing(HTTPConnection('127.0.0.1',self.app.server_port,timeout=15)) as c:
            c.request(method,path,d,h);r=c.getresponse();body=r.read()
            return r.status,dict(r.getheaders()),json.loads(body) if body else None

    def enable(self,**extra):
        return self.call('POST','/api/lit/ai/config',{'enabled':True,'model':MODEL,'confirmed_local':True,**extra})

    def test_off_by_default_no_runtime_connection_and_session_guards(self):
        self.assertEqual(self.call('GET','/api/lit/ai/status',cookie=False)[0],403)
        status=self.call('GET','/api/lit/ai/status')[2]
        self.assertFalse(status['enabled']);self.assertIsNone(status['model'])
        self.assertEqual(set(x['name'] for x in status['choices']),set(MODELS))
        self.assertEqual(self.call('POST','/api/lit/ai/draft',self.selection)[0],503)
        self.assertEqual(self.call('POST','/api/lit/ai/config',{'enabled':False},origin='http://example.invalid')[0],403)
        self.assertEqual(self.enable(confirmed_local=False)[0],400)
        self.assertEqual(self.enable(model='qwen3:1.7b-cloud')[0],400)
        self.assertEqual(self.enable(endpoint='https://example.invalid')[0],400)
        self.assertEqual(self.stub.requests,[])

    def test_runtime_policy_fails_closed_on_cloud_alias_and_redirect(self):
        for attr,val in [('cloud_off',False),('bad_digest',True),('absent',True),('remote',True),('redirect',True),('status_missing',True)]:
            with self.subTest(attr=attr):
                before=getattr(self.stub,attr);setattr(self.stub,attr,val)
                fail=self.enable();self.assertEqual(fail[0],503)
                if attr=='status_missing':self.assertIn('不会降级',fail[2]['error'])
                self.assertFalse(self.call('GET','/api/lit/ai/status')[2]['enabled'])
                setattr(self.stub,attr,before)
        self.assertFalse(any(p=='/api/chat' for p,_ in self.stub.requests))
        self.assertEqual(self.enable()[0],200)
        self.stub.cloud_off=False # re-checked at each individual excerpt
        self.assertEqual(self.call('POST','/api/lit/ai/draft',self.selection)[0],503)
        self.assertFalse(any(p=='/api/chat' for p,_ in self.stub.requests))

    def test_exact_excerpt_no_tools_or_storage_and_dual_modes(self):
        with patch.dict('os.environ',{'HTTP_PROXY':'http://example.invalid:1000','ALL_PROXY':'http://example.invalid:1000'}):
            self.assertEqual(self.enable()[0],200)
            bads=[{'confirmed_local':False},{'quote':'other text'},{'text_hash':'wrong'},
                  {'page':2},{'file':'other'}, {'operation':'browse'}, {'start':False},
                  {'end':self.selection['start']+1001}]
            for x in bads:
                with self.subTest(x=x):self.assertIn(self.call('POST','/api/lit/ai/draft',{**self.selection,**x})[0],(400,409))
            self.assertFalse(any(p=='/api/chat' for p,_ in self.stub.requests))
            for op in ('translate','explain'):
                r=self.call('POST','/api/lit/ai/draft',{**self.selection,'operation':op})
                self.assertEqual(r[0],200,r)
                self.assertEqual(r[2]['mode'],op)
                self.assertFalse(r[2]['saved'])
                self.assertEqual(r[2]['anchor']['page'],1)
                self.assertEqual(r[2]['anchor']['text_hash'],self.selection['text_hash'])
                self.assertEqual(r[2]['model_digest'],MODELS[MODEL][0])
        for _,req in [x for x in self.stub.requests if x[0]=='/api/chat']:
            self.assertEqual({m['role'] for m in req['messages']},{'system','user'})
            self.assertNotIn('tools',req)
            self.assertFalse(req['think'])
            user=json.loads(req['messages'][1]['content'])
            self.assertEqual(user['excerpt'],self.selection['quote'])
            self.assertEqual(set(user),{'operation','excerpt'})
            self.assertNotIn('PRIVATE-WHOLE-PAGE-SENTINEL',json.dumps(req))
        with self.store.connect() as c:
            self.assertEqual(c.execute('SELECT digest FROM literature').fetchone()[0],'')
            self.assertEqual(c.execute('SELECT count(*) FROM literature_marks').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT value FROM meta WHERE key=?',(KEY,)).fetchone()[0],MODEL)
        n=len(self.stub.requests)
        self.assertEqual(self.call('POST','/api/lit/ai/config',{'enabled':False})[0],200)
        self.assertEqual(self.call('POST','/api/lit/ai/draft',self.selection)[0],503)
        self.assertEqual(len(self.stub.requests),n)

    def test_bounded_reply_no_tools_timeout_and_truncation(self):
        self.assertEqual(self.enable()[0],200)
        self.stub.tools=True
        self.assertEqual(self.call('POST','/api/lit/ai/draft',self.selection)[0],503)
        self.stub.tools=False;self.stub.too_big=True
        self.assertEqual(self.call('POST','/api/lit/ai/draft',self.selection)[0],503)
        self.stub.too_big=False;self.stub.truncate=True
        self.assertTrue(self.call('POST','/api/lit/ai/draft',self.selection)[2]['truncated'])
        self.stub.delay=.6;t=monotonic()
        with self.assertRaises(LocalModelUnavailable):_local_json('/api/status',timeout=.10,max_bytes=2000)
        self.assertLess(monotonic()-t,.55)


if __name__=='__main__':unittest.main()
