import hashlib
import json
import unittest
from wj_plugin_lifecycle import transition

ID = 'wj.official.calc'
def manifest(version):
    return json.dumps(dict(schema='wj.plugin/1',id=ID,version=version,api_min=1,api_max=1,
        permissions=['calculation.propose'],contributions=[dict(id='entry',slot='calculator',label='Fixture')])).encode()

class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.old,self.new = manifest('1.0.0'),manifest('2.0.0')
        self.index = {(ID,v):hashlib.sha256(raw).hexdigest() for v,raw in [('1.0.0',self.old),('2.0.0',self.new)]}
        self.empty = dict(generation=0,selected={},previous={})
    def change(self,s,action,raw=None,**overrides):
        return transition(s,**(dict(action=action,plugin_id=ID,expected_generation=s['generation'],raw=raw,
            approved_index=self.index,granted=['calculation.propose'],confirmed=True)|overrides))
    def test_enable_upgrade_rollback_disable(self):
        a=self.change(self.empty,'enable',self.old)
        b=self.change(a,'upgrade',self.new)
        c=self.change(b,'rollback',self.old)
        d=self.change(c,'disable')
        self.assertEqual(c['selected'],a['selected'])
        self.assertEqual(d['selected'],{})
        self.assertEqual(d['generation'],4)
        self.assertEqual(self.empty['selected'],{})
    def test_stale_and_unconfirmed(self):
        for opts in ({'expected_generation':1},{'confirmed':False}):
            with self.assertRaises(ValueError): self.change(self.empty,'enable',self.old,**opts)
    def test_rollback_needs_current_grants_and_trust(self):
        b=self.change(self.change(self.empty,'enable',self.old),'upgrade',self.new)
        for opts in ({'approved_index':{}},{'granted':[]},{'host_api':2}):
            with self.assertRaises(ValueError): self.change(b,'rollback',self.old,**opts)
    def test_no_downgrade_or_unrecorded_rollback(self):
        a=self.change(self.empty,'enable',self.new)
        for action in ('upgrade','rollback'):
            with self.assertRaises(ValueError): self.change(a,action,self.old)
