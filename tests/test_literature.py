"""Authenticated PDF reader flows and private-data preservation (synthetic only)."""
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import importlib.util
import json
import unittest

from app import Store, WorkspaceServer
from lit_fixture import sample_pdf
from wj_core import asset_path, workspace_restore


@unittest.skipUnless(importlib.util.find_spec('pypdf'), 'PDF extraction component is not installed')
class LiteratureTest(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.st=Store(Path(self.tmp.name)/'本地 测试')
        self.s=WorkspaceServer(0,self.st)
        self.t=Thread(target=self.s.serve_forever,daemon=True)
        self.t.start()
        self.addCleanup(self.stop)
        result=self.req('GET','/_launch/'+self.s.launch_key,auth=False)
        self.assertEqual(result[0],303)
        self.cookie=result[1]['Set-Cookie'].split(';')[0]

    def stop(self):
        self.s.shutdown();self.t.join(3);self.s.server_close()

    def req(self,method,route,data=None,auth=True,origin=None,ctype='application/json'):
        headers={}
        if auth:headers['Cookie']=self.cookie
        if method=='POST':
            headers.update(Origin=self.s.origin if origin is None else origin,**{'Content-Type':ctype})
        if data is not None and not isinstance(data,bytes):data=json.dumps(data).encode('utf-8')
        with closing(HTTPConnection('127.0.0.1',self.s.server_port,timeout=12)) as c:
            c.request(method,route,data,headers);r=c.getresponse()
            raw=r.read()
            if raw and r.getheader('Content-Type','').startswith('application/json'):raw=json.loads(raw)
            return r.status,dict(r.getheaders()),raw

    def upload(self,body=None,name='Synthetic paper.pdf'):
        r=self.req('POST','/api/lit/upload?name='+name.replace(' ','%20'),sample_pdf() if body is None else body,ctype='application/pdf')
        self.assertEqual(r[0],200,r)
        return r[2]

    def add(self,f,**options):
        r=self.req('POST','/api/lit/catalog',{'action':'add','file_id':f['id'],**options})
        self.assertEqual(r[0],200,r)
        return r[2]

    def test_sessions_asset_bounds_and_explicit_pdf_only(self):
        for route in ('/literature','/literature.js','/literature.css','/api/lit/catalog','/api/lit/capabilities'):
            with self.subTest(route=route):
                self.assertEqual(self.req('GET',route,auth=False)[0],403)
                self.assertEqual(self.req('GET',route)[0],200)
        self.assertEqual(self.req('POST','/api/lit/glossary',{'selection':'assay'},auth=False)[0],403)
        self.assertEqual(self.req('POST','/api/lit/glossary',{'selection':'assay'},origin='http://example.invalid')[0],403)
        self.assertEqual(self.req('GET','/api/lit/capabilities')[2],{
            'reader':True,'offline_glossary':True,'sentence_translation':False,'ocr':False,
        })
        page=self.req('GET','/literature')
        self.assertIn("connect-src 'self'",page[1]['Content-Security-Policy'])
        self.assertIn("default-src 'none'",page[1]['Content-Security-Policy'])
        self.assertNotIn(b'<iframe',page[2])
        self.assertEqual(self.req('POST','/api/lit/upload?name=wrong.txt',sample_pdf(),ctype='application/pdf')[0],400)
        self.assertEqual(self.req('POST','/api/lit/upload?name=wrong.pdf',b'bad',ctype='application/pdf')[0],400)

    def test_article_real_text_search_digest_pins_and_backup(self):
        self.st.write_legacy({'rev':0,'data':{'schema':8,'records':[],'tasks':[],
                             'projects':[{'id':'PROJECT-X','name':'Synthetic project'}]}})
        pdf=self.upload()
        self.assertFalse(pdf['indexed'])  # no eager parser on raw upload path
        original=self.st.file_row(pdf['id'])
        self.assertEqual(original['sha'],sha256(sample_pdf()).hexdigest())
        self.assertEqual(self.req('GET','/api/file/'+pdf['id']+'?download=1')[2],sample_pdf())
        self.assertEqual(self.req('POST','/api/lit/catalog',{'action':'add','file_id':pdf['id'],'project':'absent'})[0],400)
        a=self.add(pdf,title='English sample',project='PROJECT-X')
        i=a['id']
        self.assertEqual((a['pages'],a['selectable_pages']),(3,2))
        download=self.req('GET','/api/lit/original?id='+i)
        self.assertEqual(download[2],sample_pdf())
        self.assertTrue(download[1]['Content-Disposition'].startswith('attachment;'))
        original_path=asset_path(self.st.dir,original['sha'],original['name'])
        original_path.write_bytes(b'%PDF-1.4\nchanged')
        self.assertEqual(self.req('GET','/api/lit/original?id='+i)[0],400)
        original_path.write_bytes(sample_pdf())
        blank=self.req('GET','/api/lit/page?id='+i+'&page=3')[2]
        self.assertFalse(blank['body'].strip())
        p=self.req('GET','/api/lit/page?id='+i+'&page=1')[2]
        self.assertIn('active site',p['body'])
        self.assertEqual(p['text_hash'],sha256(p['body'].encode()).hexdigest())
        c=self.req('GET','/api/lit/catalog?q=english')[2]
        self.assertEqual([x['id'] for x in c['articles']],[i])
        self.assertEqual(c['choices'],[])
        self.assertEqual(c['projects'],[{'id':'PROJECT-X','name':'Synthetic project'}])
        search=self.req('GET','/api/lit/search?id='+i+'&q=authentic%20standard')[2]
        self.assertEqual([x['page_no'] for x in search['results']],[2])
        self.assertEqual(self.req('GET','/api/lit/page?id='+i+'&page=4')[0],404)
        args={'action':'update','id':i,'rev':1,'title':'English sample','authors':'Example A.',
              'reference':'SYNTHETIC','digest':'Digest synthetic note','project':'PROJECT-X'}
        self.assertEqual(self.req('POST','/api/lit/catalog',args)[2]['rev'],2)
        self.assertEqual(self.req('POST','/api/lit/catalog',args)[0],409)
        self.assertTrue(self.add(pdf)['reused'])
        self.assertEqual(self.upload(name='another name.pdf')['id'],pdf['id'])
        arc=Path(self.tmp.name)/'Reader backup.zip';self.st.backup(arc)
        out=Path(self.tmp.name)/'Restored workspace'; workspace_restore(arc,out)
        st=Store(out)
        with st.connect() as db:
            r=db.execute('SELECT digest,project FROM literature WHERE id=?',(i,)).fetchone()
            self.assertEqual(tuple(r),('Digest synthetic note',''))
            self.assertEqual(db.execute('SELECT project_id FROM project_articles').fetchone()[0],'PROJECT-X')
            self.assertEqual(db.execute('SELECT count(*) FROM literature_pages').fetchone()[0],3)

    def test_project_links_exact_identity_dedup_detach_and_restore(self):
        def new(rev,kind,values,i='',action='save'):
            return self.req('POST','/api/recovery',dict(action=action,kind=kind,rev=rev,id=i,values=values))
        a=new(0,'projects',{'name':'Same name'})[2]
        pa=a['tables']['projects'][0]['id'];self.assertRegex(pa,r'^WJ-[a-f0-9]{32}$')
        b=new(a['rev'],'projects',{'name':'Same name'})[2]
        pb=b['tables']['projects'][1]['id'];self.assertNotEqual(pa,pb)
        rev=b['rev']
        for kind in ('records','researchPlans','tasks'):
            data={'title':'Synthetic item','project':'Same name'}
            if kind!='researchPlans':data['date']='2026-12-11'
            else:data.update(start='2026-12-11',end='2026-12-12')
            self.assertEqual(new(rev,kind,data)[0],400)
            valid=new(rev,kind,{**data,'project':pa})
            self.assertEqual(valid[0],200,valid)
            rev=valid[2]['rev']
            self.assertEqual(valid[2]['tables'][kind][0]['project'],pa)
        asset=self.upload()
        asset2=self.upload(name='Alias.pdf')
        self.assertEqual(asset['id'],asset2['id'])
        lit=self.add(asset,project=pa)
        art=lit['id']
        self.assertEqual(self.add(asset2,project=pb)['id'],art)
        def link(kind,ident,pid,action='attach',**kwargs):
            return self.req('POST','/api/project-links',dict(kind=kind,id=ident,project_id=pid,action=action),**kwargs)
        self.assertEqual(link('asset',asset['id'],pa,auth=False)[0],403)
        self.assertEqual(link('asset',asset['id'],pa,origin='http://example.invalid')[0],403)
        for k,i in [('article',art),('asset',asset['id'])]:
            self.assertEqual(link(k,i,'Same name')[0],400)
            self.assertEqual(link(k,'missing',pa)[0],400)
            for p in [pa,pb]:
                self.assertEqual(link(k,i,p)[0],200)
                self.assertFalse(link(k,i,p)[2]['changed'])
        for p in [pa,pb]:
            self.assertEqual(self.req('GET','/api/lit/catalog?project='+p)[2]['articles'][0]['id'],art)
            self.assertEqual(self.req('GET','/api/project-objects?project_id='+p)[2]['assets'][0]['id'],asset['id'])
        p=self.req('GET','/api/lit/page?id='+art+'&page=1')[2]
        start=p['body'].index('active site')
        mark=self.req('POST','/api/lit/mark',{'action':'add','article_id':art,'page':1,'start':start,
            'end':start+11,'quote':'active site','text_hash':p['text_hash'],'note':'Synthetic note survives'})[2]['id']
        for k,i in [('article',art),('asset',asset['id'])]:
            self.assertTrue(link(k,i,pa,'detach')[2]['changed'])
            self.assertFalse(link(k,i,pa,'detach')[2]['changed'])
        self.assertEqual(self.req('GET','/api/project-objects?project_id='+pa)[2],{'articles':[],'assets':[]})
        rev=new(rev,'projects',{'name':'Renamed B'},pb)[2]['rev']
        rev=new(rev,'projects',{},pb,'archive')[2]['rev']
        self.assertEqual(link('article',art,pb)[0],400)
        self.assertEqual(self.req('GET','/api/project-objects?project_id='+pb)[0],400)
        new(rev,'projects',{},pb,'unarchive')
        self.assertEqual(self.req('GET','/api/project-objects?project_id='+pb)[2]['articles'][0]['id'],art)
        f=self.st.file_row(asset['id']);path=asset_path(self.st.dir,f['sha'],f['name'])
        data=path.read_bytes()
        path.write_bytes(data[:-1]+(b'?' if data[-1:]!=b'?' else b'!'))
        self.assertEqual(link('article',art,pa)[0],400)
        self.assertEqual(link('asset',asset['id'],pa)[0],400)
        self.assertEqual(self.req('POST','/api/lit/upload?name=Alias.pdf',data,ctype='application/pdf')[0],400)
        self.assertNotEqual(path.read_bytes(),data) # bad original was not overwritten
        path.write_bytes(data)
        arc=Path(self.tmp.name)/'links.zip';self.st.backup(arc)
        out=Path(self.tmp.name)/'links-restored';workspace_restore(arc,out)
        st=Store(out)
        with st.connect() as c:
            self.assertEqual([tuple(r) for r in c.execute('SELECT project_id,article_id FROM project_articles')],[(pb,art)])
            self.assertEqual([tuple(r) for r in c.execute('SELECT project_id,sha FROM project_assets')],[(pb,f['sha'])])
            self.assertEqual(c.execute('SELECT id FROM literature_marks').fetchone()[0],mark)
            self.assertEqual(c.execute('SELECT count(*) FROM files').fetchone()[0],1)
        self.assertEqual(asset_path(st.dir,f['sha'],f['name']).read_bytes(),data)
        self.assertEqual(sum(p.is_file() for p in (st.dir/'library').rglob(f['sha'])),1)

    def test_typed_alias_does_not_create_another_content_blob(self):
        raw=sample_pdf()
        aux=self.req('POST','/api/upload?name=note.txt',raw,ctype='application/octet-stream')[2]
        pdf=self.upload(raw)
        self.assertNotEqual(aux['id'],pdf['id'])
        self.assertEqual(self.add(pdf)['pages'],3)
        h=sha256(raw).hexdigest()
        self.assertEqual(sum(p.is_file() for p in (self.st.dir/'library').rglob(h)),1)

    def test_legacy_name_unmapped_and_uuid_migration_runs_only_once(self):
        self.st.write_legacy({'rev':0,'data':{'schema':8,'records':[],'tasks':[],
            'projects':[{'id':'PROJECT-X','name':'Old original label'}]}})
        fit=self.add(self.upload())['id']
        unknown=self.add(self.upload(sample_pdf([['Second synthetic PDF.']]),'second.pdf'))['id']
        with self.st.connect() as c:
            c.execute("UPDATE literature SET project=? WHERE id=?",('PROJECT-X',fit))
            c.execute("UPDATE literature SET project=? WHERE id=?",('Old original label',unknown))
            c.execute("DELETE FROM meta WHERE key='wj_project_links_v1'")
        Store(self.st.dir)
        results={x['id']:x for x in self.req('GET','/api/lit/catalog')[2]['articles']}
        self.assertEqual(results[fit]['project_ids'],['PROJECT-X'])
        self.assertEqual(results[unknown]['project_ids'],[])
        self.assertEqual(results[unknown]['legacy_project_label'],'Old original label')
        self.req('POST','/api/project-links',dict(kind='article',id=fit,project_id='PROJECT-X',action='detach'))
        Store(self.st.dir)
        results={x['id']:x for x in self.req('GET','/api/lit/catalog')[2]['articles']}
        self.assertEqual(results[fit]['project_ids'],[])

    def test_annotation_fingerprint_exact_range_and_glossary(self):
        a=self.add(self.upload());i=a['id']
        p=self.req('GET','/api/lit/page?id='+i+'&page=1')[2]
        start=p['body'].rfind('active site')
        args={'action':'add','article_id':i,'page':1,'start':start,'end':start+11,
              'text_hash':p['text_hash'],'quote':'active site','note':'Second occurrence'}
        self.assertEqual(self.req('POST','/api/lit/mark',{**args,'text_hash':'wrong'})[0],409)
        self.assertEqual(self.req('POST','/api/lit/mark',{**args,'quote':'wrong'})[0],409)
        self.assertEqual(self.req('POST','/api/lit/mark',{**args,'start':True})[0],400)
        m=self.req('POST','/api/lit/mark',args)[2]
        page=self.req('GET','/api/lit/page?id='+i+'&page=1')[2]
        self.assertEqual((page['marks'][0]['start_at'],page['marks'][0]['note']),
                         (start,'Second occurrence'))
        w=self.req('POST','/api/lit/glossary',{'selection':'ACTIVE site and a negative control.'})[2]
        self.assertEqual(w['mode'],'offline_glossary')
        self.assertFalse(w['translation_available'])
        self.assertEqual({x['term'] for x in w['matches']},{'active site','negative control'})
        absent=self.req('POST','/api/lit/glossary',{'selection':'unmatchable technical term'})[2]
        self.assertEqual(absent['matches'],[])
        e={'action':'edit','id':m['id'],'article_id':i,'rev':1,'note':'Updated annotation'}
        self.assertEqual(self.req('POST','/api/lit/mark',e)[2]['rev'],2)
        arc=Path(self.tmp.name)/'Annotation restore.zip';self.st.backup(arc)
        out=Path(self.tmp.name)/'Annotation from backup';workspace_restore(arc,out)
        with Store(out).connect() as db:
            got=db.execute('SELECT note,text_hash,start_at,end_at FROM literature_marks WHERE id=?',(m['id'],)).fetchone()
            self.assertEqual(tuple(got),('Updated annotation',p['text_hash'],start,start+11))
        self.assertEqual(self.req('POST','/api/lit/mark',{**e,'action':'remove'})[0],409)
        self.assertEqual(self.req('POST','/api/lit/mark',{**e,'action':'remove','rev':2})[0],200)
        self.assertEqual(self.req('GET','/api/lit/page?id='+i+'&page=1')[2]['marks'],[])

    def test_invalid_pdf_never_publishes_an_index(self):
        x=self.upload(b'%PDF-1.4\nsynthetic invalid document')
        self.assertEqual(self.req('POST','/api/lit/catalog',{'action':'add','file_id':x['id']})[0],400)
        with self.st.connect() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM literature').fetchone()[0],0)
        f=self.st.file_row(x['id'])
        path=asset_path(self.st.dir,f['sha'],f['name'])
        self.assertEqual(path.read_bytes(),b'%PDF-1.4\nsynthetic invalid document')
        path.write_bytes(b'%PDF-1.4\nmodified outside app')
        result=self.req('POST','/api/lit/catalog',{'action':'add','file_id':x['id']})
        self.assertEqual(result[0],400)
        self.assertIn('哈希变化',result[2]['error'])


    def test_reading_position_is_per_article_and_in_backup(self):
        a=self.add(self.upload())['id']
        other=self.add(self.upload(sample_pdf([['Different article'],['Second page']]),'other.pdf'))['id']
        path='/api/lit/position'
        self.assertEqual(self.req('GET',path+'?id='+a,auth=False)[0],403)
        self.assertEqual(self.req('GET',path+'?id='+a)[2],{'revision':0,'page':1})
        req={'id':a,'page':2,'expected_revision':0}
        self.assertEqual(self.req('POST',path,req)[2],{'revision':1,'page':2})
        self.assertEqual(self.req('POST',path,{**req,'page':3})[0],409)
        self.assertEqual(self.req('POST',path,{**req,'page':4,'expected_revision':1})[0],400)
        self.assertEqual(self.req('GET',path+'?id='+other)[2],{'revision':0,'page':1})
        arc=Path(self.tmp.name)/'position.zip'
        self.st.backup(arc)
        restored=Store(workspace_restore(arc,Path(self.tmp.name)/'position restored'))
        from wj_literature import get
        self.assertEqual(get(restored,path,lambda k,d='':a if k=='id' else d),{'revision':1,'page':2})
        self.assertEqual(self.req('GET','/api/lit/page?id='+a+'&page=2')[2]['marks'],[])

if __name__=='__main__':unittest.main()
