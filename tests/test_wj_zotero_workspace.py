import contextlib
import http.client
import json
import tempfile
import threading
import unittest
from unittest.mock import patch

from app import Store, WorkspaceServer
from wj_zotero_workspace import read_page


class ZoteroWorkspace(unittest.TestCase):
    def test_instance_change_fails_before_listing(self):
        class Fixture:
            server_id='library-new'
            def __init__(self,*,confirmed):
                assert confirmed is True
            def items(self,**kwargs):
                raise AssertionError('unexpected cross-instance access')
        with self.assertRaisesRegex(ValueError,'实例已改变'):
            read_page(dict(confirmed=True,mode='items',collection='COLL1234',start=0,server_id='library-old'),
                      client_factory=Fixture)

    def test_authenticated_read_does_not_import(self):
        with tempfile.TemporaryDirectory() as td:
            store=Store(td)
            original=store.legacy()
            with WorkspaceServer(0,store) as server, patch(
                    'wj_zotero_local.LocalZotero.__init__',return_value=None), patch(
                    'wj_zotero_local.LocalZotero.collections',
                    return_value={'server_id':'fixture','items':[],'next_start':None,'saved':False}) as calls:
                worker=threading.Thread(target=server.serve_forever,daemon=True)
                worker.start()
                try:
                    def post(payload,cookie=None):
                        with contextlib.closing(http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=4)) as conn:
                            h={'Origin':server.origin,'Content-Type':'application/json'}
                            if cookie:
                                h['Cookie']=cookie
                            conn.request('POST','/api/zotero-local/page',json.dumps(payload),h)
                            response=conn.getresponse()
                            return response.status,json.loads(response.read())
                    payload={'confirmed':True,'mode':'collections','start':0}
                    cookie=f'{server.cookie_name}={server.session_key}'
                    self.assertEqual(post(payload)[0],403)
                    self.assertEqual(post({**payload,'confirmed':False},cookie)[0],403)
                    self.assertEqual(post({**payload,'endpoint':'https://example.invalid'},cookie)[0],400)
                    calls.assert_not_called()
                    status,body=post(payload,cookie)
                    self.assertEqual(status,200)
                    self.assertFalse(body['saved'])
                    calls.assert_called_once_with(start=0)
                    self.assertEqual(store.legacy(),original)
                finally:
                    server.shutdown()
                    worker.join(4)
