"""Synthetic tests for workflow links and named calculations."""
from pathlib import Path
import tempfile
import unittest

from app import Conflict, Store
from wj_recovery import calculator, perform, scoped


class Advanced(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'测试资料')
        self.rev=0

    def write(self,action='save',**args):
        out=perform(self.store,{'rev':self.rev,'action':action,**args},Conflict)
        self.rev=out['rev']
        return out

    def create(self,kind,**kwargs):
        out=self.write(kind=kind,id='',values=kwargs)
        return out['tables'][kind][-1]

    def test_catalog_integrity_wrapping_and_no_export_link_leaks(self):
        p=self.create('projects',name='Synthetic project')
        inv=self.create('inventory',name='Synthetic item',lot='LOT 9',quantity='4 units',expiry='2030-12-31')
        rec=self.create('records',title='Synthetic ELN',date='2026-12-11')
        one=self.create('samples',name='Parent',date='2026-12-10',code='R-1',project=p['id'])
        two=self.create('samples',name='Child',date='2026-12-11',code='R-2',
                        parent=one['id'],record=rec['id'],inventory_id=inv['id'])
        for kind,ident,values in [
            ('samples',one['id'],{'parent':two['id']}),
            ('samples',two['id'],{'parent':two['id']}),
            ('samples',two['id'],{'record':'never-existed'}),
            ('samples',two['id'],{'inventory_id':'never-existed'}),
            ('samples',two['id'],{'code':' r-1 '}),
            ('inventory',inv['id'],{'expiry':'2026-02-30'}),
        ]:
            with self.subTest(values=values),self.assertRaises(ValueError):
                self.write(kind=kind,id=ident,values=values)
        self.assertEqual(self.store.legacy()['rev'],5)
        self.write('archive',kind='samples',id=one['id'])
        state=self.store.legacy()['data']
        self.assertEqual(state['samples'][1]['parent'],one['id'])
        self.assertEqual(scoped(state,[{'kind':'samples','id':two['id'],'fields':['name']}]),
                         [{'kind':'样品档案','fields':[('名称','Child')]}])

    def test_plan_copy_calendar_and_archived_project(self):
        p=self.create('projects',name='Synthetic planning')
        t=self.create('researchTemplates',title='From Template',project=p['id'],duration='3',criteria='Fixture only')
        with self.assertRaises(ValueError):self.write('apply_template',id=t['id'],date='2028-02-28',confirm=False)
        out=self.write('apply_template',id=t['id'],date='2028-02-28',confirm=True)
        m=out['tables']['researchPlans'][0]
        self.assertEqual(m['end'],'2028-03-01')
        self.assertEqual(m['criteria'],'Fixture only')
        out=self.write('add_plan_calendar',id=m['id'],confirm=True)
        self.assertEqual(out['tables']['tasks'][0]['date'],'2028-02-28')
        with self.assertRaises(ValueError):self.write('add_plan_calendar',id=m['id'],confirm=True)
        self.write('archive',kind='projects',id=p['id'])
        with self.assertRaises(ValueError):self.write('apply_template',id=t['id'],date='2028-03-01',confirm=True)

    def test_existing_local_knowledge_metadata_pinned_not_exported(self):
        note=self.store.save_note({'title':'Synthetic-note-title','body':'PRIVATE-BODY'})
        out=self.write(kind='records',id='',values={'title':'ELN','date':'2026-12-11'},knowledge_ids=[note['id']])
        row=out['tables']['records'][0]; noteid=note['id']
        self.assertEqual(row['knowledge'],[{'id':noteid,'title':'Synthetic-note-title','version':1}])
        self.store.save_note({**note,'title':'New title'})
        out=self.write(kind='records',id=row['id'],values={'result':'one'},knowledge_ids=[noteid])
        self.assertEqual(out['tables']['records'][0]['knowledge'][0]['title'],'Synthetic-note-title')
        sel=[{'kind':'records','id':row['id'],'fields':['result']}]
        export=perform(self.store,dict(rev=self.rev,action='export_preview',selection=sel),Conflict)['html']
        self.assertNotIn('PRIVATE-BODY',export)
        self.assertNotIn('note-title',export)
        with self.assertRaises(ValueError):self.write(kind='records',id=row['id'],values={},knowledge_ids=['not-present'])

    def test_advanced_calculators_nominal_and_fail_closed(self):
        table=[
            ('mw_mass',{'molar':2,'ml':500,'mw':70},70),
            ('mass_fraction',{'mg':200,'ml':50},4),
            ('weighted_mean',{'x1':1,'v1':2,'x2':3,'v2':2},2),
            ('rate',{'y0':1,'y1':2,'t0':0,'t1':2},.5),
            ('carrier_volume',{'flow':3,'min':2},6),
            ('linear',{'slope':2,'intercept':1,'response':7},3),
            ('replicate_scale',{'count':4,'per':2,'extra':25},10),
            ('rpm',{'g':111.8,'radius':10},1000),
            ('relative_expression',{'target':20,'reference':17,'control':22,'control_ref':19},0),
            ('curve_efficiency',{'slope':-3.321928094887362},100),
            ('signal_fractions',{'first':3,'second':1},75),
        ]
        for name,args,expected in table:
            with self.subTest(name=name):
                self.assertAlmostEqual(next(iter(calculator(name,args).values())),expected)
                with self.assertRaises(ValueError):
                    calculator(name,{**args,next(iter(args)):'Infinity'})
        for name,args in [('replicate_scale',{'count':1.5,'per':2,'extra':4}),
                          ('linear',{'slope':0,'intercept':1,'response':5}),
                          ('rate',{'t0':1,'t1':1,'y0':0,'y1':6}),
                          ('curve_efficiency',{'slope':0}),('signal_fractions',{'first':0,'second':0}),
                          ('relative_expression',{'target':0,'reference':1800,'control':0,'control_ref':0})]:
            with self.assertRaises(ValueError):calculator(name,args)


if __name__=='__main__':
    unittest.main()
