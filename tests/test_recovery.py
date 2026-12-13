from contextlib import closing
from html.parser import HTMLParser
import http.client
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest

from app import Store, WorkspaceServer
from wj_core import workspace_restore
from wj_recovery import calculator, migrate


class Inspect(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags=[]
        self.attrs=[]
    def handle_starttag(self,tag,attrs):
        self.tags.append(tag)
        self.attrs.extend(attrs)


class TestRecovery(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace=Path(self.temp.name)/'Workspace 测试'
        self.server=WorkspaceServer(0,Store(self.workspace))
        self.worker=Thread(target=self.server.serve_forever,daemon=True)
        self.worker.start()
        self.addCleanup(self.stop)
        self.address='127.0.0.1:'+str(self.server.server_port)
        with closing(http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)) as client:
            client.request('GET','/_launch/'+self.server.launch_key)
            r=client.getresponse()
            self.assertEqual(r.status,303)
            self.cookie=r.getheader('Set-Cookie').split(';',1)[0]
            r.read()

    def stop(self):
        self.server.shutdown();self.worker.join(3);self.server.server_close()

    def http(self,method,path,args=None,origin=None,authenticated=True):
        headers={'Origin':origin or ('http://'+self.address),'Content-Type':'application/json'}
        if authenticated:headers['Cookie']=self.cookie
        with closing(http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)) as client:
            client.request(method,path,body=None if args is None else json.dumps(args).encode(),headers=headers)
            r=client.getresponse()
            result=r.read().decode('utf-8')
            return r.status, r.getheader('Content-Security-Policy'), json.loads(result) if path.startswith('/api/') else result

    def request(self,action,rev,expected=200,**args):
        code,_,v=self.http('POST','/api/recovery',dict(action=action,rev=rev,**args))
        self.assertEqual(code,expected,v)
        return v

    def test_recovery_resources_reject_no_session(self):
        for endpoint in ('/legacy','/recovery.js','/recovery.css','/api/legacy','/api/recovery','/api/backup'):
            self.assertEqual(self.http('GET',endpoint,authenticated=False)[0],403,endpoint)
        for endpoint in ('/api/legacy','/api/recovery','/api/recovery-calc'):
            self.assertEqual(self.http('POST',endpoint,{},authenticated=False)[0],403,endpoint)

    def test_recovery_pages_blank_and_no_outbound_assets(self):
        code,csp,html=self.http('GET','/legacy')
        self.assertEqual(code,200)
        self.assertIn("default-src 'none'",csp)
        self.assertIn("connect-src 'self'",csp)
        self.assertNotIn('legacy.html',html)
        self.assertNotIn('iframe',html)
        self.assertNotIn('application/json',html)
        self.assertNotIn('https:',html)
        for u in ('/recovery.js','/recovery.css'):
            self.assertEqual(self.http('GET',u)[0],200)
        code,_,v=self.http('GET','/api/recovery')
        self.assertEqual(code,200)
        self.assertEqual(v['rev'],0)
        self.assertTrue(all(not rows for rows in v['tables'].values()))
        code,_,_=self.http('POST','/api/recovery',dict(action='backup_json',rev=0),origin='http://external.invalid')
        self.assertEqual(code,403)

    def test_work_sessions_revision_linking_restart_and_backup(self):
        v=self.request('save',0,kind='methodEdits',id='',values={'title':'SOP 样例','version':'1.2','text':'SOP-sentinel'})
        sop=v['tables']['methodEdits'][0]['id']
        v=self.request('save',1,kind='records',id='',values={'title':'实验一','date':'2026-12-10','result':'阶段一'},linked_sops=[sop])
        r=v['tables']['records'][0]; i=r['id']
        self.assertEqual(r['linkedSops'][0]['text'],'SOP-sentinel')
        self.assertRegex(r['number'],r'^ELN-2026-')
        v=self.request('save',2,kind='methodEdits',id=sop,values={'title':'SOP 更新','version':'2','text':'SOP-updated'})
        self.assertEqual(v['tables']['records'][0]['linkedSops'][0]['text'],'SOP-sentinel')
        self.request('save',2,409,kind='records',id=i,values={'result':'不得写入'})
        v=self.request('save',3,kind='records',id=i,values={'result':'阶段二'})
        self.assertEqual(v['tables']['records'][0]['history'][0]['index'],0)
        v=self.request('restore_version',4,kind='records',id=i,index=0)
        self.assertEqual(v['tables']['records'][0]['result'],'阶段一')
        self.request('save',5,400,kind='researchPlans',id='',values={'title':'错误日期','start':'2026-12-11','end':'2026-12-10'})
        self.request('save',5,400,kind='records',id=i,values={'start':'18:30','end':'08:30'})
        v=self.request('save',5,kind='researchPlans',id='',values={'title':'合成里程碑','start':'2026-12-11','end':'2026-12-12','progress':'40'})
        v=self.request('save',6,kind='tasks',id='',values={'title':'合成日历','date':'2026-12-11'})
        self.assertEqual(Store(self.workspace).legacy()['data']['researchPlans'][0]['progress'],'40')
        with tempfile.TemporaryDirectory() as td:
            tgt=Path(td)/'source.zip'
            self.server.store.backup(tgt)
            recovered=Path(td)/'new space'
            workspace_restore(tgt,recovered)
            self.assertEqual(Store(recovered).legacy(),Store(self.workspace).legacy())

    def test_migration_preflight_failure_and_pre_import_preservation(self):
        original={'schema':7,'records':[{'title':'V7 fixture','date':'2026-12-08','unknown':'local only'}]}
        self.request('import_preview',0,400,source={'schema':8,'records':[]})
        self.request('save',0,kind='records',id='',values={'title':'原始当前工作区','date':'2026-12-01'})
        p=self.request('import_preview',1,source=original)
        self.assertEqual(p['counts']['records'],1)
        self.assertEqual(migrate(original),migrate(original))
        self.assertEqual(Store(self.workspace).legacy()['rev'],1)
        self.request('import_apply',1,400,source=original,digest='wrong',confirm=True)
        v=self.request('import_apply',1,source=original,digest=p['digest'],confirm=True)
        self.assertEqual(v['tables']['records'][0]['title'],'V7 fixture')
        self.assertNotIn('unknown',v['tables']['records'][0])
        with tempfile.TemporaryDirectory() as td:
            restored=workspace_restore(self.workspace/v['backup'],Path(td)/'recovered')
            self.assertEqual(Store(restored).legacy()['data']['records'][0]['title'],'原始当前工作区')
        archive=self.request('backup_json',2)['data']
        self.assertEqual(archive['wj_private_v7_original'],original)
        self.assertEqual(archive['records'][0]['unknown'],'local only')

    def test_html_is_explicit_and_static(self):
        seed={'schema':8,'records':[{'id':'a','title':'visible','result':'<img src=x onerror=evil()>',
                        'notes':'FIELD-SENTINEL','history':[{'title':'HISTORY-SENTINEL'}]},
                       {'id':'b','title':'ROW-SENTINEL'}],'tasks':[],
              'privateSeed':'EMBEDDED-SENTINEL'}
        self.server.store.write_legacy({'data':seed,'rev':0})
        self.request('export_preview',1,400,selection=[])
        selection=[{'kind':'records','id':'a','fields':['result']}]
        p=self.request('export_preview',1,selection=selection)
        self.assertFalse(list((self.workspace/'exports').rglob('*.html')))
        html=p['html']
        self.assertNotIn('SENTINEL',html)
        self.assertNotIn('visible',html)
        self.assertIn('&lt;img',html)
        doc=Inspect();doc.feed(html)
        self.assertTrue({'script','img','a','object','iframe','embed','form'}.isdisjoint(doc.tags))
        self.assertFalse(any(key.startswith('on') or key in ('src','href') for key,value in doc.attrs))
        self.request('export_save',1,400,selection=selection,digest=p['digest'],confirm=False)
        self.request('export_save',1,400,selection=[{'kind':'records','id':'a','fields':['notes']}],digest=p['digest'],confirm=True)
        result=self.request('export_save',1,selection=selection,digest=p['digest'],confirm=True)
        self.assertEqual((self.workspace/result['path']).read_text(encoding='utf8'),html)
        self.request('archive',1,kind='records',id='a')
        self.request('export_preview',2,400,selection=selection)

    def test_calculators_exact_and_negative_cases(self):
        examples={
            'rcf':({'rpm':1000,'radius':10},111.8),
            'dilution':({'c1':10,'c2':2,'v2':30},6),
            'memory':({'ram':20,'cpus':4,'percent':50},2560),
        }
        for k,(args,expected) in examples.items():
            status,_,result=self.http('POST','/api/recovery-calc',dict(kind=k,values=args))
            self.assertEqual(status,200)
            self.assertAlmostEqual(next(iter(result.values())),expected)
        self.assertEqual(calculator('energy',{'unit':'Hartree','value':'1'})['eV'],27.211386245988)
        self.assertEqual(calculator('xvg',{'text':'# synthetic\n0 2\n1e0 3\n2 -4'})['行数'],3)
        for k,values in [('unknown',{}),('dilution',{'c1':1,'c2':2,'v2':1}),
                         ('energy',{'unit':'Hartree','value':'inf'}),
                         ('xvg',{'text':'0 1\n&\n1 2'}),
                         ('xvg',{'text':'1 2\n1 3'})]:
            self.assertEqual(self.http('POST','/api/recovery-calc',dict(kind=k,values=values))[0],400)


if __name__=='__main__':
    unittest.main()
