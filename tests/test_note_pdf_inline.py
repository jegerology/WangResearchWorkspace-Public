"""Actual authenticated lookup, renderer and single-source original."""
from contextlib import closing
from io import BytesIO
import http.client
import json
import tempfile
import threading
import unittest

from app import Conflict, Store, WorkspaceServer
from tests.lit_fixture import sample_pdf
from wj_literature import new_article

class NotePdfInline(unittest.TestCase):
    def test_authenticated_source_and_no_duplicate_bytes(self):
        raw=sample_pdf()
        with tempfile.TemporaryDirectory() as td:
            store=Store(td)
            f=store.import_file('source.pdf',BytesIO(raw),len(raw),index_text=False)
            route='/api/lit/source-for-file?file_id='+f['id']
            with WorkspaceServer(0,store) as server:
                t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
                def get(path,auth=True):
                    headers={'Cookie':f'{server.cookie_name}={server.session_key}'} if auth else {}
                    with closing(http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)) as conn:
                        conn.request('GET',path,headers=headers)
                        r=conn.getresponse()
                        return r.status,r.read()
                try:
                    self.assertEqual(get(route,False)[0],403)
                    self.assertEqual(json.loads(get(route)[1]),{'article':None})
                    a=new_article(store,{'file_id':f['id']},Conflict)
                    self.assertEqual(json.loads(get(route)[1]),{'article':{'id':a['id'],'pages':a['pages']}})
                    self.assertEqual(get('/api/lit/original?id='+a['id']),(200,raw))
                    self.assertEqual(len(store.list_files()),1)
                    self.assertEqual(get('/api/lit/source-for-file?file_id=unknown')[0],404)
                finally:
                    server.shutdown();t.join(5)
