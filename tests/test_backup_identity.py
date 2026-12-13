import hashlib
import unittest
from wj_backup_identity import directory_parts, require_address


class BackupIdentityTests(unittest.TestCase):
    def directory(self, name):
        def check(path):
            parts = path.split('/')
            if any(p in ('', '.', '..') for p in parts):
                raise ValueError('invalid path')
            return parts
        return directory_parts(name, {'pdf', 'images', 'attachments', 'notes', 'scripts'}, check)

    def test_managed_directory_types(self):
        for name in ('library', 'library/pdf', 'library/images', 'exports', 'projects', 'exports/figures/empty', 'projects/科研/空目录'):
            with self.subTest(name=name):
                self.assertEqual(self.directory(name), name.split('/'))

    def test_reserved_file_paths_cannot_be_directories(self):
        for name in ('database/workspace.db', 'settings/workspace.json', '.wj-backup.json', '恢复说明.txt',
                     'library/attachments/'+'a'*64, 'library/unknown', 'settings', 'logs', 'database'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.directory(name)

    def test_project_directory_uses_existing_path_validator(self):
        for name in ('projects/../settings', 'exports//empty', 'projects/./x'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.directory(name)

    def test_library_identity_is_independent_of_manifest(self):
        expected = hashlib.sha256(b'original').hexdigest()
        actual = hashlib.sha256(b'modified').hexdigest()
        require_address('library/attachments/'+expected, expected)
        with self.assertRaises(ValueError):
            require_address('library/attachments/'+expected, actual)

    def test_non_library_assets_are_not_content_addressed(self):
        for name in ('projects/notes.txt', 'exports/figures/figure.svg', 'database/workspace.db', 'settings/workspace.json'):
            require_address(name, 'a'*64)


if __name__ == '__main__':
    unittest.main()
