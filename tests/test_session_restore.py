"""Synthetic HTTP integration and portable archive negative cases."""
import http.client
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import urlsplit
import zipfile

from app import Store
from wj_core import BACKUP_MANIFEST, DB_MEMBER, workspace_restore


class SessionTests(unittest.TestCase):
    def test_actual_entrypoint_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {**os.environ, 'LOCALAPPDATA': str(root / 'config')}
            cmd = [sys.executable, 'app.py', '--data-dir', str(root / 'space'), '--no-browser']
            first_cookie = None
            for _ in range(2):
                child = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                try:
                    line = child.stdout.readline()
                    self.assertIn('/_launch/', line)
                    url = urlsplit(line.strip().rsplit(' | ', 1)[1])
                    origin = f'http://{url.netloc}'
                    def req(method, path, cookie=None, body=None, **headers):
                        if cookie is not None:headers['Cookie'] = cookie
                        c = http.client.HTTPConnection(url.hostname, url.port, timeout=10)
                        try:
                            c.request(method, path, body, headers)
                            res = c.getresponse()
                            return res.status, dict(res.getheaders()), res.read()
                        finally:c.close()
                    for path in ('/','/legacy','/api/info','/api/notes','/api/note?id=1',
                                 '/api/history?id=1','/api/files','/api/file/1','/aliased.pdf',
                                 '/api/legacy','/api/profile','/api/search?q=x','/api/backup'):
                        self.assertEqual(req('GET',path,first_cookie)[0],403,path)
                    self.assertEqual(req('GET',url.path,Host='example.invalid')[0],403)
                    self.assertEqual(req('GET','/_launch/wrong')[0],403)
                    status,headers,_ = req('GET',url.path)
                    self.assertEqual(status,303)
                    self.assertEqual(headers['Location'],'/')
                    self.assertIn('HttpOnly',headers['Set-Cookie'])
                    self.assertIn('SameSite=Strict',headers['Set-Cookie'])
                    self.assertNotIn(url.path,headers['Set-Cookie'])
                    cookie = headers['Set-Cookie'].split(';')[0]
                    for path in ('/api/info','/api/legacy','/api/backup','/'):
                        status,_,payload=req('GET',path,cookie)
                        self.assertEqual(status,200,(path,payload[:500]))
                        self.assertEqual(req('GET',path,cookie,**{'Sec-Fetch-Site':'same-site'})[0],403,path)
                    self.assertEqual(req('GET','/legacy',cookie)[0], 200 if Path('assets/recovery.html').exists() else 404)
                    self.assertEqual(req('GET','/api/info',cookie,Origin='http://127.0.0.1:1')[0],403)
                    body = json.dumps({'title':'test note','body':'local only'})
                    for path in ('note','profile','assistant','export','daily-backup','legacy','upload'):
                        self.assertEqual(req('POST','/api/'+path,body=body,Origin=origin,**{'X-PTLab':'workspace'})[0],403)
                    self.assertEqual(req('POST','/api/note',cookie,body)[0],403)
                    self.assertEqual(req('POST','/api/note',cookie,body,Origin='http://127.0.0.1:1')[0],403)
                    self.assertEqual(req('POST','/api/note',cookie,body,Origin=origin)[0],200)
                    uploaded=req('POST','/api/upload?name=example.txt',cookie,b'synthetic file',Origin=origin)
                    self.assertEqual(uploaded[0],200)
                    file_path='/api/file/'+json.loads(uploaded[2])['id']
                    self.assertEqual(req('GET',file_path)[0],403)
                    self.assertEqual(req('GET',file_path,cookie,Range='bytes=0-2')[2],b'syn')
                    first_cookie = cookie
                finally:
                    child.terminate()
                    child.communicate(timeout=10)



class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.store=Store(self.root/'source')
        self.note=self.store.save_note({'title':'Synthetic','body':'before'})
        self.store.save_note({**self.note,'body':'after'})
        self.file=self.store.import_file('attachment.txt',io.BytesIO(b'example'),7)
        self.archive=self.store.daily_backup()
        with zipfile.ZipFile(self.archive) as z:
            self.original={n:z.read(n) for n in z.namelist()}

    def alter(self,members):
        bad=self.root/'invalid.zip'
        with zipfile.ZipFile(bad,'w') as z:
            for n,d in members:z.writestr(n,d)
        return bad

    def test_restore_through_cli_never_overwrites(self):
        target=self.root/'recovered'
        cmd=[sys.executable,'app.py','--restore',str(self.archive),'--data-dir',str(target)]
        subprocess.run(cmd,check=True,capture_output=True)
        recovered=Store(target)
        self.assertEqual(recovered.workspace,self.store.workspace)
        self.assertEqual(recovered.get_note(self.note['id'])['body'],'after')
        self.assertEqual(recovered.history(self.note['id'])[0]['body'],'before')
        row=recovered.file_row(self.file['id'])
        self.assertEqual(row['size'],7)
        self.assertNotEqual(subprocess.run(cmd,capture_output=True).returncode,0)
        self.assertEqual(Store(target).get_note(self.note['id'])['body'],'after')

    def test_integrity_failure_preserves_last_daily_backup(self):
        name=next(n for n in self.original if n.startswith('library/'))
        original_bytes=self.archive.read_bytes()
        (self.store.dir/name).write_bytes(b'changed')
        with self.assertRaises(ValueError):self.store.daily_backup()
        self.assertEqual(self.archive.read_bytes(),original_bytes)

    def test_invalid_db_and_attachments_do_not_publish(self):
        name=next(n for n in self.original if n.startswith('library/'))
        for changed in (DB_MEMBER,name):
            modified={**self.original,changed:b'bad'}
            target=self.root/'never-created'
            bad=self.alter(modified.items())
            with self.assertRaises(ValueError):workspace_restore(bad,target)
            self.assertFalse(target.exists())

    def test_archive_path_boundaries(self):
        for name in ('../escape','projects/../escape','projects/CON.txt',
                     'projects/x:y','/exports/escape','projects\\escape',
                     'projects/FILE', 'projects/file/child'):
            with self.subTest(name=name):
                entries=list(self.original.items())+[('projects/file',b'first'),(name,b'bad')]
                with self.assertRaises(ValueError):
                    workspace_restore(self.alter(entries),self.root/'new')

    def test_missing_member_and_legacy_unsigned_archive(self):
        for drop in (DB_MEMBER,BACKUP_MANIFEST):
            bad=self.alter((n,d) for n,d in self.original.items() if n!=drop)
            with self.assertRaises(ValueError):workspace_restore(bad,self.root/'new')
