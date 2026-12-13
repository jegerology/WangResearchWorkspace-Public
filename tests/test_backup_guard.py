import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from wj_backup_guard import inventory, managed_files, confirm_inventory

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

class BackupTreeGuard(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root / 'projects' / '实验' / 'result.txt'
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(b'original')
        (self.root / 'exports').mkdir()

    def records(self):
        return {'projects/实验/result.txt': {'size': self.file.stat().st_size,
                                              'sha256': digest(self.file)}}

    def test_stable_inventory_and_unicode_path(self):
        before = inventory(self.root)
        self.assertEqual(managed_files(before), ['projects/实验/result.txt'])
        confirm_inventory(self.root, before, self.records(), digest)

    def test_changed_content_rejected(self):
        before, manifest = inventory(self.root), self.records()
        self.file.write_bytes(b'changed!')
        with self.assertRaises(ValueError):
            confirm_inventory(self.root, before, manifest, digest)

    def test_new_file_rejected(self):
        before, manifest = inventory(self.root), self.records()
        (self.root / 'exports' / 'new.txt').write_bytes(b'new')
        with self.assertRaises(ValueError):
            confirm_inventory(self.root, before, manifest, digest)

    def test_missing_record_rejected(self):
        with self.assertRaises(ValueError):
            confirm_inventory(self.root, inventory(self.root), {}, digest)

    def test_wrong_hash_rejected_even_with_stable_stats(self):
        manifest = self.records()
        manifest['projects/实验/result.txt']['sha256'] = '0' * 64
        with self.assertRaises(ValueError):
            confirm_inventory(self.root, inventory(self.root), manifest, digest)

    def test_absent_legacy_tree_is_explicit(self):
        (self.root / 'exports').rmdir()
        self.assertIsNone(inventory(self.root)['exports'])

    def test_symlink_rejected(self):
        link = self.root / 'exports' / 'linked.txt'
        try:
            link.symlink_to(self.file)
        except (OSError, NotImplementedError):
            self.skipTest('symlink not available')
        with self.assertRaises(ValueError):
            inventory(self.root)

if __name__ == '__main__':
    unittest.main()
