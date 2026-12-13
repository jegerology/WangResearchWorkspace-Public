"""Version identity must agree before packaging the standalone candidate."""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class VersionIdentityTests(unittest.TestCase):
    def test_source_and_version_marker_agree(self):
        tree = ast.parse((ROOT / 'wj_upgrade.py').read_text(encoding='utf-8'))
        assignments = [node.value for node in tree.body if isinstance(node, ast.Assign)
                       and any(isinstance(t, ast.Name) and t.id == 'APP_VERSION' for t in node.targets)]
        self.assertEqual(len(assignments), 1)
        version = ast.literal_eval(assignments[0])
        self.assertIsInstance(version, str)
        self.assertRegex(version, r'^\d+\.\d+\.\d+(?:-[a-z]+\.\d+)?$')
        self.assertEqual((ROOT / 'VERSION').read_text(encoding='ascii').strip(), version)


if __name__ == '__main__':
    unittest.main()
