import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from app import Store
from wj_core import _database_assets, workspace_restore, DB_MEMBER
from wj_upgrade import CURRENT_SCHEMA, FENCE

class RestoreSchemaAdmission(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=Store(self.root/'workspace')

    def snapshot(self,name):
        p=self.root/name
        with closing(sqlite3.connect(self.store.db)) as src, closing(sqlite3.connect(p)) as dst:
            src.backup(dst)
        return p

    def test_supported_snapshot_and_roundtrip(self):
        _database_assets(self.snapshot('good.db'))
        archive=self.root/'backup.zip'
        self.store.backup(archive)
        restored=workspace_restore(archive,self.root/'restored')
        self.assertEqual(Store(restored).legacy(),self.store.legacy())

    def test_unknown_epoch_rejected(self):
        p=self.snapshot('future.db')
        with closing(sqlite3.connect(p)) as c, c:c.execute('PRAGMA user_version=999')
        with self.assertRaisesRegex(ValueError,'999'):_database_assets(p)

    def test_missing_fence_rejected(self):
        p=self.snapshot('unfenced.db')
        with closing(sqlite3.connect(p)) as c, c:c.execute('DROP TRIGGER '+FENCE)
        with self.assertRaises(ValueError):_database_assets(p)

    def test_incomplete_core_table_rejected(self):
        p=self.snapshot('missing.db')
        with closing(sqlite3.connect(p)) as c, c:
            c.execute('ALTER TABLE notes RENAME TO old_notes')
            c.execute('CREATE TABLE notes(id TEXT)')
        with self.assertRaises(ValueError):_database_assets(p)

    def test_epoch_zero_rollback_still_allowed(self):
        p=self.snapshot('previous.db')
        with closing(sqlite3.connect(p)) as c, c:
            c.execute('DROP TRIGGER '+FENCE)
            c.execute('PRAGMA user_version=0')
        _database_assets(p)

if __name__=='__main__':unittest.main()
