"""Authenticated agenda exercise against real Store and existing task writer."""
import contextlib
import http.client
import json
import tempfile
import threading
import unittest
from urllib.parse import urlencode

from app import Store, WorkspaceServer, workspace_restore
from pathlib import Path
from wj_agenda import history, snapshot
from wj_recovery import blank


class AgendaHTTPTests(unittest.TestCase):
    def test_single_task_store_scoped_read_and_safe_completion(self):
        with tempfile.TemporaryDirectory() as td:
            store=Store(td)
            state=blank()
            state['projects']=[{'id':'p1','name':'Assay'},{'id':'p2','name':'Unrelated'}]
            state['tasks']=[{'id':'t2','project':'p2','title':'Other project item',
                             'date':'2027-01-24','status':'待办','note':'private unrelated'}]
            store.write_legacy({'rev':0,'data':state})
            with WorkspaceServer(0,store) as server:
                worker=threading.Thread(target=server.serve_forever,daemon=True)
                worker.start()
                try:
                    headers={'Origin':server.origin,'Cookie':f'{server.cookie_name}={server.session_key}',
                             'Content-Type':'application/json'}
                    def call(method,path,payload=None,authorized=True):
                        with contextlib.closing(http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=4)) as c:
                            c.request(method,path,json.dumps(payload) if payload is not None else None,
                                      headers if authorized else {})
                            r=c.getresponse()
                            return r.status,json.loads(r.read())
                    query='?'+urlencode(dict(start='2027-01-24',end='2027-01-24',scope='project',project_id='p1'))
                    self.assertEqual(call('GET','/api/agenda'+query,authorized=False)[0],403)
                    status,agenda=call('GET','/api/agenda'+query)
                    self.assertEqual(status,200)
                    self.assertEqual(agenda['items'],[])
                    command=dict(action='save',kind='tasks',id='',rev=agenda['rev'],
                                 values=dict(title='Sample revision',project='p1',date='2027-01-24',
                                             start='08:30',end='09:00',status='待办',
                                             resource='confidential resource',note='confidential note'))
                    self.assertEqual(call('POST','/api/recovery',command)[0],200)
                    self.assertEqual(call('POST','/api/recovery',command)[0],409)
                    status,agenda=call('GET','/api/agenda'+query)
                    self.assertEqual(status,200)
                    self.assertEqual(len(agenda['items']),1)
                    item=agenda['items'][0]
                    self.assertEqual(item['title'],'Sample revision')
                    for reserved in ('note','resource','Other project item','confidential'):
                        self.assertNotIn(reserved,str(agenda))
                    cmd=dict(action='save',kind='tasks',id=item['id'],rev=agenda['rev'],values={'status':'已完成'})
                    self.assertEqual(call('POST','/api/recovery',cmd)[0],200)
                    status,updated=call('GET','/api/agenda'+query)
                    self.assertEqual(status,200)
                    self.assertEqual(updated['items'][0]['status'],'已完成')
                    self.assertNotEqual(agenda['digest'],updated['digest'])
                    self.assertEqual(call('GET','/api/project-export/catalog?project_id=p1')[0],200)
                finally:
                    server.shutdown()
                    worker.join(4)
            by_id={x['id']:x for x in Store(td).legacy()['data']['tasks']}
            self.assertEqual(by_id[item['id']]['note'],'confidential note')
            self.assertEqual(by_id[item['id']]['status'],'已完成')
            self.assertEqual(by_id['t2']['title'],'Other project item')

    def test_local_history_survives_archive_restart_and_backup_restore(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            store=Store(root/'original')
            state=blank()
            state['projects']=[{'id':'p1','name':'Previous'},{'id':'p2','name':'Current'}]
            store.write_legacy({'rev':0,'data':state})
            with WorkspaceServer(0,store) as server:
                worker=threading.Thread(target=server.serve_forever,daemon=True)
                worker.start()
                try:
                    headers={'Origin':server.origin,'Cookie':f'{server.cookie_name}={server.session_key}',
                             'Content-Type':'application/json'}
                    def call(method,path,payload=None,authorized=True):
                        with contextlib.closing(http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=4)) as c:
                            c.request(method,path,json.dumps(payload) if payload is not None else None,
                                      headers if authorized else {})
                            r=c.getresponse()
                            data=r.read()
                            return r.status,data if data.startswith(b'PK') else json.loads(data)
                    path='/api/agenda/history'
                    self.assertEqual(call('GET',path,authorized=False)[0],403)
                    rev=call('GET',path)[1]['rev']
                    command=dict(action='save',kind='tasks',id='',rev=rev,
                                 values=dict(title='Original assay',project='p1',date='2027-01-24',
                                             status='待办',note='keep original note'))
                    self.assertEqual(call('POST','/api/recovery',command)[0],200)
                    h=call('GET',path)[1]
                    ident=h['items'][0]['id']
                    def change(rev,action,**extra):
                        return call('POST','/api/recovery',dict(action=action,kind='tasks',id=ident,rev=rev,**extra))[0]
                    self.assertEqual(change(h['rev'],'save',values=dict(title='Revised assay',
                                      project='p2',date='2027-01-25',status='已完成')),200)
                    h=call('GET',path+'?scope=project&project_id=p1&start=2027-01-24&end=2027-01-24&q=original')[1]
                    self.assertEqual([(x['current'],x['title']) for x in h['items']],[(False,'Original assay')])
                    self.assertEqual(change(h['rev'],'archive'),200)
                    self.assertEqual(change(h['rev'],'unarchive'),409)
                    h=call('GET',path+'?scope=project&project_id=p2')[1]
                    self.assertTrue(next(x for x in h['items'] if x['current'])['archived'])
                    self.assertEqual(snapshot(store,'2027-01-25','2027-01-25','all')['items'],[])
                    code,archive=call('GET','/api/backup')
                    self.assertEqual(code,200)
                    self.assertEqual(change(h['rev'],'unarchive'),200)
                    updated=snapshot(store,'2027-01-25','2027-01-25','all')['items']
                    self.assertEqual([(x['id'],x['status']) for x in updated],[(ident,'已完成')])
                finally:
                    server.shutdown()
                    worker.join(4)
            reopened=Store(root/'original')
            self.assertEqual(history(reopened,query='keep original note')['total'],4)
            download=root/'archive.zip'
            download.write_bytes(archive)
            restored=Store(workspace_restore(download,root/'restored'))
            self.assertEqual(history(restored,scope='project',project_id='p2'),h)
            self.assertEqual(history(restored,scope='project',project_id='p1')['total'],1)
            self.assertEqual(snapshot(restored,'2027-01-25','2027-01-25','all')['items'],[])
