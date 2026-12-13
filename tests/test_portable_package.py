import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from tooling.portable_package import REQUIRED, build, staged, verify_extraction, zip_inventory


class PortablePackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.work = self.base / "Wang"
        self.output = self.base / "build.zip"
        for name in REQUIRED:
            p = self.base / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(name.encode("utf-8"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_zip_and_manifest_are_built_and_extracted_bytes_verified(self):
        build(self.work, self.output, {"source_commit": "a"*40})
        manifest = json.loads(self.output.with_suffix(".manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["files"], zip_inventory(self.output))
        self.assertEqual(set(manifest["files"]), REQUIRED)
        self.assertEqual(manifest["source_sha"],"a"*40)
        self.assertEqual(manifest["manifest_version"],2)
        self.assertEqual(manifest["zip_sha256"],manifest["sha256"])
        self.assertEqual(manifest["workspace_compatibility"]["accepted_input_schemas"],[0,1])
        self.assertIn(manifest["sha256"], self.output.with_suffix(".zip.sha256").read_text(encoding="ascii"))
        extracted = self.base / "Unicode 实测 directory"
        with ZipFile(self.output) as z:
            z.extractall(extracted)
        verify_extraction(extracted / "Wang", self.output)
        meta=self.output.with_suffix(".manifest.json")
        manifest["zip_sha256"]="b"*64
        meta.write_text(json.dumps(manifest),encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"Manifest"):
            verify_extraction(extracted / "Wang", self.output)
        manifest["zip_sha256"]=manifest["sha256"]
        meta.write_text(json.dumps(manifest),encoding="utf-8")
        (extracted / "Wang" / "Wang.exe").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "differs"):
            verify_extraction(extracted / "Wang", self.output)

    def test_personal_assets_or_unexpected_app_resources_rejected(self):
        for rel in ("Library/notes.json", "_internal/personal-notes.txt", "_internal/assets/unreviewed.html", "_internal/assets/legacy.html", "_internal/data/workspace.db", ".env"):
            with self.subTest(rel=rel):
                extra = self.work / rel
                extra.parent.mkdir(parents=True, exist_ok=True)
                extra.write_text("synthetic", encoding="utf-8")
                with self.assertRaises(ValueError):
                    staged(self.work)
                extra.unlink()

    def test_unregistered_internal_can_never_enter_zip(self):
        extra = self.work / "_internal" / "personal-notes.txt"
        extra.write_text("synthetic only", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Unregistered"):
            build(self.work, self.output, {"source_commit": "a"*40})
        self.assertFalse(self.output.exists())

    def test_registered_dependency_membership_requires_exact_set(self):
        dep = self.work / "_internal" / "python311.dll"
        dep.write_bytes(b"synthetic dll")
        provenance = {"source_commit": "a"*40,
                      "internal_allowlist": ["Wang/_internal/python311.dll"]}
        build(self.work, self.output, provenance)
        extracted = self.base / "win-archive"
        with ZipFile(self.output) as archive:
            archive.extractall(extracted)
        verify_extraction(extracted / "Wang", self.output)
        with self.assertRaisesRegex(ValueError, "inventory"):
            build(self.work, self.output, {"source_commit": "a"*40,
                  "internal_allowlist": ["Wang/_internal/python311.dll", "Wang/_internal/extra.pyd"]})
        unregistered = self.work / "_internal" / "personal-notes.txt"
        unregistered.write_text("synthetic", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Unregistered"):
            build(self.work, self.output, provenance)

    def test_diagnostic_hash_inventory_detects_byte_replacement(self):
        import hashlib
        dep = self.work / "_internal" / "python311.dll"
        dep.write_bytes(b"synthetic dll")
        name = "Wang/_internal/python311.dll"
        hashes = {n: hashlib.sha256((self.base / n).read_bytes()).hexdigest()
                  for n in REQUIRED | {name}}
        prov = {"source_commit": "a"*40, "diagnostic_only": True,
                "internal_allowlist": [name], "internal_hashes": {name: hashes[name]},
                "collect_hashes": hashes}
        build(self.work, self.output, prov)
        dep.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "COLLECT"):
            build(self.work, self.output, prov)
        dep.write_bytes(b"synthetic dll")
        (self.work / "README.md").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "COLLECT"):
            build(self.work, self.output, prov)

    def test_zip_admission_rejects_windows_namespace_collisions(self):
        for extra in (('Wang/_internal/CON.txt',), ('Wang/_internal/foo.',),
                      ('Wang/_internal/A/x.dll','Wang/_internal/a/y.dll'),
                      ('Wang/_internal/object','Wang/_internal/object/child.dll'),
                      ('Wang/_internal/Assets/unreviewed.html',)):
            with self.subTest(extra=extra):
                with ZipFile(self.output,'w') as z:
                    for name in REQUIRED:
                        z.writestr(name,b'fixture')
                    for name in extra:
                        z.writestr(name,b'fixture')
                with self.assertRaises(ValueError):
                    zip_inventory(self.output)

    def test_sidecar_matches_archive_and_filename(self):
        build(self.work, self.output, {"source_commit": "a"*40})
        sidecar = self.output.with_suffix(".zip.sha256")
        valid = sidecar.read_text(encoding="ascii")
        for damaged in ("f"*64 + valid[64:], valid.replace("build.zip", "other.zip")):
            with self.subTest(damaged=damaged):
                sidecar.write_text(damaged, encoding="ascii")
                with self.assertRaisesRegex(ValueError, "Checksum"):
                    verify_extraction(self.work, self.output)

    def test_offline_windows_fixture_restores_without_seed_data(self):
        from app import Store
        from tooling.windows_frozen_probe import desktop_fixture
        from wj_core import workspace_restore, asset_path
        from unittest.mock import patch
        fixture = self.base / "desktop.zip"
        with patch("app.LIBRARY", self.base / "no-seed"):
            desktop_fixture(fixture)
            restored = Store(workspace_restore(fixture, self.base / "独立 恢复"))
            notes = restored.list_notes("Synthetic Windows GUI fixture")
            self.assertEqual(len(notes), 1)
            note = restored.get_note(notes[0]["id"])
            self.assertEqual(note["body"], "Native initial synthetic body")
            row = restored.file_row(note["attachments"][0])
            asset = asset_path(restored.dir, row["sha"], row["name"])
            self.assertEqual(asset.read_bytes(), b"WJ offline synthetic original")
