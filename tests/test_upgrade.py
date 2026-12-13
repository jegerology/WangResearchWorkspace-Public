"""Schema/backup failures and exact N-1/candidate application entry points.

Fixtures are synthetic; never select a real workspace.
"""
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from threading import Thread
from queue import Queue
import struct
import zlib
from io import BytesIO
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import unittest

from app import Store
from lit_fixture import sample_pdf
from tooling.n1_fixture import stage_previous, no_seed, isolated_env
from wj_core import DB_MEMBER, file_sha, workspace_restore
from wj_upgrade import CURRENT_SCHEMA, FENCE, preflight

SOURCE=Path(__file__).resolve().parents[1]
def synthetic_png():
    def chunk(kind, payload):
        raw=kind+payload
        return struct.pack(">I",len(payload))+raw+struct.pack(">I",zlib.crc32(raw)&0xffffffff)
    return (b"\x89PNG\r\n\x1a\n"+
            chunk(b"IHDR",struct.pack(">IIBBBBB",2,1,8,2,0,0,0))+
            chunk(b"IDAT",zlib.compress(bytes([0,20,40,60,80,100,120])))+
            chunk(b"IEND",b""))

PNG=synthetic_png()


def assert_pixels(case, raw):
    from PIL import Image
    with Image.open(BytesIO(raw)) as image:
        image.load()
        case.assertEqual((image.mode,image.size),("RGB",(2,1)))
        case.assertEqual(list(image.getdata()),[(20,40,60),(80,100,120)])


def old_epoch(store):
    with store.connect() as c:
        c.execute('DROP TRIGGER '+FENCE)
        c.execute('PRAGMA user_version=0')


def submit(port,path,obj=None,cookie=None,*,body=None,media='application/json'):
    headers={}
    if cookie:headers['Cookie']=cookie
    method='GET' if obj is None and body is None else 'POST'
    if method=='POST':
        headers.update(Origin=f'http://127.0.0.1:{port}',**{'Content-Type':media})
        if obj is not None:body=json.dumps(obj).encode('utf-8')
    with closing(HTTPConnection('127.0.0.1',port,timeout=20)) as c:
        c.request(method,path,body,headers);r=c.getresponse();raw=r.read()
        if raw and r.getheader('Content-Type','').startswith('application/json'):raw=json.loads(raw)
        return r.status,dict(r.getheaders()),raw


class UpgradeGuards(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.parent=Path(self.temp.name);self.root=self.parent/'synthetic workspace'
        self.store=Store(self.root)
        self.store.write_legacy({'rev':0,'data':{'schema':8,'records':[{'title':'synthetic','id':'WJ-synthetic'}],'tasks':[]}})
        self.media=self.store.import_file('synthetic.png',BytesIO(PNG),len(PNG))

    def test_two_interrupted_attempts_roll_back_and_retain_verified_snapshots(self):
        old_epoch(self.store)
        version_before=preflight(self.store.db);data_before=self.store.legacy();sha_before=file_sha(self.store.db)
        import wj_upgrade
        real=wj_upgrade.install_fence
        def fault(c):
            real(c)  # the trigger and epoch both already ran within the transaction
            raise RuntimeError('synthetic interruption at commit boundary')
        for i in range(2):
            with patch('wj_upgrade.install_fence',fault),self.assertRaisesRegex(RuntimeError,'synthetic interruption'):
                Store(self.root)
            self.assertEqual(preflight(self.store.db),version_before)
            self.assertEqual(self.store.legacy(),data_before)
            self.assertEqual(file_sha(self.store.db),sha_before)
            snaps=sorted(self.root.glob('backups/Before_schema_0_to_1_*.zip'))
            self.assertEqual(len(snaps),i+1)
            restored=workspace_restore(snaps[-1],self.parent/f'rollback {i}')
            self.assertEqual(preflight(restored/DB_MEMBER),0)
            with closing(sqlite3.connect(restored/DB_MEMBER)) as c:
                self.assertEqual(json.loads(c.execute('SELECT payload FROM legacy').fetchone()[0]),data_before['data'])
            with self.assertRaises(FileExistsError):workspace_restore(snaps[-1],self.root)
        s=Store(self.root)
        self.assertEqual(preflight(s.db),CURRENT_SCHEMA)
        self.assertIsNotNone(s.upgrade_backup)
        self.assertEqual(s.legacy(),data_before)
        self.assertEqual(s.write_legacy(data_before),{'rev':2}) # current writer still works
        self.assertIsNone(Store(self.root).upgrade_backup)

    def test_corrupt_asset_and_future_schema_fail_before_migration(self):
        old_epoch(self.store)
        row=self.store.file_row(self.media['id'])
        path=self.root/'library'/'images'/row['sha'];path.write_bytes(PNG+b'!')
        with self.assertRaisesRegex(ValueError,'原件缺失或损坏'):Store(self.root)
        self.assertEqual(preflight(self.store.db),0)
        self.assertEqual(list(self.root.glob('backups/Before_schema_*')),[])
        with self.store.connect() as c:c.execute('PRAGMA user_version=777')
        meta=file_sha(self.root/'settings'/'workspace.json');db=file_sha(self.store.db)
        with self.assertRaisesRegex(ValueError,'777'):Store(self.root)
        self.assertEqual(file_sha(self.store.db),db)
        self.assertEqual(file_sha(self.root/'settings'/'workspace.json'),meta)


class ExactPortableUpgrade(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('WJ_PREVIOUS_DIR'),'exact previous application checkout not supplied')
    def test_real_sibling_app_entry_points_preserve_workspace_and_rollback(self):
        previous=Path(os.environ['WJ_PREVIOUS_DIR']).resolve()
        # Only application source/assets go into the sibling program directories.
        with TemporaryDirectory(prefix='WJ upgrade 测试 ') as t:
            area=Path(t);apps=area/'programs';apps.mkdir()
            old=apps/'Wang N-1';candidate=apps/'Wang candidate'
            stage_previous(previous,old)
            candidate.mkdir()
            for source in SOURCE.glob('*.py'):shutil.copy2(source,candidate/source.name)
            (candidate/'tooling').mkdir()
            shutil.copy2(SOURCE/'tooling'/'windows_member.py',candidate/'tooling'/'windows_member.py')
            shutil.copytree(SOURCE/'assets',candidate/'assets')
            no_seed(candidate)
            data=area/'external workspace'
            env=isolated_env(area)
            def args(app,target):
                return [sys.executable,str(app/'app.py'),'--no-browser','--data-dir',str(target)]
            from contextlib import contextmanager
            @contextmanager
            def live(app,target):
                no_seed(app)
                p=subprocess.Popen(args(app,target),cwd=app,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                    text=True,encoding='utf-8',errors='replace')
                output=Queue()
                def read_lines():
                    for line in p.stdout:output.put(line)
                    output.put(None)
                thread=Thread(target=read_lines,daemon=True);thread.start()
                try:
                    messages=[]
                    for _ in range(30):
                        line=output.get(timeout=25)
                        if line is None:raise AssertionError('startup failed: '+' '.join(messages))
                        messages.append(line)
                        got=re.search(r'http://127\.0\.0\.1:(\d+)(/_launch/[\w-]+)',line)
                        if got:break
                    else:raise AssertionError('missing startup address')
                    port=int(got[1]);status,headers,_=submit(port,got[2])
                    self.assertEqual(status,303)
                    cookie=headers['Set-Cookie'].split(';')[0]
                    def request(path,obj=None,**kwargs):
                        status,_,result=submit(port,path,obj,cookie,**kwargs)
                        self.assertEqual(status,200,result);return result
                    yield request
                finally:
                    if p.poll() is None:p.terminate()
                    try:p.wait(12)
                    except subprocess.TimeoutExpired:p.kill();p.wait(10)
                    thread.join(5);p.stdout.close()
            pdf=sample_pdf()
            with live(old,data) as app:
                a=app('/api/recovery',{'action':'save','rev':0,'kind':'records','id':'','values':{
                    'title':'SYNTHETIC ELN','date':'2026-12-11','method':'SYNTHETIC PROCEDURE'}})
                record=a['tables']['records'][0]
                f=app('/api/lit/upload?name=fixture.pdf',body=pdf,media='application/pdf')
                article=app('/api/lit/catalog',{'action':'add','file_id':f['id'],'title':'SYNTHETIC reader'})['id']
                original_page=app('/api/lit/page?id='+article+'&page=1')
                start=original_page['body'].index('active site')
                mark=app('/api/lit/mark',{'action':'add','article_id':article,'page':1,'start':start,'end':start+11,
                    'quote':'active site','text_hash':original_page['text_hash'],'note':'SYNTHETIC ANNOTATION'})['id']
                media=app('/api/upload?name=fixture.png',body=PNG,media='application/octet-stream')['id']
                wid=app('/api/info')['workspaceId']
            self.assertEqual(preflight(data/DB_MEMBER),0)
            def evidence(app, expected_record=record):
                self.assertEqual(app('/api/recovery')['tables']['records'][0],expected_record)
                page=app('/api/lit/page?id='+article+'&page=1')
                self.assertEqual(page['text_hash'],original_page['text_hash'])
                self.assertEqual(page['marks'][0]['id'],mark)
                self.assertEqual(page['marks'][0]['note'],'SYNTHETIC ANNOTATION')
                self.assertEqual(app('/api/lit/original?id='+article),pdf)
                restored_png=app('/api/file/'+media+'?download=1')
                self.assertEqual(restored_png,PNG)
                assert_pixels(self,restored_png)
                self.assertEqual(app('/api/info')['workspaceId'],wid)
            with live(candidate,data) as app:
                evidence(app)
                self.assertEqual(app('/api/info')['workspaceSchema'],1)
                app('/api/recovery',{'action':'save','rev':1,'kind':'records','id':record['id'],'values':{'method':'POST UPGRADE EDIT'}})
                current=app('/api/recovery')['tables']['records'][0]
            z,=list(data.glob('backups/Before_schema_0_to_1_*.zip'))
            self.assertEqual(preflight(data/DB_MEMBER),1)
            with live(candidate,data) as app:evidence(app,current)
            self.assertEqual(len(list(data.glob('backups/Before_schema_0_to_1_*.zip'))),1)
            no_seed(old)
            old_attempt=subprocess.run(args(old,data),cwd=old,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                encoding='utf-8',errors='replace',timeout=25)
            self.assertNotEqual(old_attempt.returncode,0)
            self.assertIn('restore a verified pre-upgrade backup into a new directory',old_attempt.stdout)
            self.assertNotIn('/_launch/',old_attempt.stdout)
            with live(candidate,data) as app:evidence(app,current)
            rollback=area/'independent rollback copy'
            restored=subprocess.run([sys.executable,str(candidate/'app.py'),'--restore',str(z),'--data-dir',str(rollback)],
                cwd=candidate,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                encoding='utf-8',errors='replace',timeout=35)
            self.assertEqual(restored.returncode,0,restored.stdout)
            self.assertEqual(preflight(rollback/DB_MEMBER),0)
            with live(old,rollback) as app:
                evidence(app)
                self.assertEqual(Path(app('/api/info')['dir']).resolve(),rollback.resolve())
            with live(candidate,data) as app:evidence(app,current)
            self.assertTrue((old/'app.py').is_file() and (candidate/'app.py').is_file())
            print('Exact N-1/candidate sibling application source entry points: external workspace, PDF ELN media, incompatible previous writer refused, verified independent rollback and candidate reopen PASS.',flush=True)
