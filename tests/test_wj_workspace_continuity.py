"""Exercise display settings and paper export in one authenticated workspace."""
import contextlib
import http.client
import json
import tempfile
import threading
import unittest

from app import Store, WorkspaceServer
from wj_recovery import blank
from wj_ui_preferences import DEFAULTS


class WorkspaceContinuity(unittest.TestCase):
    def test_preferences_do_not_change_export_or_experiment(self):
        with tempfile.TemporaryDirectory() as td:
            store=Store(td)
            state=blank()
            state['projects']=[{'id':'p1','name':'Fixture'}]
            state['records']=[{'id':'r1','project':'p1','title':'Assay','result':'keep unchanged'}]
            store.write_legacy({'rev':store.legacy()['rev'],'data':state})
            before=store.legacy()
            with WorkspaceServer(0,store) as server:
                worker=threading.Thread(target=server.serve_forever,daemon=True)
                worker.start()
                try:
                    headers={'Origin':server.origin,'Cookie':f'{server.cookie_name}={server.session_key}',
                             'Content-Type':'application/json'}
                    def request(method,url,data=None):
                        with contextlib.closing(http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=4)) as client:
                            client.request(method,url,json.dumps(data) if data is not None else None,headers)
                            res=client.getresponse()
                            return res.status,res.read()
                    for route in ('/','/legacy','/literature'):
                        status,body=request('GET',route)
                        self.assertEqual(status,200)
                        self.assertIn(b'/ui-preferences.js',body)
                    sel=dict(project_id='p1',record_ids=['r1'],fields=['result'],files=[],analyses=[])
                    route='/api/project-export/preview'
                    status,paper=request('POST',route,sel)
                    self.assertEqual(status,200)
                    initial=json.loads(paper)['digest']
                    update={'expected_revision':0,'values':{**DEFAULTS,'text_size':'large'}}
                    self.assertEqual(request('POST','/api/ui-preferences',update)[0],200)
                    self.assertEqual(request('POST','/api/ui-preferences',update)[0],400)
                    status,paper=request('POST',route,sel)
                    self.assertEqual(status,200)
                    self.assertEqual(json.loads(paper)['digest'],initial)
                    status,body=request('POST','/api/project-export/download',dict(
                        selection=sel,digest=initial,confirmed=True,format='csv'))
                    self.assertEqual(status,200)
                    self.assertIn(b'keep unchanged',body)
                    self.assertEqual(store.legacy(),before)
                finally:
                    server.shutdown()
                    worker.join(4)
            from wj_ui_preferences import read
            self.assertEqual(read(Store(td))['values']['text_size'],'large')
