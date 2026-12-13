import sqlite3
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from wj_ui_preferences import KEY,DEFAULTS,read,save

class Store:
    def __init__(self,path):
        self.path=path
        self.lock=threading.RLock()
        with self.connect() as c:c.execute('CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.path)
        try:
            with c:yield c
        finally:c.close()

class PreferencesTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'fixture.db'
        self.store=Store(self.path)
    def test_defaults_persist_reset(self):
        self.assertEqual(read(self.store),{'revision':0,'values':DEFAULTS})
        value={**DEFAULTS,'text_size':'large','density':'compact'}
        self.assertEqual(save(self.store,{'expected_revision':0,'values':value})['revision'],1)
        reopened=Store(self.path)
        self.assertEqual(read(reopened)['values'],value)
        self.assertEqual(save(reopened,{'expected_revision':1,'values':DEFAULTS})['revision'],2)
        self.assertEqual(read(self.store)['values'],DEFAULTS)
    def test_stale_and_noop(self):
        self.assertEqual(save(self.store,{'expected_revision':0,'values':DEFAULTS})['revision'],0)
        save(self.store,{'expected_revision':0,'values':{**DEFAULTS,'reduce_motion':True}})
        with self.assertRaises(ValueError):save(self.store,{'expected_revision':0,'values':DEFAULTS})
        self.assertTrue(read(self.store)['values']['reduce_motion'])
    def test_reject_extra_or_privileged_fields(self):
        for value in ({**DEFAULTS,'network':True},{**DEFAULTS,'reduce_motion':1},{**DEFAULTS,'density':'unknown'}):
            with self.assertRaises(ValueError):save(self.store,{'expected_revision':0,'values':value})
        self.assertEqual(read(self.store)['revision'],0)
    def test_legacy_preferences_migrate_read_without_write(self):
        import json
        old={'revision':2,'values':{'text_size':'large','reading_width':'standard','density':'comfortable','reduce_motion':False}}
        raw=json.dumps(old)
        with self.store.connect() as c:c.execute('INSERT INTO meta VALUES(?,?)',(KEY,raw))
        x=read(self.store)
        self.assertEqual(x['revision'],2)
        self.assertEqual(x['values']['theme'],'system')
        self.assertEqual(x['values']['text_size'],'large')
        with self.store.connect() as c:self.assertEqual(c.execute('SELECT value FROM meta WHERE key=?',(KEY,)).fetchone()[0],raw)
        y=save(self.store,{'expected_revision':2,'values':{**x['values'],'theme':'dark','zoom':'125'}})
        self.assertEqual(y['revision'],3)
        self.assertEqual(read(self.store)['values']['zoom'],'125')
    def test_bad_visual_values(self):
        for key,value in [('theme','unknown'),('zoom','10'),('surface_opacity','0')]:
            with self.assertRaises(ValueError):save(self.store,{'expected_revision':0,'values':{**DEFAULTS,key:value}})
    def test_corruption_not_overwritten(self):
        with self.store.connect() as c:c.execute('INSERT INTO meta VALUES(?,?)',(KEY,'broken'))
        with self.assertRaises(ValueError):read(self.store)
        with self.assertRaises(ValueError):save(self.store,{'expected_revision':0,'values':DEFAULTS})
        with self.store.connect() as c:self.assertEqual(c.execute('SELECT value FROM meta WHERE key=?',(KEY,)).fetchone()[0],'broken')

    def test_previous_seven_fields_and_typography_roundtrip(self):
        import json
        old={k:v for k,v in DEFAULTS.items() if k not in ('font_family','line_spacing','font_px','line_height_pct','reading_width_px','control_padding_pct')}
        raw=json.dumps({'revision':4,'values':old})
        with self.store.connect() as c:c.execute('INSERT INTO meta VALUES(?,?)',(KEY,raw))
        self.assertEqual(read(self.store),{'revision':4,'values':DEFAULTS})
        with self.store.connect() as c:self.assertEqual(c.execute('SELECT value FROM meta WHERE key=?',(KEY,)).fetchone()[0],raw)
        values={**DEFAULTS,'font_family':'serif','line_spacing':'relaxed','text_size':'huge'}
        self.assertEqual(save(self.store,{'expected_revision':4,'values':values})['revision'],5)
        self.assertEqual(read(Store(self.path))['values'],values)
        for k,v in [('font_family','url(https://example.invalid)'),('line_spacing','invalid'),('text_size','999')]:
            with self.assertRaises(ValueError):save(self.store,{'expected_revision':5,'values':{**values,k:v}})
        self.assertEqual(read(self.store)['values'],values)

    def test_fine_grained_values_and_previous_nine_fields(self):
        import json
        from wj_ui_preferences import TYPOGRAPHY_FIELDS
        old={'revision':2,'values':{k:DEFAULTS[k] for k in TYPOGRAPHY_FIELDS}}
        raw=json.dumps(old)
        with self.store.connect() as c:c.execute('INSERT INTO meta VALUES(?,?)',(KEY,raw))
        self.assertEqual(read(self.store)['values'],DEFAULTS)
        values={**DEFAULTS,'font_px':'19','line_height_pct':'173','reading_width_px':'1375','zoom':'117','surface_opacity':'73','control_padding_pct':'92'}
        self.assertEqual(save(self.store,{'expected_revision':2,'values':values})['values'],values)
        self.assertEqual(read(Store(self.path))['values'],values)
        for key,value in [('font_px','33'),('font_px','1e1'),('zoom','201'),('surface_opacity','59'),('reading_width_px','auto;'),('line_height_pct',True),('control_padding_pct','060')]:
            with self.assertRaises(ValueError):save(self.store,{'expected_revision':3,'values':{**values,key:value}})
        self.assertEqual(read(self.store)['revision'],3)

if __name__=='__main__':unittest.main()
