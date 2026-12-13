import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile, ZipInfo
from tooling.windows_member import MemberIndex, ordinary_stat, regular_zip_member, validate_name


class WindowsMemberTests(unittest.TestCase):
    def test_normal_resources(self):
        index = MemberIndex()
        for name in ('Wang/Wang.exe', 'Wang/选择工作目录.bat',
                     'Wang/_internal/assets/app.js', 'Wang/_internal/assets/style.css'):
            index.add(name)
        self.assertEqual(validate_name('Wang/_internal/a.dll'), ['Wang', '_internal', 'a.dll'])

    def test_windows_reserved_and_ambiguous_paths(self):
        for leaf in ('CON.txt', 'LPT¹.dll', 'COM1', 'NUL .txt', 'foo. ', 'foo.',
                     'foo ', 'a:b', 'a?b', 'a\\b', 'a\x00b', 'a\x1fb', '..', '.'):
            with self.subTest(leaf=leaf), self.assertRaises(ValueError):
                validate_name('Wang/_internal/' + leaf)

    def test_parent_case_and_unicode_aliases(self):
        for left, right in (('A/x.dll', 'a/y.dll'), ('é/x.dll', 'e\u0301/y.dll'),
                            ('x.dll', 'X.dll')):
            with self.subTest(left=left, right=right):
                index = MemberIndex()
                index.add('Wang/_internal/' + left)
                with self.assertRaises(ValueError):
                    index.add('Wang/_internal/' + right)

    def test_file_parent_collision_both_orders(self):
        for left, right in (('x', 'x/y.dll'), ('x/y.dll', 'x')):
            index = MemberIndex()
            index.add('Wang/_internal/' + left)
            with self.assertRaises(ValueError):
                index.add('Wang/_internal/' + right)

    def test_duplicate_rejected(self):
        index = MemberIndex()
        index.add('Wang/Wang.exe')
        with self.assertRaises(ValueError):
            index.add('Wang/Wang.exe')

    def test_zip_special_members_and_nul_rejected(self):
        for mode in (stat.S_IFLNK, stat.S_IFIFO, stat.S_IFDIR):
            info = ZipInfo('Wang/_internal/object')
            info.external_attr = (mode | 0o600) << 16
            with self.assertRaises(ValueError):
                regular_zip_member(info)
        with self.assertRaises(ValueError):
            regular_zip_member(ZipInfo('Wang/_internal/a\x00b'))
        info = ZipInfo('Wang/_internal/dosdir')
        info.external_attr = 0x10
        with self.assertRaises(ValueError):
            regular_zip_member(info)

    def test_real_zip_aliases_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/'candidate.zip'
            with ZipFile(path, 'w') as z:
                z.writestr('Wang/_internal/A/one.dll', b'fixture')
                z.writestr('Wang/_internal/a/two.dll', b'fixture')
            index = MemberIndex()
            with ZipFile(path) as z:
                first, second = z.infolist()
                index.add(regular_zip_member(first))
                with self.assertRaises(ValueError):
                    index.add(regular_zip_member(second))

    def test_reparse_point_is_not_ordinary(self):
        for mode in (stat.S_IFDIR, stat.S_IFREG):
            self.assertTrue(ordinary_stat(SimpleNamespace(st_mode=mode)))
            self.assertFalse(ordinary_stat(SimpleNamespace(st_mode=mode, st_file_attributes=1024)))
        self.assertFalse(ordinary_stat(SimpleNamespace(st_mode=stat.S_IFLNK)))


if __name__ == '__main__':
    unittest.main()
