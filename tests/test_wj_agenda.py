import unittest
import threading
from wj_agenda import snapshot

class Store:
    def __init__(self):
        self.lock=threading.RLock()
        self.state={'schema':8,'records':[],'methodEdits':{},'researchPlans':[],
            'projects':[{'id':'p1','name':'Research'},{'id':'p2','name':'Other'}],
            'tasks':[{'id':'t1','title':'Assay','date':'2026-12-12','project':'p1','start':'09:00','status':'待办','note':'secret'},
                     {'id':'t2','title':'Personal','date':'2026-12-12','project':''},
                     {'id':'t3','title':'Other','date':'2026-12-13','project':'p2'},
                     {'id':'t4','title':'Archived','date':'2026-12-12','_wj_deleted':True}]}
    def legacy(self):return {'rev':5,'data':self.state}

class AgendaTests(unittest.TestCase):
    def setUp(self):self.store=Store()
    def test_scope_and_no_private_note(self):
        x=snapshot(self.store,'2026-12-12','2026-12-12','project','p1')
        self.assertEqual([t['id'] for t in x['items']],['t1'])
        self.assertNotIn('note',x['items'][0])
        self.assertEqual(x['rev'],5)
        self.assertEqual(x['digest'],snapshot(self.store,'2026-12-12','2026-12-12','project','p1')['digest'])
    def test_unassigned_and_all(self):
        x=snapshot(self.store,'2026-12-12','2026-12-13','unassigned')
        self.assertEqual([t['id'] for t in x['items']],['t2'])
        x=snapshot(self.store,'2026-12-12','2026-12-13','all')
        self.assertEqual([t['id'] for t in x['items']],['t1','t2','t3'])
    def test_bad_range_scope_and_project(self):
        for args in [('2026-12-12','2027-02-01','all',''),('2026-12-13','2026-12-12','all',''),
                     ('bad','2026-12-12','all',''),('2026-12-12','2026-12-12','project','missing'),
                     ('2026-12-12','2026-12-12','all','p1')]:
            with self.assertRaises(ValueError):snapshot(self.store,*args)
    def test_digest_changes(self):
        x=snapshot(self.store,'2026-12-12','2026-12-12','all')
        self.store.state['tasks'][0]['title']='changed'
        self.assertNotEqual(x['digest'],snapshot(self.store,'2026-12-12','2026-12-12','all')['digest'])

if __name__=='__main__':unittest.main()
