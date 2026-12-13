"""Regression against the actual Store writer; no private data."""
import tempfile
import unittest
from pathlib import Path
from app import Store, Conflict
from wj_recovery import STATE_JSON_LIMIT, blank

class LegacyWriteAdmission(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/'workspace'
        self.store=Store(self.root)
        self.before=self.store.legacy()

    def test_invalid_state_never_publishes(self):
        for state in ({**blank(),'records':[None]},
                      {**blank(),'tasks':[{'id':'dup'},{'id':'dup'}]},
                      {**blank(),'records':[{'id':'r','history':{}}]},
                      {**blank(),'records':[{'id':'r','notes':'x'*STATE_JSON_LIMIT}]}):
            with self.subTest(kind=type(state['records'][0]).__name__ if state['records'] else 'tasks'):
                with self.assertRaises(ValueError):
                    self.store.write_legacy({'rev':self.before['rev'],'data':state})
                self.assertEqual(self.store.legacy(),self.before)
        self.assertEqual(Store(self.root).legacy(),self.before)

    def test_revision_type_and_stale_revision(self):
        for rev in (True,False,-1,'0',None):
            with self.assertRaises(ValueError):
                self.store.write_legacy({'rev':rev,'data':blank()})
        data=blank()
        result=self.store.write_legacy({'rev':self.before['rev'],'data':data})
        with self.assertRaises(Conflict):
            self.store.write_legacy({'rev':self.before['rev'],'data':data})
        self.assertEqual(Store(self.root).legacy(),{'rev':result['rev'],'data':data})

if __name__=='__main__':unittest.main()
