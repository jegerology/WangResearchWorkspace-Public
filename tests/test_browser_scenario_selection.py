import tempfile
import unittest
from pathlib import Path
from tooling.browser_regression import scenarios, REQUIRED_REAL

class BrowserScenarioSelection(unittest.TestCase):
    def test_required_real_scenarios_and_no_duplicates(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            names=set(REQUIRED_REAL)|{'workbench_ui.cjs','wj_ui_integration_browser.cjs','test_misc.mjs'}
            for name in names:(root/name).touch()
            self.assertEqual([p.name for p in scenarios(root)],sorted(set(REQUIRED_REAL)|{'workbench_ui.cjs'}))
    def test_missing_required_scenario_is_failure(self):
        for missing in REQUIRED_REAL:
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as td:
                root=Path(td)
                for name in set(REQUIRED_REAL)-{missing}:(root/name).touch()
                with self.assertRaisesRegex(RuntimeError,'missing required Chromium scenario: '+missing):
                    scenarios(root)
    def test_recovery_and_persistent_layout_are_mandatory(self):
        self.assertIn('wj_backup_recovery_ui.cjs',REQUIRED_REAL)
        self.assertIn('wj_workbench_layout_persistence_browser.cjs',REQUIRED_REAL)
        self.assertIn('wj151_history_browser.cjs',REQUIRED_REAL)

if __name__=='__main__':unittest.main()
