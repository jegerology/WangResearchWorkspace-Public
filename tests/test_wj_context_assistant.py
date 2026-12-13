import json
import threading
import unittest
from wj_context_assistant import local_draft,dilution,public_search

class Runtime:
    MODELS={'fixture':('a'*64,'fixture')}; INFERENCE_TIMEOUT=1
    def __init__(self,text='42 µM'):
        self._ONE_REQUEST=threading.BoundedSemaphore(1); self.text=text; self.payload=None
    def check_runtime(self,model): return 'a'*64
    def _local_json(self,path,payload,**kw):
        self.payload=payload
        return {'model':'fixture','done':True,'message':{'role':'assistant','content':json.dumps({'text':self.text})}}

class Tests(unittest.TestCase):
    def args(self): return dict(operation='polish',question='polish',selection='42 µM',model='fixture',profile='light',gpu_allowed=False,confirmed=True)
    def test_local_draft(self):
        r=Runtime(); x=local_draft(self.args(),runtime=r)
        self.assertFalse(x['numeric_change_warning']); self.assertFalse(x['saved']); self.assertEqual(r.payload['options']['num_gpu'],0)
        self.assertTrue(local_draft(self.args(),runtime=Runtime('43 µM'))['numeric_change_warning'])
    def test_consent_and_scope(self):
        r=Runtime()
        with self.assertRaises(PermissionError): local_draft(self.args()|{'confirmed':False},runtime=r)
        with self.assertRaises(PermissionError): local_draft(self.args()|{'url':'external'},runtime=r)
        self.assertIsNone(r.payload)
    def test_busy(self):
        r=Runtime(); r._ONE_REQUEST.acquire(); self.assertEqual(local_draft(self.args(),runtime=r)['state'],'busy')
    def test_calculator_delegate(self):
        v={'stock':{'value':'1','unit':'mol/L'}}
        out=dilution({'inputs':v,'confirmed':True},calculator=lambda x: {'echo':x})
        self.assertEqual(out['results']['echo'],v); self.assertFalse(out['saved'])
    def test_public_search(self):
        calls=[]
        def fetch(path):
            calls.append(path); return json.dumps({'status':'ok','message':{'items':[{'DOI':'10.1234/A','title':['Paper'],'container-title':['Journal']},{'DOI':'10.1234/a','title':['Duplicate']}]}}).encode()
        out=public_search({'public_query':'clock & paper','confirmed':True},transport=fetch)
        self.assertEqual(len(out['items']),1); self.assertIn('clock+%26+paper',calls[0]); self.assertFalse(out['full_text_verified'])
        with self.assertRaises(PermissionError): public_search({'public_query':'clock','selection':'private','confirmed':True},transport=fetch)
        with self.assertRaises(PermissionError): public_search({'public_query':'clock','confirmed':False},transport=fetch)
        self.assertEqual(len(calls),1)
