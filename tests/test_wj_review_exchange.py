import base64
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from wj_review_exchange import LocalExchange,GitHubExchange,report,digest,SECTIONS

REPO='fixture-owner/fixture-review'

PDF=b'%PDF-fixture'
def task(channel):
    return dict(schema='wj.review.task/1',id='a'*32,channel=channel,doi='10.1234/example',
                pdf_sha256=hashlib.sha256(PDF).hexdigest() if channel=='work-local' else None,
                template='research-review-cn/1')
def result(t):
    return json.dumps(dict(schema='wj.review.result/1',task_id=t['id'],task_sha256=digest(t),
                           sections={k:'Fixture' for k in SECTIONS})).encode()

class ExchangeTests(unittest.TestCase):
    def test_local_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            x=LocalExchange(d); t=task('work-local')
            with self.assertRaises(PermissionError): x.publish(t,PDF,confirmed=False)
            p=x.publish(t,PDF,confirmed=True)
            self.assertEqual((p/'source.pdf').read_bytes(),PDF)
            (p/'result.json').write_bytes(result(t))
            self.assertTrue(x.receive(t)['review_required'])
            with self.assertRaises(FileExistsError): x.publish(t,PDF,confirmed=True)
    def test_wrong_task(self):
        t=task('github')
        with self.assertRaises(ValueError): report(t,result(task('work-local')))
    def test_github_exchange(self):
        t=task('github'); calls=[]
        def transport(method,path,payload):
            calls.append((method,path,payload))
            if path=='/repos/'+REPO: return 200,dict(full_name=REPO,private=True)
            if method=='PUT': return 201,{}
            return 200,dict(encoding='base64',path='tasks/'+t['id']+'/result.json',content=base64.b64encode(result(t)).decode())
        x=GitHubExchange('fixture',repository=REPO,transport=transport)
        self.assertFalse(x.publish(t,confirmed=True)['work_triggered'])
        self.assertTrue(x.receive(t,confirmed=True)['review_required'])
        self.assertNotIn('source.pdf',str(calls))
    def test_explicit_destination_and_consent(self):
        calls=[]
        def transport(*args):
            calls.append(args)
            return 200,dict(full_name='other-owner/other-repo',private=True)
        for bad in (None, '', 'https://example.invalid', 'fixture-owner/..', 'a/b/c'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                GitHubExchange('fixture',repository=bad,transport=transport)
        x=GitHubExchange('fixture',repository=REPO,transport=transport)
        with self.assertRaises(PermissionError): x.publish(task('github'),confirmed=False)
        with self.assertRaises(PermissionError): x.receive(task('github'),confirmed=False)
        self.assertEqual(calls,[])
        with self.assertRaises(PermissionError): x.publish(task('github'),confirmed=True)
        self.assertEqual(calls,[('GET','/repos/'+REPO,None)])
        calls.clear()
        with self.assertRaises(PermissionError): x.receive(task('github'),confirmed=True)
        self.assertEqual(calls,[('GET','/repos/'+REPO,None)])
    def test_reject_pdf_or_public_repo(self):
        t=task('github'); x=GitHubExchange('fixture',repository=REPO,transport=lambda *args:(200,dict(full_name=REPO,private=False)))
        with self.assertRaises(PermissionError): x.publish(t,confirmed=True)
        t['pdf_sha256']='b'*64
        with self.assertRaises(ValueError): x.publish(t,confirmed=True)
