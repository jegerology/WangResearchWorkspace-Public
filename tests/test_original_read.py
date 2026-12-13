import hashlib
import tempfile
import unittest
from pathlib import Path
from wj_original_read import verified_open

class VerifiedOriginalRead(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name).resolve()/'original'
        self.raw=b'original bytes'
        self.path.write_bytes(self.raw)
        self.sha=hashlib.sha256(self.raw).hexdigest()
    def test_verified_descriptor_supports_range(self):
        with verified_open(self.path,self.sha,len(self.raw)) as f:
            f.seek(3)
            self.assertEqual(f.read(4),self.raw[3:7])
        self.assertTrue(f.closed)
    def test_same_length_tamper_rejected(self):
        self.path.write_bytes(b'x'*len(self.raw))
        with self.assertRaises(ValueError):
            with verified_open(self.path,self.sha,len(self.raw)):self.fail('unverified bytes exposed')
    def test_length_mismatch(self):
        with self.assertRaises(ValueError):
            with verified_open(self.path,self.sha,len(self.raw)+1):self.fail()
    def test_symlink_rejected(self):
        link=self.path.with_name('link')
        try:link.symlink_to(self.path)
        except (OSError,NotImplementedError):self.skipTest('symlink unavailable')
        with self.assertRaises(ValueError):
            with verified_open(link,self.sha,len(self.raw)):self.fail()
    def test_invalid_catalog(self):
        for sha,size in [('x'*64,len(self.raw)),(self.sha,True),(self.sha,0)]:
            with self.assertRaises(ValueError):
                with verified_open(self.path,sha,size):self.fail()

if __name__=='__main__':unittest.main()
