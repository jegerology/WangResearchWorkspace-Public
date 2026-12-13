import hashlib
import json
import unittest
from wj_plugin_catalog import catalog


def fixture(plugin, version="1.0.0", slot="calculator",
            permission="calculation.propose"):
    raw = json.dumps(dict(schema="wj.plugin/1", id=plugin, version=version,
        api_min=1, api_max=1, permissions=[permission],
        contributions=[dict(id="entry", slot=slot, label="Synthetic entry")])).encode()
    pin = (plugin, version, hashlib.sha256(raw).hexdigest())
    return raw, pin, permission


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.a = fixture("wj.official.calc")
        self.b = fixture("wj.official.reader", slot="reader", permission="knowledge.read")
        self.c = fixture("wj.official.calc", version="1.1.0")
        self.index = {pin[:2]: pin[2] for _, pin, _ in (self.a, self.b, self.c)}
        self.grants = {pin: [perm] for _, pin, perm in (self.a, self.b)}
        self.selected = {pin[0]: pin[1:] for _, pin, _ in (self.a, self.b)}

    def view(self, **changes):
        opts = dict(approved_index=self.index, selected=self.selected, grants=self.grants)
        return catalog([x[0] for x in (self.a, self.b, self.c)], **(opts | changes))

    def test_two_namespaced_entries(self):
        out = self.view()
        self.assertFalse(out["execution_enabled"])
        self.assertEqual([(x["plugin_id"], x["id"]) for x in out["contributions"]],
                         [("wj.official.calc", "entry"), ("wj.official.reader", "entry")])

    def test_disable_and_permission_revocation(self):
        self.assertEqual(len(self.view(selected={})["contributions"]), 0)
        out = self.view(grants={})
        self.assertEqual(out["contributions"], [])
        self.assertEqual({x["state"] for x in out["plugins"]}, {"permission-required"})

    def test_upgrade_is_not_implicitly_granted(self):
        pin = self.c[1]
        out = self.view(selected={pin[0]: pin[1:]})
        self.assertEqual(out["plugins"][0]["state"], "permission-required")
        self.assertEqual(out["contributions"], [])
        out = self.view(selected={pin[0]: pin[1:]}, grants={pin: [self.c[2]]})
        self.assertEqual(out["contributions"][0]["version"], "1.1.0")
        self.assertEqual(self.view()["contributions"][0]["version"], "1.0.0")

    def test_revoked_index_and_wrong_hash(self):
        self.assertEqual(self.view(approved_index={})["contributions"], [])
        out = self.view(selected={self.a[1][0]: ("1.0.0", "0"*64)})
        self.assertEqual(out["plugins"][0]["state"], "missing")

    def test_duplicate_pin_rejected(self):
        with self.assertRaises(ValueError):
            catalog([self.a[0], self.a[0]], approved_index=self.index,
                    selected=self.selected, grants=self.grants)

    def test_incompatible_api(self):
        out = self.view(host_api=2)
        self.assertEqual(out["contributions"], [])
        self.assertEqual({x["state"] for x in out["plugins"]}, {"incompatible"})
