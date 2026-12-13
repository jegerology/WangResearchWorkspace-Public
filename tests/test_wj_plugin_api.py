import hashlib
import json
import unittest
from wj_plugin_api import parse, preflight


def sample(**changes):
    return json.dumps(dict(schema="wj.plugin/1", id="wj.official.calc", version="1.0.0",
        api_min=1, api_max=1, permissions=["calculation.propose"],
        contributions=[dict(id="recipe", slot="calculator", label="Synthetic recipe")]) | changes).encode()


class PluginPreflightTests(unittest.TestCase):
    def check(self, raw, **kw):
        m = parse(raw)
        options = dict(approved_index={(m["id"],m["version"]):hashlib.sha256(raw).hexdigest()},
                       granted=["calculation.propose"])
        return preflight(raw, **(options | kw))

    def test_eligible_is_not_activated(self):
        out = self.check(sample())
        self.assertEqual(out["state"], "eligible")
        self.assertFalse(out["activated"])
        self.assertEqual(out["contributions"][0]["id"], "recipe")

    def test_official_name_not_trust(self):
        self.assertEqual(self.check(sample(), approved_index={})["state"], "untrusted")

    def test_modified_manifest_rejected(self):
        raw = sample()
        changed = sample(contributions=[dict(id="recipe",slot="calculator",label="Changed")])
        approved = {("wj.official.calc","1.0.0"):hashlib.sha256(raw).hexdigest()}
        self.assertEqual(self.check(changed,approved_index=approved)["state"], "untrusted")

    def test_compatibility(self):
        self.assertEqual(self.check(sample(api_min=2,api_max=3))["state"], "incompatible")
        self.assertEqual(self.check(sample(),host_api=2)["state"], "incompatible")

    def test_explicit_permissions_and_network(self):
        self.assertEqual(self.check(sample(),granted=())["state"], "permission-required")
        self.assertEqual(self.check(sample(permissions=["calculation.propose","network.request"]))["state"], "permission-required")

    def test_namespaced_conflict(self):
        self.assertEqual(self.check(sample(),occupied={("wj.official.calc","recipe")})["state"], "contribution-conflict")
        self.assertEqual(self.check(sample(),occupied={("wj.official.other","recipe")})["state"], "eligible")

    def test_malformed_and_executable_fields(self):
        for raw in (sample(api_min=True),sample(id="../calc"),sample(version="1.0"),
                    sample(entrypoint="evil.py"),sample(permissions=["database.write"]),
                    sample(permissions=[]),sample(contributions=[dict(id="recipe",slot="eval",label="bad")]),
                    b'{"schema":"wj.plugin/1","schema":"wj.plugin/1"}'):
            with self.subTest(raw=raw),self.assertRaises(ValueError): parse(raw)

    def test_upgrade_requires_exact_new_approval(self):
        old=sample()
        approved={("wj.official.calc","1.0.0"):hashlib.sha256(old).hexdigest()}
        self.assertEqual(self.check(sample(version="1.1.0"),approved_index=approved)["state"],"untrusted")
