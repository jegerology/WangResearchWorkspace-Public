"""Real Store regressions; synthetic files only."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import Store,Conflict
from wj_archive_policy import read,save
from wj_core import workspace_restore

class ArchivePolicyStoreTests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root=Path(td.name)
        self.store=Store(self.root/'workspace')
    def test_import_setting_persists_and_does_not_remove_existing_assets(self):
        data=b'0123456789'
        saved=self.store.import_file('original.txt',io.BytesIO(data),len(data))
        save(self.store,{'expected_revision':0,'max_file_bytes':4},Conflict)
        with self.assertRaises(ValueError):
            self.store.import_file('too-long.txt',io.BytesIO(b'12345'),5)
        self.assertIsNotNone(self.store.file_row(saved['id']))
        self.store=Store(self.store.dir)
        self.assertEqual(read(self.store)['max_file_bytes'],4)
        save(self.store,{'expected_revision':1,'max_file_bytes':0},Conflict)
        other=self.store.import_file('second.txt',io.BytesIO(b'longer than four'),16)
        self.assertIsNotNone(self.store.file_row(other['id']))
        archive=self.root/'policy.zip'
        self.store.backup(archive)
        restored=Store(workspace_restore(archive,self.root/'restored'))
        self.assertEqual(read(restored),{'revision':2,'max_file_bytes':0})
        self.assertEqual(len(restored.list_files()),2)
    def test_interrupted_or_low_space_upload_keeps_existing_catalog(self):
        old=self.store.import_file('original.txt',io.BytesIO(b'old'),3)
        save(self.store,{'expected_revision':0,'max_file_bytes':0},Conflict)
        with self.assertRaises(ValueError):
            self.store.import_file('interrupted.txt',io.BytesIO(b'a'),9)
        with patch('app.ensure_archive_space',side_effect=ValueError('synthetic disk pressure')):
            with self.assertRaises(ValueError):
                self.store.import_file('low-space.txt',io.BytesIO(b'new'),3)
        self.assertEqual(len(self.store.list_files()),1)
        self.assertIsNotNone(self.store.file_row(old['id']))
if __name__=='__main__':unittest.main()
