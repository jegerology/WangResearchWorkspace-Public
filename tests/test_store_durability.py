import tempfile
import unittest
from pathlib import Path
from app import Store

class StoreDurability(unittest.TestCase):
    def test_full_sync_on_each_connection(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'workspace')
            for _ in range(2):
                with s.connect() as c:
                    self.assertEqual(c.execute('PRAGMA synchronous').fetchone()[0],2)
                    self.assertEqual(c.execute('PRAGMA journal_mode').fetchone()[0],'wal')
            n=s.save_note({'title':'local durability fixture','body':'saved'})
            self.assertEqual(Store(s.dir).get_note(n['id']),n)

if __name__=='__main__':unittest.main()
