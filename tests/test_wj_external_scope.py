import unittest
from wj_external_scope import lexical_candidate

class ScopeTests(unittest.TestCase):
    def test_default_and_boundary(self):
        roots = [r"D:\Research"]
        self.assertFalse(lexical_candidate(r"D:\Research\a.pdf", roots))
        self.assertTrue(lexical_candidate(r"d:\research\a.PDF", roots, enabled=True))
        self.assertFalse(lexical_candidate(r"D:\Research2\a.pdf", roots, enabled=True))

    def test_unsafe_and_unsupported(self):
        for path in (r"D:\Research\..\a.pdf", r"D:\Research\.ssh\a.txt",
                     r"D:\Research\a.pdf:secret", r"D:\Research\CON.txt",
                     r"D:\Research\a.exe", r"D:\Research\bad.\a.pdf",
                     r"\\host\share\a.pdf"):
            with self.subTest(path=path):
                self.assertFalse(lexical_candidate(path, [r"D:\Research"], enabled=True))

    def test_drive_root_explicit(self):
        self.assertFalse(lexical_candidate(r"D:\a.pdf", ["D:\\"], enabled=True))
        self.assertTrue(lexical_candidate(r"D:\a.pdf", ["D:\\"], enabled=True, allow_drive_root=True))
        self.assertFalse(lexical_candidate(r"D:\AppData\a.pdf", ["D:\\"], enabled=True, allow_drive_root=True))

if __name__ == "__main__":
    unittest.main()
