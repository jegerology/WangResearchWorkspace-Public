import tempfile
import unittest
from pathlib import Path

from tooling.collect_inventory import inventory
from tooling.portable_package import ASSETS


class CollectInventoryTests(unittest.TestCase):
    def test_collect_table_not_staging_controls_admission(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            src = root / "source"
            build = src / "build" / "Wang"
            build.mkdir(parents=True)
            (src / "assets").mkdir()
            dist = root / "Wang"
            (dist / "_internal" / "assets").mkdir(parents=True)
            trusted = root / "venv"
            trusted.mkdir()
            rows = []
            for dest, original, kind in [
                ("Wang.exe", build / "Wang.exe", "EXECUTABLE"),
                ("python311.dll", trusted / "python311.dll", "BINARY"),
                *[(f"assets/{a}", src / "assets" / a, "DATA") for a in ASSETS],
            ]:
                original.write_bytes(dest.encode())
                target = dist / (dest if kind == "EXECUTABLE" else "_internal/" + dest)
                target.write_bytes(original.read_bytes())
                rows.append((dest, str(original), kind))
            for name in ("README.md", "THIRD_PARTY_NOTICES.txt", "选择工作目录.bat"):
                (src / name).write_bytes(b"synthetic")
                (dist / name).write_bytes(b"synthetic")
            toc = build / "COLLECT-00.toc"
            toc.write_text(repr((rows,)), encoding="utf-8")
            args = (toc, dist, src, [trusted, build])
            report = inventory(*args)
            self.assertEqual(set(report["internal_hashes"]), {"Wang/_internal/python311.dll"})
            for relative in ("Wang.exe", "_internal/python311.dll"):
                member = dist / relative
                original = member.read_bytes()
                member.write_bytes(b"replaced before first inventory")
                with self.assertRaisesRegex(ValueError, "bytes"):
                    inventory(*args)
                member.write_bytes(original)
            extra = dist / "_internal" / "personal-notes.txt"
            extra.write_bytes(b"synthetic")
            with self.assertRaises(ValueError):
                inventory(*args)
            untrusted = root / "personal-notes.txt"
            untrusted.write_bytes(b"synthetic")
            toc.write_text(repr((rows + [("personal-notes.txt", str(untrusted), "DATA")],)), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "trusted"):
                inventory(*args)
            extra.unlink()
            toc.write_text(repr((rows,)), encoding="utf-8")
            (dist / "_internal" / "assets" / "app.js").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "bytes"):
                inventory(*args)


if __name__ == "__main__":
    unittest.main()
