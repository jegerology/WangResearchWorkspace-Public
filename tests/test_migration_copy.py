import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from wj_migration_copy import copy_original, publish_database


class MigrationCopyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.raw = b'original research bytes'
        self.sha = hashlib.sha256(self.raw).hexdigest()
        self.source = self.root / 'source'
        self.source.write_bytes(self.raw)
        self.target = self.root / 'library' / 'attachments' / self.sha
        self.target.parent.mkdir(parents=True)

    def copy(self):
        copy_original(self.root, self.source, self.target, self.sha, len(self.raw))

    def test_verified_copy_and_retry(self):
        self.copy()
        self.copy()
        self.assertEqual(self.source.read_bytes(), self.raw)
        self.assertEqual(self.target.read_bytes(), self.raw)
        self.assertFalse(list(self.root.glob('.wj-migrate-*')))

    def test_corrupt_source_never_published(self):
        self.source.write_bytes(b'x' * len(self.raw))
        with self.assertRaises(ValueError):
            self.copy()
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.root.glob('.wj-migrate-*')))

    def test_corrupt_existing_target_not_overwritten(self):
        self.target.write_bytes(b'keep existing')
        with self.assertRaises(ValueError):
            self.copy()
        self.assertEqual(self.target.read_bytes(), b'keep existing')

    def test_flush_failure_cleans_stage_and_allows_retry(self):
        with patch('wj_migration_copy.os.fsync', side_effect=OSError('synthetic disk error')):
            with self.assertRaises(OSError):
                self.copy()
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.root.glob('.wj-migrate-*')))
        self.copy()
        self.assertEqual(self.target.read_bytes(), self.raw)

    def test_concurrent_publication_preserves_target(self):
        from wj_backup_target import publish_new
        def race(source, target):
            target.write_bytes(b'other writer')
            publish_new(source, target)
        with patch('wj_migration_copy.publish_new', side_effect=race):
            with self.assertRaises(FileExistsError):
                self.copy()
        self.assertEqual(self.target.read_bytes(), b'other writer')
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_symlink_source_refused(self):
        real = self.source.with_name('real')
        self.source.rename(real)
        try:
            self.source.symlink_to(real)
        except (OSError, NotImplementedError):
            self.skipTest('symlinks unavailable')
        with self.assertRaises(ValueError):
            self.copy()
        self.assertFalse(self.target.exists())

    def test_database_publish_does_not_overwrite(self):
        staged = self.root / 'snapshot.db'
        staged.write_bytes(b'synthetic database bytes')
        target = self.root / 'workspace.db'
        target.write_bytes(b'previous database')
        with self.assertRaises(FileExistsError):
            publish_database(staged, target)
        self.assertEqual(target.read_bytes(), b'previous database')
        self.assertEqual(staged.read_bytes(), b'synthetic database bytes')

    def test_database_flush_failure_does_not_publish(self):
        staged = self.root / 'snapshot.db'
        staged.write_bytes(b'synthetic database bytes')
        target = self.root / 'workspace.db'
        with patch('wj_migration_copy.os.fsync', side_effect=OSError('synthetic disk error')):
            with self.assertRaises(OSError):
                publish_database(staged, target)
        self.assertFalse(target.exists())

if __name__ == '__main__':
    unittest.main()
