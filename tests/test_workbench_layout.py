import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from contextlib import contextmanager
from wj_workbench_layout import read, save, key

class Conflict(Exception): pass

class Store:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        with self.connect() as c:
            c.execute('CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.path)
        try:
            with c: yield c
        finally: c.close()

class WorkbenchLayoutTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.store = Store(Path(t.name)/'fixture.db')
        self.shell = dict(left=True, right=False, leftWidth=238, rightWidth=240)
        self.home = dict(views=[dict(id=i,title=i,cards=['agenda'],hidden=False) for i in ('all','research','schedule','personal')],active='all')
    def put(self, scope, values, rev=0):
        return save(self.store, dict(scope=scope, expected_revision=rev, values=values), Conflict)
    def test_empty_and_reopen(self):
        self.assertEqual(read(self.store,'desk'),dict(revision=0,values=None))
        state=self.put('desk',self.shell)
        self.assertEqual(read(Store(self.store.path),'desk'),state)
        self.assertEqual(self.put('desk',self.shell,1),state)
    def test_independent_scopes_and_conflict(self):
        state=self.put('desk',self.shell)
        self.put('research',{**self.shell,'leftWidth':420})
        with self.assertRaises(Conflict): self.put('desk',{**self.shell,'right':True})
        self.assertEqual(read(self.store,'desk'),state)
    def test_home_order_and_custom_view(self):
        self.home['views'].reverse()
        ident='v-'+'a'*32
        self.home['views'].append(dict(id=ident,title='科研学习',cards=['topics','ai'],hidden=False))
        self.home['active']=ident
        self.assertEqual(self.put('home',self.home)['values'],self.home)
        self.assertEqual(read(Store(self.store.path),'home')['values'],self.home)
    def test_invalid_shell_and_scope(self):
        for values in ({**self.shell,'leftWidth':True},{**self.shell,'rightWidth':421},{**self.shell,'focus':True}):
            with self.assertRaises(ValueError): self.put('desk',values)
        with self.assertRaises(ValueError): self.put('permissions',self.shell)
        self.assertEqual(read(self.store,'desk')['revision'],0)
    def test_invalid_home_keeps_previous(self):
        state=self.put('home',self.home)
        for values in ({**self.home,'active':'missing'}, {**self.home,'views':self.home['views'][:3]},
                       {**self.home,'views':self.home['views']+[self.home['views'][0]]},
                       {**self.home,'views':[{**self.home['views'][0],'cards':['secret']},*self.home['views'][1:]]}):
            with self.assertRaises(ValueError): self.put('home',values,1)
        self.assertEqual(read(self.store,'home'),state)
    def test_corruption_refuses_overwrite(self):
        with self.store.connect() as c: c.execute('INSERT INTO meta VALUES(?,?)',(key('desk'),'bad'))
        with self.assertRaises(ValueError): read(self.store,'desk')
        with self.assertRaises(ValueError): self.put('desk',self.shell)
        with self.store.connect() as c: self.assertEqual(c.execute('SELECT value FROM meta').fetchone()[0],'bad')

if __name__=='__main__': unittest.main()
