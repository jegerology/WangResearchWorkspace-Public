import unittest
from test_wj_agenda import Store
from wj_agenda import history

class AgendaHistoryTests(unittest.TestCase):
    def setUp(self):
        self.store=Store()
        self.store.state['tasks'][0].update(status='已完成',date='2026-12-14',project='p2',updated='2026-12-14T10:00:00',
            history=[{'title':'Old assay','date':'2026-12-12','project':'p1','status':'待办','note':'old note','updated':'2026-12-12T08:00:00'}])
    def test_finished_archived_and_old_versions(self):
        rows=history(self.store)['items']
        self.assertEqual(len(rows),5)
        self.assertTrue(any(x['archived'] for x in rows))
        self.assertTrue(any(x['status']=='已完成' for x in rows))
        self.assertTrue(any(not x['current'] and x['title']=='Old assay' for x in rows))
    def test_scope_and_date_per_revision(self):
        x=history(self.store,scope='project',project_id='p1',query='old note',start='2026-12-12',end='2026-12-12')
        self.assertEqual(len(x['items']),1)
        self.assertEqual(x['items'][0]['revision_index'],0)
        self.assertEqual(history(self.store,scope='project',project_id='p2',query='old note')['total'],0)
    def test_history_read_only(self):
        import copy
        before=copy.deepcopy(self.store.state)
        history(self.store)
        self.assertEqual(self.store.state,before)
    def test_pagination(self):
        self.store.state['tasks'] += [{'id':'more'+str(i),'title':'Extra','date':'2026-12-15'} for i in range(45)]
        a=history(self.store)
        b=history(self.store,offset=40)
        self.assertEqual(a['total'],50)
        self.assertEqual(len(a['items']),40)
        self.assertEqual(len(b['items']),10)
        self.assertFalse({x['id'] for x in a['items']} & {x['id'] for x in b['items']})
    def test_reject_invalid_filter(self):
        for args in ({'start':'bad'},{'scope':'project','project_id':'missing'},{'offset':-1},{'query':'x'*201}):
            with self.assertRaises(ValueError):history(self.store,**args)

if __name__=='__main__':unittest.main()
