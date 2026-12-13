"""Actual Store backup/restore regressions; synthetic workspaces only."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import Store
import wj_core

class BackupPublication(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.store=Store(self.root/'workspace')
        self.source=self.store.dir/'projects'/'synthetic.txt'
        self.source.write_bytes(b'original')
        self.archive=self.root/'verified.zip'
        self.store.backup(self.archive)

    def test_change_during_archive_preserves_previous_backup(self):
        before=self.archive.read_bytes()
        real=wj_core._add_member
        def change_after_copy(z,manifest,name,source):
            real(z,manifest,name,source)
            if name=='projects/synthetic.txt':
                self.source.write_bytes(b'updated externally')
        next_archive=self.root/'next.zip'
        with patch('wj_core._add_member',side_effect=change_after_copy):
            with self.assertRaises(ValueError):
                self.store.backup(next_archive)
        self.assertFalse(next_archive.exists())
        self.assertEqual(self.archive.read_bytes(),before)
        self.assertEqual(self.source.read_bytes(),b'updated externally')
        restored=wj_core.workspace_restore(self.archive,self.root/'restored')
        self.assertEqual((restored/'projects'/'synthetic.txt').read_bytes(),b'original')

    def test_restore_flush_failure_never_claims_destination(self):
        before=self.archive.read_bytes()
        target=self.root/'unpublished'
        with patch('wj_core.os.fsync',side_effect=OSError('synthetic disk flush failure')):
            with self.assertRaises(OSError):
                wj_core.workspace_restore(self.archive,target)
        self.assertFalse(target.exists())
        self.assertEqual(self.archive.read_bytes(),before)
        self.assertEqual(self.source.read_bytes(),b'original')

    def test_reject_backup_target_inside_managed_tree(self):
        target=self.store.dir/'projects'/'recursive.zip'
        with self.assertRaises(ValueError):
            self.store.backup(target)
        self.assertFalse(target.exists())

    def test_existing_target_never_replaced(self):
        before=self.archive.read_bytes()
        self.source.write_bytes(b'new contents')
        with self.assertRaises(FileExistsError):self.store.backup(self.archive)
        self.assertEqual(self.archive.read_bytes(),before)

if __name__=='__main__':unittest.main()
