import tempfile
import unittest
from pathlib import Path

from wj_component_updates import Pin, Evidence, COMMON, KINDS, review
from tooling.component_inventory import inventory, discover


class ComponentReviewTests(unittest.TestCase):
    def setUp(self):
        self.host = Pin("wj.core", "13.0.0-alpha.2", "a"*64)
        self.old = Pin("wj.plugin.fixture", "1.0.0", "b"*64)
        self.new = Pin("wj.plugin.fixture", "2.0.0", "c"*64)

    def check(self, **kw):
        opts = dict(kind="plugin", host=self.host, generation=3, isolation_ready=True)
        opts.update(kw)
        return review(self.old, self.new, **opts)

    def evidence(self, kind="plugin", **kw):
        fields = dict(current=self.old, candidate=self.new, host=self.host,
                      plan_generation=3, report_sha256="d"*64,
                      passed=COMMON | frozenset(KINDS[kind][1:]))
        fields.update(kw)
        return Evidence(**fields)

    def test_missing_and_untrusted_evidence_never_authorize_activation(self):
        for evidence in (None, {"passed": "all"}, self.evidence(passed=COMMON)):
            out = self.check(evidence=evidence)
            self.assertEqual(out["state"], "blocked")
            self.assertFalse(out["activation_authorized"])
            self.assertFalse(out["changed"])

    def test_exact_report_allows_confirmation_only(self):
        out = self.check(evidence=self.evidence())
        self.assertEqual(out["state"], "ready-for-confirmation")
        self.assertFalse(out["activation_authorized"])
        self.assertFalse(out["changed"])

    def test_candidate_host_baseline_and_generation_binding(self):
        for evidence in (
            self.evidence(candidate=Pin(self.new.component, self.new.version, "e"*64)),
            self.evidence(current=Pin(self.old.component, self.old.version, "e"*64)),
            self.evidence(host=Pin("wj.core", self.host.version, "e"*64)),
            self.evidence(plan_generation=2),
            self.evidence(report_sha256="bad"),
        ):
            self.assertEqual(self.check(evidence=evidence)["state"], "blocked")

    def test_no_independent_core_dependency_swap(self):
        out = self.check(kind="core-release", evidence=self.evidence("core-release"))
        self.assertIn("requires-whole-core-release", out["reasons"])
        self.assertEqual(out["mode"], "full-release")

    def test_cannot_reclassify_core_or_bundled_python_as_plugin(self):
        for current, candidate in (
            (self.host, Pin("wj.core", "14.0.0", "e"*64)),
            (Pin("pypi.pillow", "1", "b"*64), Pin("pypi.pillow", "2", "c"*64)),
        ):
            with self.assertRaises(ValueError):
                review(current, candidate, kind="plugin", host=self.host, generation=3)

    def test_no_plugin_activation_without_isolation_or_new_permissions(self):
        out = self.check(evidence=self.evidence(), isolation_ready=False,
                         permissions_before=["knowledge.read"],
                         permissions_after=["knowledge.read", "network.request"])
        self.assertIn("isolation-not-implemented-or-verified", out["reasons"])
        self.assertIn("new-permissions-require-separate-approval", out["reasons"])

    def test_external_system_components_observe_only(self):
        for kind in ("system-runtime", "external-service"):
            out = self.check(kind=kind, evidence=self.evidence(kind))
            self.assertIn("external-managed-no-install", out["reasons"])

    def test_reused_version_with_different_bytes_blocked(self):
        out = review(self.old, Pin(self.old.component, self.old.version, "e"*64),
                     kind="plugin", host=self.host, generation=3)
        self.assertIn("same-version-different-artifact", out["reasons"])


class ComponentInventoryTests(unittest.TestCase):
    def test_locked_inventory_classifies_conservatively_and_discovery_is_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "tooling").mkdir()
            (root / "requirements-build.txt").write_text(
                "Pillow==1 --hash=sha256:" + "a"*64 + "\n"
                "future-dependency==2 --hash=sha256:" + "b"*64 + "\n")
            (root / "tooling/requirements-windows-bootstrap.txt").write_text(
                "wheel==3 --hash=sha256:" + "c"*64 + "\n")
            result = inventory(root, [("Pillow", "1"), ("wheel", "4"), ("extra", "5")])
            rows = {x["name"]: x for x in result["components"]}
            self.assertEqual(rows["pillow"]["kind"], "core-release")
            self.assertEqual(rows["pillow"]["state"], "version-matches")
            self.assertEqual(rows["future-dependency"]["state"], "missing")
            self.assertEqual(rows["future-dependency"]["kind"], "core-release")
            self.assertEqual(rows["wheel"]["kind"], "build-tool")
            self.assertEqual(rows["wheel"]["state"], "version-mismatch-or-duplicate")
            self.assertEqual(result["unlocked_observed"][0]["name"], "extra")
            discover(result, lambda name: "99")
            self.assertTrue(all(x["discovery_state"] == "different-version-unreviewed"
                                for x in rows.values()))
            self.assertFalse(result["changed"])
            self.assertFalse(result["activation_authorized"])

    def test_discovery_outage_is_unknown_not_current(self):
        def fail(name):
            raise TimeoutError()
        result = {"components": [{"name": "pillow", "locked_version": "1"}]}
        self.assertEqual(discover(result, fail)["components"][0]["discovery_state"], "unavailable")


if __name__ == "__main__":
    unittest.main()
