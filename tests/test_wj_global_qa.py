import json
import threading
import unittest
from wj_global_qa import prepare,answer

class Runtime:
    MODELS={'fixture':('a'*64,'fixture')}
    INFERENCE_TIMEOUT=1
    def __init__(self, citations=None):
        self._ONE_REQUEST=threading.BoundedSemaphore(1); self.calls=[]; self.citations=citations or []
    def check_runtime(self,model): return 'a'*64
    def _local_json(self,path,payload,**kwargs):
        self.calls.append(payload)
        return {'model':'fixture','done':True,'message':{'role':'assistant','content':json.dumps({'answer':'Draft','citations':self.citations})}}

class QATests(unittest.TestCase):
    def setUp(self):
        self.rows=[dict(id='visible',revision='a'*64,title='QX',body='colour sample 42'),dict(id='hidden',revision='b'*64,title='QX',body='colour secret')]
    def prepare(self): return prepare('colour',mode='knowledge',snapshot=self.rows,scope=[('visible','a'*64)])
    def test_scope_and_citation(self):
        r=Runtime(['S1']); out=answer(self.prepare(),model='fixture',profile='light',confirmed=True,runtime=r)
        self.assertEqual(out['sources'][0]['id'],'visible'); self.assertNotIn('secret',str(r.calls)); self.assertEqual(r.calls[0]['options']['num_gpu'],0)
        self.assertEqual(r.calls[0]['keep_alive'],0); self.assertFalse(out['claims_verified'])
    def test_unknown_citation(self):
        with self.assertRaises(ValueError): answer(self.prepare(),model='fixture',profile='light',confirmed=True,runtime=Runtime(['S2']))
    def test_no_evidence_no_call(self):
        p=prepare('nothing',mode='knowledge',snapshot=self.rows,scope=[]); r=Runtime()
        self.assertEqual(answer(p,model='fixture',profile='light',confirmed=True,runtime=r)['state'],'no-matching-evidence'); self.assertEqual(r.calls,[])
    def test_general_isolated(self):
        p=prepare('hello',mode='general',snapshot=self.rows); self.assertEqual(p['sources'],[])
        r=Runtime(); answer(p,model='fixture',profile='balanced',confirmed=True,runtime=r); self.assertNotIn('secret',str(r.calls))
    def test_public_query_separate(self):
        self.assertEqual(prepare('private question',mode='technical')['state'],'public-query-approval-required')
        p=prepare('private question',mode='technical',network_allowed=True,public_query='public QX'); self.assertNotIn('private question',str(p)); self.assertFalse(p['private_context_sent'])
