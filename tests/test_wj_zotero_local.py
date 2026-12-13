import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
import unittest
from wj_zotero_local import LocalZotero


class LocalZoteroTests(unittest.TestCase):
    def setUp(self):
        self.calls=[]; self.server='instance-a'; self.row={'key':'ABCD1234','data':{'key':'ABCD1234','title':'Fixture','DOI':'10.1234/a','secret':'not requested'}}
    def transport(self,path):
        self.calls.append(path)
        headers={'zotero-api-version':'3','zotero-server-id':self.server}
        return headers, b'' if path=='/api/' else json.dumps([self.row]).encode()
    def client(self):
        return LocalZotero(confirmed=True,transport=self.transport)
    def test_consent_and_scope(self):
        with self.assertRaises(PermissionError): LocalZotero(confirmed=False,transport=self.transport)
        self.assertEqual(self.calls,[])
        c=self.client()
        with self.assertRaises(ValueError): c.items(collection='../other')
        self.assertEqual(self.calls,['/api/'])
    def test_page_and_fields(self):
        c=self.client(); r=c.items(collection='COLL1234',limit=1)
        self.assertEqual(self.calls[-1],'/api/users/0/collections/COLL1234/items/top?start=0&limit=1&format=json')
        self.assertEqual(r['next_start'],1); self.assertFalse(r['saved'])
        self.assertNotIn('secret',r['items'][0]['data']); self.assertEqual(r['items'][0]['data']['title'],'Fixture')
        self.assertIsNone(c.children(item='ABCD1234')['next_start'])
    def test_instance_mismatch_and_identity(self):
        c=self.client(); self.server='instance-b'
        with self.assertRaises(ValueError): c.collections()
        self.server='instance-a'; self.row['data']['key']='DIFF1234'
        with self.assertRaises(ValueError): c.collections()


    def test_creator_metadata_drops_unrequested_nested_values(self):
        self.row['data']['creators']=[{'creatorType':'author','lastName':'Test','private':{'note':'omit'}}]
        data=self.client().collections()['items'][0]['data']
        self.assertEqual(data['creators'],[{'creatorType':'author','lastName':'Test'}])
        self.row['data']['title']={'secret':'unsupported'}
        with self.assertRaises(ValueError):
            self.client().collections()

    def test_real_transport_declines_redirect(self):
        calls=[]
        class Fixture(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass
            def do_GET(self):
                calls.append((self.path,self.headers.get('Zotero-API-Version')))
                if self.path=='/api/':
                    self.send_response(200)
                    self.send_header('Zotero-API-Version','3')
                else:
                    self.send_response(302)
                    self.send_header('Location','/must-not-follow')
                self.end_headers()
        with ThreadingHTTPServer(('127.0.0.1',0),Fixture) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True)
            t.start()
            real_connect=http.client.HTTPConnection
            def connect(host,port,*,timeout):
                self.assertEqual((host,port),('127.0.0.1',23119))
                return real_connect(host,server.server_port,timeout=timeout)
            try:
                with patch('wj_zotero_local.http.client.HTTPConnection',side_effect=connect):
                    with self.assertRaisesRegex(ValueError,'redirects refused'):
                        LocalZotero(confirmed=True).collections()
                self.assertEqual(calls,[('/api/','3'),('/api/users/0/collections?start=0&limit=50&format=json','3')])
            finally:
                server.shutdown()
                t.join(4)
