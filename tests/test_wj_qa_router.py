import unittest
from wj_qa_router import route, zotero_metadata_sources

class RouterTests(unittest.TestCase):
    def test_local_first_and_fallback(self):
        calls=[]
        def prep(q,**kw):
            calls.append(kw); return {'state':'no-matching-evidence' if kw['mode']=='knowledge' else 'ready'}
        r=route('question',snapshot=['fixture'],scope=[],prepare=prep)
        self.assertEqual([c['mode'] for c in calls],['knowledge','general'])
        self.assertNotIn('snapshot',calls[1]); self.assertIn('一般性',r['notice'])
    def test_online_excludes_private_snapshot(self):
        r=route('question',snapshot=['private'],scope=['private'],online=True,public_query='public',prepare=lambda q,**kw:kw)
        self.assertNotIn('snapshot',r); self.assertEqual(r['public_query'],'public')
    def test_zotero_metadata_only(self):
        rows=[{'key':'ABCD1234','data':{'title':'Paper','DOI':'10.1234/a','abstractNote':'secret'}},
              {'key':'ABCD1235','data':{'title':'Hidden'}}]
        kwargs=dict(library_id='personal',selected_keys={'ABCD1234'},confirmed=True)
        r=zotero_metadata_sources(rows,**kwargs)
        self.assertEqual(len(r),1); self.assertEqual(r[0]['id'],'zotero:personal:ABCD1234')
        self.assertNotIn('secret',r[0]['body']); self.assertIn('非全文',r[0]['body'])
        with self.assertRaises(PermissionError): zotero_metadata_sources(rows,**(kwargs|{'confirmed':False}))

if __name__=='__main__': unittest.main()
