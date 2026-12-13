import csv
import http.client
import io
import json
import threading
import tempfile
import unittest
import zipfile
from pathlib import Path
from app import Handler, Store, ThreadingHTTPServer
from wj_recovery import blank
from wj_experiment_results import attach
from wj_project_export import catalog, preview, write_package

class ProjectExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.store=Store(self.root/'workspace')
        state=blank()
        state['projects']=[{'id':'p1','name':'Assay'},{'id':'p2','name':'Other'}]
        state['records']=[{'id':'r1','project':'p1','title':'One','date':'2026-12-12','method':'selected method','result':'private result','notes':'private note'},
                          {'id':'r2','project':'p2','title':'Other project','method':'secret'}]
        self.store.write_legacy({'rev':self.store.legacy()['rev'],'data':state})
        raw=b'a,b\n1,2\n'
        self.fid=attach(self.store,'r1','p1','original.csv',io.BytesIO(raw),len(raw),confirmed=True)['file_id']
        self.selection=dict(project_id='p1',record_ids=['r1'],fields=['method'],files=[],analyses=[])
    def export(self,fmt='zip',digest=None):
        target=self.root/('export.'+fmt)
        req={'selection':self.selection,'digest':digest or preview(self.store,self.selection)['digest'],'confirmed':True,'format':fmt}
        write_package(self.store,req,target)
        return target
    def test_selection_and_word(self):
        p=preview(self.store,self.selection)
        self.assertIn('selected method',p['markdown'])
        for secret in ('private result','private note','Other project','secret'):
            self.assertNotIn(secret,p['markdown'])
        with zipfile.ZipFile(self.export('word')) as z:
            xml=z.read('word/document.xml').decode()
            self.assertIn('selected method',xml)
            self.assertNotIn('private result',xml)
        self.assertEqual([r['id'] for r in catalog(self.store,'p1')['records']],['r1'])
    def test_zip_original_and_sections(self):
        self.selection['files']=[['r1',self.fid]]
        with zipfile.ZipFile(self.export()) as z:
            m=preview(self.store,self.selection)['manifest']
            self.assertEqual(z.read(m['assets'][0]['member']),b'a,b\n1,2\n')
            self.assertIn('methods.docx',z.namelist())
            self.assertNotIn('results.docx',z.namelist())
            self.assertIn('original',m['assets'][0]['member'])
        with self.assertRaises(ValueError):self.export('word')
    def test_csv_selected_columns_and_formula_text(self):
        state=self.store.legacy()
        state['data']['records'][0]['result']=' =1+1\n含逗号,中文'
        self.store.write_legacy(state)
        self.selection['fields']=['result']
        data=self.export('csv').read_bytes()
        self.assertTrue(data.startswith(b'\xef\xbb\xbf'))
        rows=list(csv.reader(io.StringIO(data.decode('utf-8-sig'))))
        self.assertEqual(rows[1],['r1','One','2026-12-12',"' =1+1\n含逗号,中文"])
        self.assertNotIn(b'selected method',data)
        self.assertNotIn(b'Other project',data)
        with zipfile.ZipFile(self.export()) as z:
            self.assertEqual(z.read('experiment_records.csv'),data)

    def test_data_only_zip_without_empty_reports(self):
        self.selection.update(fields=[],files=[['r1',self.fid]])
        with zipfile.ZipFile(self.export()) as z:
            member=preview(self.store,self.selection)['manifest']['assets'][0]['member']
            self.assertEqual(set(z.namelist()),{'manifest.json',member})
            self.assertEqual(z.read(member),b'a,b\n1,2\n')
        with self.assertRaises(ValueError):
            self.export('csv')

    def test_http_preview_and_csv_download(self):
        with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
            server.store=self.store
            server.origin=f'http://127.0.0.1:{server.server_port}'
            server.cookie_name='wj_export_test'
            server.session_key='synthetic-test-session'
            worker=threading.Thread(target=server.serve_forever,daemon=True)
            worker.start()
            try:
                def post(endpoint,data,authenticated=True):
                    from contextlib import closing
                    with closing(http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=4)) as conn:
                        headers={'Origin':server.origin,'Content-Type':'application/json'}
                        if authenticated:
                            headers['Cookie']=f'{server.cookie_name}={server.session_key}'
                        conn.request('POST','/api/project-export/'+endpoint,json.dumps(data),headers)
                        resp=conn.getresponse()
                        return resp.status,dict(resp.getheaders()),resp.read()
                self.assertEqual(post('preview',self.selection,False)[0],403)
                status,_,body=post('preview',self.selection)
                self.assertEqual(status,200)
                request=dict(selection=self.selection,digest=json.loads(body)['digest'],confirmed=True,format='csv')
                status,headers,body=post('download',request)
                self.assertEqual(status,200)
                self.assertTrue(headers['Content-Type'].startswith('text/csv'))
                self.assertIn('experiment_records.csv',headers['Content-Disposition'])
                self.assertIn(b'selected method',body)
                self.assertNotIn(b'private result',body)
            finally:
                server.shutdown()
                worker.join(timeout=4)

    def test_one_historical_analysis_only(self):
        from wj_experiment_data import save

        initial=dict(kind='analysis',record_id='r1',item_id='',expected_revision=0,
                     reason='initial',confirmed=True,title='Fit',method='Test',software='Fixture 1',
                     parameters='',result='old analysis only',conclusion='',inputs=[self.fid],outputs=[],origin='manual')
        a=save(self.store,initial)
        save(self.store,{**initial,'item_id':a['item_id'],'expected_revision':1,
                         'result':'new analysis only','reason':'update'})
        versions=catalog(self.store,'p1')['records'][0]['analyses']
        self.assertEqual([(v['revision'],v['current']) for v in versions],[(2,True),(1,False)])
        self.selection.update(fields=[],analyses=[['r1',a['item_id'],1]])
        with zipfile.ZipFile(self.export()) as z:
            self.assertIn(b'old analysis only',z.read('analyses.md'))
            self.assertNotIn(b'new analysis only',z.read('analyses.md'))
            self.assertFalse(any(n.startswith('files/') for n in z.namelist()))
        for invalid in ([['r1',a['item_id'],3]],[['r2',a['item_id'],1]],
                        [['r1',a['item_id'],True]],[['r1',a['item_id']],['r1',a['item_id'],2]]):
            self.selection['analyses']=invalid
            with self.assertRaises(ValueError):
                preview(self.store,self.selection)

    def test_selected_pinned_citation_flows_into_paper_package(self):
        from hashlib import sha256
        from unittest.mock import patch
        from app import Conflict
        from wj_literature import mark_selection, new_article
        from wj_projects import change
        from wj_research_refs import write

        raw=b'%PDF-1.4 synthetic fixture'
        fid=self.store.import_file('source.pdf',io.BytesIO(raw),len(raw),index_text=False)['id']
        page='approved extract <sample>; unselected words'
        digest=sha256(page.encode()).hexdigest()
        # The test isolates PDF extraction, not the library/save/pin/export flow.
        with patch('wj_literature.file_snapshot',return_value=([(page,digest)],'fixture')):
            article=new_article(self.store,{'file_id':fid,'project':'p1','title':'Fixture Paper'},Conflict)['id']
        chosen='approved extract <sample>'
        mark=mark_selection(self.store,dict(action='add',article_id=article,page=1,start=0,end=len(chosen),
                             text_hash=digest,quote=chosen,note='private note content'),Conflict)
        write(self.store,dict(record_id='r1',kind='mark',article_id=article,mark_id=mark['id'],confirm=True))
        listing=catalog(self.store,'p1')['records'][0]['sources']
        self.assertEqual(listing,[{'id':mark['id'],'title':'Fixture Paper','page':1,'revision':1}])
        self.assertNotIn(chosen,preview(self.store,self.selection)['markdown'])

        self.selection.update(fields=[],sources=[['r1',mark['id']]])
        initial=preview(self.store,self.selection)
        self.assertIn('approved extract &lt;sample&gt;',initial['markdown'])
        self.assertEqual(initial['manifest']['records'][0]['sources'][0]['quote'],chosen)
        self.assertNotIn('private note content',str(initial))
        self.assertNotIn('unselected words',str(initial))
        with zipfile.ZipFile(self.export()) as z:
            self.assertIn('sources.docx',z.namelist())
            self.assertIn('sources.md',z.namelist())
            with zipfile.ZipFile(io.BytesIO(z.read('sources.docx'))) as doc:
                xml=doc.read('word/document.xml')
                self.assertIn(b'approved extract &lt;sample&gt;',xml)
                self.assertNotIn(b'&amp;lt;sample',xml)
            self.assertNotIn('methods.md',z.namelist())
            self.assertNotIn('experiment_records.csv',z.namelist())
            self.assertFalse(any(x.endswith('.pdf') for x in z.namelist()))
        with self.assertRaises(ValueError):
            self.export('csv')

        self.selection['sources']=[['r2',mark['id']]]
        with self.assertRaises(ValueError):
            preview(self.store,self.selection)
        self.selection['sources']=[['r1',mark['id']]]
        with self.store.connect() as connection:
            change(connection,'article',article,'p1',False)
        with self.assertRaises(ValueError):
            self.export(digest=initial['digest'])

    def test_cross_project_and_stale_preview(self):
        self.selection['record_ids'].append('r2')
        with self.assertRaises(ValueError):preview(self.store,self.selection)
        self.selection['record_ids']=['r1']
        digest=preview(self.store,self.selection)['digest']
        state=self.store.legacy();state['data']['records'][0]['method']='new'
        self.store.write_legacy(state)
        with self.assertRaises(ValueError):self.export(digest=digest)
    def test_unselected_file_rejected(self):
        self.selection['files']=[['r2',self.fid]]
        with self.assertRaises(ValueError):preview(self.store,self.selection)
    def test_tampered_original_rejected(self):
        from wj_core import asset_path
        f=self.store.file_row(self.fid)
        path=asset_path(self.store.dir,f['sha'],f['name'])
        path.write_bytes(b'a,b\n3,4\n')
        self.selection['files']=[['r1',self.fid]]
        with self.assertRaises(ValueError):self.export()

if __name__=='__main__':
    unittest.main()
