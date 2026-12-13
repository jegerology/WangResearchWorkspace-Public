import hashlib
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from wj_review_exchange import digest, SECTIONS
from wj_review_import import import_review


class Store:
    def __init__(self, root):
        self.dir=Path(root).resolve(strict=True); self.lock=threading.RLock(); self.notes={}; self.old={}
        self.db=sqlite3.connect(':memory:'); self.db.row_factory=sqlite3.Row
        self.db.execute('CREATE TABLE files(id,name,sha,size)')
    def connect(self): return self.db
    def get_note(self,key): return self.notes.get(key)
    def history(self,key): return self.old.get(key,[])
    def save_note(self,n):
        old=self.notes.get(n['id']); assert n['version']==(old['version'] if old else 0)
        if old: self.old.setdefault(n['id'],[]).append(old.copy())
        n=n|{'version':n['version']+1}; self.notes[n['id']]=n; return n


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.store=Store(self.tmp.name); self.addCleanup(self.store.db.close)
        self.task=dict(schema='wj.review.task/1',id='a'*32,channel='github',doi='10.1234/test',pdf_sha256=None,template='research-review-cn/1')
    def args(self):
        result=dict(schema='wj.review.result/1',task_id=self.task['id'],task_sha256=digest(self.task),sections={k:'42 µM <script>' for k in SECTIONS})
        return dict(task=self.task,result=json.dumps(result),title='精读',category='文献',file_id='',confirmed=True)
    def run_import(self,**kw):
        return import_review(self.store,self.args()|kw,asset_path=lambda root,sha,name:root/sha)
    def test_first_and_repeat_preserve_edits(self):
        a=self.run_import(); self.assertEqual(a['state'],'created')
        key=a['note_id']; n=self.store.notes[key]
        self.assertIn('待核验',n['status']); self.assertIn('42 µM',n['body']); self.assertIn('\\<script\\>',n['body'])
        self.store.save_note(n|{'body':'my edit','source':'my source'})
        self.assertEqual(self.run_import()['version'],2)
        self.assertEqual(self.store.notes[key]['body'],'my edit')
    def test_changed_report_rejected(self):
        self.run_import(); raw=self.args()['result'].replace('42','43')
        with self.assertRaises(ValueError): self.run_import(result=raw)
    def test_reject_wrong_task_and_no_consent(self):
        with self.assertRaises(ValueError): self.run_import(result=self.args()['result'].replace('a'*32,'b'*32))
        with self.assertRaises(PermissionError): self.run_import(confirmed=False)
        self.assertEqual(self.store.notes,{})
    def test_local_requires_exact_pdf(self):
        pdf=b'%PDF-fixture'; sha=hashlib.sha256(pdf).hexdigest()
        self.task.update(channel='work-local',pdf_sha256=sha)
        with self.assertRaises(ValueError): self.run_import(file_id='missing')
        p=self.store.dir/sha; p.write_bytes(pdf)
        self.store.db.execute('INSERT INTO files VALUES (?,?,?,?)',('pdf','paper.pdf',sha,len(pdf)))
        self.store.db.commit(); p.write_bytes(b'%PDF-changed')
        with self.assertRaises(ValueError): self.run_import(file_id='pdf')
        p.write_bytes(pdf); out=self.run_import(file_id='pdf')
        self.assertEqual(self.store.notes[out['note_id']]['file_id'],'pdf')
    def test_doi_only_no_false_pdf_link(self):
        with self.assertRaises(ValueError): self.run_import(file_id='pdf')
