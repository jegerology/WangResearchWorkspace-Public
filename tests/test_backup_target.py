import tempfile
import unittest
from pathlib import Path
from wj_backup_target import admit_target, publish_new

class BackupTargetTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.parent=Path(t.name).resolve()
        self.root=self.parent/'workspace'
        self.root.mkdir()
        (self.root/'backups').mkdir()
        (self.root/'projects').mkdir()

    def test_allowed_new_targets(self):
        for p in (self.root/'backups'/'new.zip',self.parent/'external.zip'):
            self.assertEqual(admit_target(self.root,p),p)
            self.assertFalse(p.exists())

    def test_reject_all_other_workspace_paths(self):
        for name in ('database/workspace.zip','library/file.zip','settings/config.zip','projects/data.zip','exports/paper.zip','logs/diagnostic.zip','root.zip'):
            with self.subTest(name=name),self.assertRaises(ValueError):
                admit_target(self.root,self.root/name)

    def test_never_replace_existing_external_file(self):
        p=self.parent/'existing.zip'
        p.write_bytes(b'original')
        with self.assertRaises(FileExistsError):
            admit_target(self.root,p)
        self.assertEqual(p.read_bytes(),b'original')

    def test_dangling_symlink_is_existing_target(self):
        p=self.parent/'link.zip'
        try:p.symlink_to(self.parent/'missing.zip')
        except (OSError,NotImplementedError):self.skipTest('symlink unavailable')
        with self.assertRaises(FileExistsError):admit_target(self.root,p)
        self.assertTrue(p.is_symlink())

    def test_publication_collision_preserves_both(self):
        src=self.parent/'staged'
        dest=admit_target(self.root,self.parent/'race.zip')
        src.write_bytes(b'verified archive')
        dest.write_bytes(b'concurrent file')
        with self.assertRaises(FileExistsError):publish_new(src,dest)
        self.assertEqual(src.read_bytes(),b'verified archive')
        self.assertEqual(dest.read_bytes(),b'concurrent file')

    def test_new_publication(self):
        src=self.parent/'staged'
        dest=self.parent/'new.zip'
        src.write_bytes(b'verified archive')
        publish_new(src,admit_target(self.root,dest))
        self.assertEqual(dest.read_bytes(),b'verified archive')

    def test_bad_suffix(self):
        with self.assertRaises(ValueError):admit_target(self.root,self.parent/'data.db')

if __name__=='__main__':unittest.main()
