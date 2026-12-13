import tempfile
import sqlite3
import threading
import unittest
from pathlib import Path
from contextlib import contextmanager
from unittest.mock import patch
from collections import namedtuple
from wj_archive_policy import read,save,admit,ensure_space,DEFAULT_LIMIT,FREE_RESERVE,MAX_REPRESENTABLE

class Conflict(Exception):pass
class FixtureStore:
    def __init__(self,path):
        self.dir=Path(path)
        self.lock=threading.RLock()
        self.db=self.dir/'policy.db'
        with self.connect() as c:c.execute('CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.db)
        try:
            with c:yield c
        finally:c.close()

class ArchivePolicyTests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.store=FixtureStore(td.name)
    def test_default_limit(self):
        self.assertEqual(read(self.store),{'revision':0,'max_file_bytes':DEFAULT_LIMIT})
        with self.assertRaises(ValueError):admit(self.store,DEFAULT_LIMIT+1)
    def test_unlimited_still_checks_disk(self):
        save(self.store,{'expected_revision':0,'max_file_bytes':0},Conflict)
        size=DEFAULT_LIMIT+1
        usage=namedtuple('Usage','total used free')
        with patch('wj_archive_policy.shutil.disk_usage',return_value=usage(10**13,0,10**13)):
            admit(self.store,size)
        with patch('wj_archive_policy.shutil.disk_usage',return_value=usage(10**13,0,size)):
            with self.assertRaises(ValueError):admit(self.store,size)
    def test_custom_limit_and_restart(self):
        save(self.store,{'expected_revision':0,'max_file_bytes':100},Conflict)
        self.assertEqual(read(self.store),{'revision':1,'max_file_bytes':100})
        with patch('wj_archive_policy.ensure_space'):
            admit(self.store,100)
        with self.assertRaises(ValueError):admit(self.store,101)
    def test_conflict_and_invalid_inputs_do_not_overwrite(self):
        save(self.store,{'expected_revision':0,'max_file_bytes':123},Conflict)
        with self.assertRaises(Conflict):save(self.store,{'expected_revision':0,'max_file_bytes':0},Conflict)
        for v in (True,-1,1.5,'0',MAX_REPRESENTABLE+1):
            with self.assertRaises(ValueError):save(self.store,{'expected_revision':1,'max_file_bytes':v},Conflict)
        self.assertEqual(read(self.store)['max_file_bytes'],123)
    def test_corrupt_policy_fails_closed(self):
        with self.store.connect() as c:c.execute('INSERT INTO meta VALUES(?,?)',('wj_archive_policy_v1','bad'))
        with self.assertRaises(ValueError):read(self.store)
        with self.assertRaises(ValueError):save(self.store,{'expected_revision':0,'max_file_bytes':0},Conflict)
    def test_empty_and_unrepresentable_size_rejected(self):
        for size in (0,-1,True,MAX_REPRESENTABLE+1):
            with self.assertRaises(ValueError):admit(self.store,size)
    def test_exact_disk_reserve(self):
        usage=namedtuple('Usage','total used free')
        with patch('wj_archive_policy.shutil.disk_usage',return_value=usage(10**10,0,FREE_RESERVE+10)):
            ensure_space(self.store.dir,10)
            with self.assertRaises(ValueError):ensure_space(self.store.dir,11)
if __name__=='__main__':unittest.main()
