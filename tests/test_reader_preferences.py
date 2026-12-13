import json
import unittest
from test_wj_ui_preferences import Store
from pathlib import Path
from tempfile import TemporaryDirectory
from wj_ui_preferences import READER_KEY,READER_DEFAULTS,read_reader,save_reader,read,DEFAULTS

class ReaderPreferences(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name)/'fixture.db'
        self.store=Store(self.path)

    def test_roundtrip_and_separate_display_revision(self):
        self.assertEqual(read_reader(self.store),{'revision':0,'values':READER_DEFAULTS})
        v={**READER_DEFAULTS,'mode':'double','zoom':127,'left':421,'rightOpen':False}
        self.assertEqual(save_reader(self.store,{'expected_revision':0,'values':v})['revision'],1)
        self.assertEqual(read_reader(Store(self.path))['values'],v)
        self.assertEqual(read(self.store),{'revision':0,'values':DEFAULTS})
        with self.assertRaises(ValueError):save_reader(self.store,{'expected_revision':0,'values':READER_DEFAULTS})
        self.assertEqual(read_reader(self.store)['values'],v)

    def test_invalid_and_corrupt_never_overwrite(self):
        for k,v in [('left',601),('right',True),('zoom',49),('mode','script'),('quality','9000'),('leftOpen',1)]:
            with self.assertRaises(ValueError):
                save_reader(self.store,{'expected_revision':0,'values':{**READER_DEFAULTS,k:v}})
        with self.store.connect() as c:c.execute('INSERT INTO meta VALUES(?,?)',(READER_KEY,'broken'))
        with self.assertRaises(ValueError):save_reader(self.store,{'expected_revision':0,'values':READER_DEFAULTS})
        with self.store.connect() as c:self.assertEqual(c.execute('SELECT value FROM meta WHERE key=?',(READER_KEY,)).fetchone()[0],'broken')

if __name__=='__main__':unittest.main()
