import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from wj_public_lookup import lookup
from wj_plugin_state_store import SelectionStore
from wj_sync_local_fixture import LocalFixture

class Round55(unittest.TestCase):
    def test_metadata(self):
        raw=json.dumps({'status':'ok','message':{'DOI':'10.1234/FIXTURE','title':['Test'],'ISSN':['1234-5679'],'IF':999}}).encode()
        x=lookup({'tool':'crossref_work','doi':'10.1234/fixture'},approved_doi='10.1234/FIXTURE',network_allowed=True,transport=lambda d:raw)
        self.assertEqual(x['metadata']['title'],['Test']); self.assertNotIn('IF',x['metadata']); self.assertFalse(x['saved'])
    def test_scope(self):
        for proposal,allowed in [({'tool':'url','doi':'10.1234/a'},True),({'tool':'crossref_work','doi':'10.1234/b'},True),({'tool':'crossref_work','doi':'10.1234/a'},False),({'tool':'crossref_work','doi':'10.1234/a','pdf':'secret'},True)]:
            with self.assertRaises((ValueError,PermissionError)):
                lookup(proposal,approved_doi='10.1234/a',network_allowed=allowed,transport=lambda d:self.fail('network should not run'))
    def test_mismatched_doi(self):
        with self.assertRaises(ValueError): lookup({'tool':'crossref_work','doi':'10.1234/a'},approved_doi='10.1234/a',network_allowed=True,transport=lambda d:b'{"status":"ok","message":{"DOI":"10.1234/b"}}')
    def test_selection_cas(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'db'; a=SelectionStore(p); b=SelectionStore(p)
            raw=json.dumps(dict(schema='wj.plugin/1',id='wj.official.calc',version='1.0.0',api_min=1,api_max=1,permissions=['calculation.propose'],contributions=[dict(id='entry',slot='calculator',label='Fixture')])).encode()
            args=dict(action='enable',plugin_id='wj.official.calc',expected_generation=0,raw=raw,approved_index={('wj.official.calc','1.0.0'):hashlib.sha256(raw).hexdigest()},granted=['calculation.propose'],confirmed=True)
            self.assertEqual(a.change(**args)['generation'],1); self.assertEqual(a.read(),b.read())
            with self.assertRaises(ValueError): b.change(**args)
            self.assertEqual(SelectionStore(p).read()['generation'],1)
    def test_local_fixture(self):
        with tempfile.TemporaryDirectory() as d:
            f=LocalFixture(d); h=f.publish(b'fixture'); self.assertEqual(f.publish(b'fixture'),h); self.assertEqual(f.read(h),b'fixture')
            (Path(d)/h).write_bytes(b'corrupt')
            with self.assertRaises(ValueError): f.publish(b'fixture')
            with self.assertRaises(ValueError): f.read('../outside')
