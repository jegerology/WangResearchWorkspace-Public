import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tooling.windows_system_crt import (
    SYSTEM_DLLS, configure_spec, require_build_platform, verify_inventory, without_system_crt,
)


class WindowsSystemCRTTests(unittest.TestCase):
    def test_exact_flat_rows_removed(self):
        self.assertEqual(len(SYSTEM_DLLS), 43)
        self.assertEqual(without_system_crt([
            (name.upper(), "C:\\sdk\\" + name, "BINARY") for name in sorted(SYSTEM_DLLS)
        ]), [])

    def test_distinct_names_and_noncanonical_rows_stay_for_normal_validation(self):
        rows = [
            ("vcruntime140.dll", r"C:\sdk\vcruntime140.dll", "BINARY"),
            ("api-ms-win-core-surprise-l1-1-0.dll", r"C:\sdk\api-ms-win-core-surprise-l1-1-0.dll", "BINARY"),
            (r"package\ucrtbase.dll", r"C:\sdk\ucrtbase.dll", "BINARY"),
            ("ucrtbase.dll", r"C:\sdk\foreign.dll", "BINARY"),
            ("ucrtbase.dll", r"sdk\ucrtbase.dll", "BINARY"),
            ("ucrtbase.dll", r"C:\sdk\ucrtbase.dll", "DATA"),
        ]
        self.assertEqual(without_system_crt(rows), rows)

    def test_spec_inserts_before_pyz_and_refuses_reapplication(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "Wang.spec"
            path.write_text("a = Analysis([])\n\npyz = PYZ(a.pure)\nexe = EXE(pyz)\n")
            configure_spec(path)
            code = path.read_text()
            self.assertLess(code.index("a = Analysis"), code.index("a.binaries ="))
            self.assertLess(code.index("a.binaries ="), code.index("pyz = PYZ"))
            with self.assertRaises(ValueError):
                configure_spec(path)
            self.assertEqual(path.read_text(), code)

    def test_spec_shape_mismatch_does_not_write(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "Wang.spec"
            path.write_text("pyz = PYZ(a.pure, changed=True)\n")
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                configure_spec(path)
            self.assertEqual(path.read_bytes(), before)

    def test_inventory_rejects_any_discarded_basename(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "collect.json"
            payload = {"files": {"Wang/Wang.exe": {}, "Wang/_internal/vcruntime140.dll": {}}}
            path.write_text(json.dumps(payload))
            verify_inventory(path)
            payload["files"][r"_internal\nested\UCRTBASE.DLL"] = {}
            path.write_text(json.dumps(payload))
            with self.assertRaises(ValueError):
                verify_inventory(path)

    def test_verification_requires_real_inventory_shape(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "collect.json"
            path.write_text('{"files": {}}')
            with self.assertRaises(ValueError):
                verify_inventory(path)

    def test_platform_guard(self):
        with patch("tooling.windows_system_crt.sys.platform", "linux"):
            with self.assertRaises(RuntimeError):
                require_build_platform()
