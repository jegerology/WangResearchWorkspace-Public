import io
import tempfile
import unittest
from app import Store
from wj_recovery import blank
from wj_experiment_results import attach
from wj_experiment_data import read, save

class ExperimentDataTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=Store(self.tmp.name)
        state=blank()
        state['records']=[{'id':'r1','title':'Assay','project':''},{'id':'r2','title':'Other','project':''}]
        self.store.write_legacy({'rev':self.store.legacy()['rev'],'data':state})
        self.a=self.add('r1','raw.csv',b'a,b\n1,2\n')
        self.b=self.add('r1','processed.csv',b'a,b\n2,4\n')
        self.c=self.add('r2','other.csv',b'9,8\n')
    def add(self,rid,name,raw):
        return attach(self.store,rid,'',name,io.BytesIO(raw),len(raw),confirmed=True)['file_id']
    def analysis(self,**kwargs):
        value=dict(kind='analysis',record_id='r1',item_id='',expected_revision=0,reason='Initial',
            confirmed=True,title='Peak area',method='Integration',software='Fixture 1',parameters='None',
            result='2',conclusion='Unverified',inputs=[self.a],outputs=[self.b],origin='manual')
        value.update(kwargs)
        return save(self.store,value)
    def test_analysis_versions(self):
        a=self.analysis()
        b=self.analysis(item_id=a['item_id'],expected_revision=1,result='3',reason='Correction')
        self.assertEqual(b['revision'],2)
        item=read(self.store,'r1')['items'][0]
        self.assertEqual(item['history'][0]['result'],'2')
        self.assertEqual(item['current']['result'],'3')
        self.assertEqual(item['current']['review_state'],'unverified')
        with self.assertRaises(ValueError):
            self.analysis(item_id=a['item_id'],expected_revision=1)
    def test_annotation(self):
        x=dict(kind='file',record_id='r1',item_id='',expected_revision=0,reason='Classify',
               confirmed=True,file_id=self.a,role='raw',description='Instrument')
        a=save(self.store,x)
        x.update(item_id=a['item_id'],expected_revision=1,description='Corrected label')
        save(self.store,x)
        self.assertEqual(read(self.store,'r1')['items'][0]['history'][0]['description'],'Instrument')
    def test_scope_and_overlap(self):
        for value in (dict(inputs=[self.c]),dict(outputs=[self.a]),dict(inputs=[self.a,self.a])):
            with self.assertRaises(ValueError):
                self.analysis(**value)
        self.assertEqual(read(self.store,'r1')['items'],[])
    def test_archived_read_only(self):
        self.analysis()
        state=self.store.legacy()
        state['data']['records'][0]['_wj_deleted']=True
        self.store.write_legacy(state)
        self.assertTrue(read(self.store,'r1')['archived'])
        with self.assertRaises(ValueError):
            self.analysis()

if __name__=='__main__':
    unittest.main()
