import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import Store
from wj_core import asset_path

class DurableFileAdmission(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.store=Store(Path(t.name)/'workspace')

    def test_flush_failure_never_registers_file(self):
        before=self.store.list_files()
        with patch('app.os.fsync',side_effect=OSError('synthetic write failure')):
            with self.assertRaises(OSError):
                self.store.import_file('example.txt',io.BytesIO(b'abc'),3)
        self.assertEqual(self.store.list_files(),before)
        self.assertEqual(Store(self.store.dir).list_files(),before)

    def test_original_persists_and_duplicate_reuses(self):
        raw=b'synthetic original'
        x=self.store.import_file('sample.txt',io.BytesIO(raw),len(raw))
        y=self.store.import_file('sample.txt',io.BytesIO(raw),len(raw))
        self.assertEqual(x['id'],y['id'])
        reopened=Store(self.store.dir)
        r=reopened.file_row(x['id'])
        self.assertEqual(asset_path(reopened.dir,r['sha'],r['name']).read_bytes(),raw)

    def test_new_missing_attachment_rejected_without_revision(self):
        n=self.store.save_note({'title':'synthetic'})
        with self.assertRaises(ValueError):
            self.store.save_note({**n,'attachments':['missing']})
        self.assertEqual(self.store.get_note(n['id']),n)
        self.assertEqual(self.store.history(n['id']),[])
        with self.assertRaises(ValueError):
            self.store.save_note({'title':'invalid','file_id':'missing'})
        x=self.store.import_file('sample.txt',io.BytesIO(b'abc'),3)
        saved=self.store.save_note({**n,'attachments':[x['id']]})
        self.assertEqual(saved['version'],2)
        self.assertEqual(saved['attachments'],[x['id']])

if __name__=='__main__':unittest.main()
