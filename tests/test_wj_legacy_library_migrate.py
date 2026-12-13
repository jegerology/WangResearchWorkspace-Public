import base64
import hashlib
import json
import os
import sqlite3
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app import Store
from wj_core import asset_path, select_location, atomic_write
from wj_legacy_library_migrate import META_KEY, plan, migrate, verify


class LegacyMigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.area = Path(self.tmp.name).resolve()
        self.source = self.area / "Library"
        (self.source / "files").mkdir(parents=True)
        self.raw = b"synthetic document"
        self.sha = hashlib.sha256(self.raw).hexdigest()
        (self.source / "files" / "fixture.txt").write_bytes(self.raw)
        self.files = [{"name": "fixture.txt", "sha": self.sha, "size": len(self.raw)}]
        self.notes = [{"id": "fixture-note", "title": "Synthetic", "category": "Fixture",
                       "kind": "专业知识", "body": "Synthetic text", "updated": "2026-01-01",
                       "version": 1, "file": "fixture.txt", "file_id": self.sha,
                       "attachments": [self.sha]}]
        self.write_manifests()
        self.target = self.area / "new workspace"

    def write_manifests(self):
        for name, rows in (("files", self.files), ("notes", self.notes)):
            (self.source / (name + ".json")).write_bytes(json.dumps(rows).encode())

    def snapshot(self):
        return {str(p.relative_to(self.source)): p.read_bytes()
                for p in self.source.rglob("*") if p.is_file()}

    def test_copy_exact_ids_notes_and_original_bytes(self):
        before = self.snapshot()
        review = plan(self.source)
        self.assertEqual((review["files"], review["notes"]), (1, 1))
        result = migrate(self.source, self.target, expected=review["plan_sha256"], confirmed=True)
        self.assertFalse(result["activated"])
        self.assertTrue(result["verified"])
        self.assertEqual(verify(self.source, self.target, expected=review["plan_sha256"])["workspace_id"], result["workspace_id"])
        self.assertEqual(self.snapshot(), before)
        store = Store(self.target)
        self.assertEqual(store.get_note("fixture-note"), self.notes[0])
        self.assertEqual(store.history("fixture-note"), [])
        self.assertEqual(store.file_row(self.sha)["id"], self.sha)
        self.assertEqual(asset_path(store.dir, self.sha, "fixture.txt").read_bytes(), self.raw)
        with store.connect() as c:
            evidence = json.loads(c.execute("SELECT value FROM meta WHERE key=?", (META_KEY,)).fetchone()[0])
        self.assertEqual(base64.b64decode(evidence["notes_manifest"]), before["notes.json"])
        self.assertEqual(base64.b64decode(evidence["files_manifest"]), before["files.json"])
        updated = store.save_note(self.notes[0] | {"body": "New local edit"})
        self.assertEqual(updated["version"], 2)
        self.assertEqual(store.history("fixture-note"), self.notes)
        with self.assertRaises(FileExistsError):
            migrate(self.source, self.target, expected=review["plan_sha256"], confirmed=True)
        self.assertEqual(Store(self.target).get_note("fixture-note")["body"], "New local edit")
        self.assertEqual(self.snapshot(), before)

    def test_consent_and_changed_input(self):
        review = plan(self.source)
        with self.assertRaises(PermissionError):
            migrate(self.source, self.target, expected=review["plan_sha256"])
        self.notes[0]["body"] = "Changed synthetic text"
        self.write_manifests()
        with self.assertRaisesRegex(ValueError, "confirmed plan"):
            migrate(self.source, self.target, expected=review["plan_sha256"], confirmed=True)
        self.assertFalse(self.target.exists())

    def test_unsupported_history_and_extra_original(self):
        self.notes[0]["version"] = 2
        self.write_manifests()
        with self.assertRaisesRegex(ValueError, "Historical revisions"):
            plan(self.source)
        self.notes[0]["version"] = 1
        self.write_manifests()
        (self.source / "files" / "unlisted.txt").write_bytes(b"extra")
        with self.assertRaisesRegex(ValueError, "Unlisted"):
            plan(self.source)
        self.assertFalse(self.target.exists())

    def test_failure_does_not_publish(self):
        review = plan(self.source)
        before = self.snapshot()
        with patch("wj_legacy_library_migrate.workspace_restore", side_effect=ValueError("synthetic fault")):
            with self.assertRaises(ValueError):
                migrate(self.source, self.target, expected=review["plan_sha256"], confirmed=True)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.snapshot(), before)
        self.assertEqual({p.name for p in self.area.iterdir()}, {"Library"})

    def test_destination_inside_source_rejected(self):
        review = plan(self.source)
        with self.assertRaises(ValueError):
            migrate(self.source, self.source / "new", expected=review["plan_sha256"], confirmed=True)
        self.assertFalse((self.source / "new").exists())

    def test_ambiguous_same_hash_names_blocked(self):
        (self.source / "files" / "alias.txt").write_bytes(self.raw)
        self.files.append({"name": "alias.txt", "sha": self.sha, "size": len(self.raw)})
        self.write_manifests()
        with self.assertRaisesRegex(ValueError, "ambiguous original identity"):
            plan(self.source)
        self.assertFalse(self.target.exists())

    def test_source_changed_after_copy_blocks_publication(self):
        review = plan(self.source)
        real = Store.import_file
        def mutate_after_copy(store, *args, **kw):
            item = real(store, *args, **kw)
            # This is an external test fault, not a migration write.
            self.notes[0]["body"] = "Synthetic concurrent edit"
            self.write_manifests()
            return item
        with patch.object(Store, "import_file", mutate_after_copy):
            with self.assertRaisesRegex(ValueError, "Source changed during migration"):
                migrate(self.source, self.target, expected=review["plan_sha256"], confirmed=True)
        self.assertFalse(self.target.exists())
        self.assertEqual({p.name for p in self.area.iterdir()}, {"Library"})

    def test_verify_rejects_corrupted_original(self):
        review = plan(self.source)
        migrate(self.source, self.target, expected=review["plan_sha256"], confirmed=True)
        p = asset_path(self.target, self.sha, "fixture.txt")
        p.write_bytes(b"changed")
        before = self.snapshot()
        with self.assertRaises(ValueError):
            verify(self.source, self.target, expected=review["plan_sha256"])
        self.assertEqual(p.read_bytes(), b"changed")
        self.assertEqual(self.snapshot(), before)

    def test_verify_rejects_altered_note_index(self):
        review = plan(self.source)
        migrate(self.source, self.target, expected=review["plan_sha256"], confirmed=True)
        db = self.target / "database" / "workspace.db"
        from contextlib import closing
        with closing(sqlite3.connect(db)) as c, c:
            c.execute("UPDATE notes SET title='tampered'")
        with self.assertRaisesRegex(ValueError, "note index"):
            verify(self.source, self.target, expected=review["plan_sha256"])

    def test_verify_then_explicit_select_and_remember_identity(self):
        review = plan(self.source)
        result = migrate(self.source, self.target, expected=review["plan_sha256"], confirmed=True)
        config = self.area / "isolated config"
        with patch.dict(os.environ, {"LOCALAPPDATA": str(config)}):
            chosen, cfg = select_location(str(self.target), headless=True)
            self.assertEqual(chosen, self.target)
            self.assertFalse(cfg.exists())  # selection alone does not associate
            # Same config format as successful app startup; no actual user config.
            atomic_write(cfg, json.dumps({"dir": str(chosen), "id": result["workspace_id"]}).encode())
            self.assertEqual(select_location(None, headless=True)[0], self.target)
            atomic_write(cfg, json.dumps({"dir": str(chosen), "id": "another-workspace"}).encode())
            with self.assertRaisesRegex(ValueError, "工作空间标识不一致"):
                select_location(None, headless=True)

    def test_pending_copy_rejected_after_source_change_or_exit(self):
        from wj_workspace_setup import existing_identity
        from wj_core import RESTORE_PENDING
        import wj_legacy_library_migrate as migration
        original = migration._verify_copy
        for mode in ("change", "exit"):
            target = self.area / mode
            self.write_manifests()
            expected = plan(self.source)["plan_sha256"]
            def interrupt(*args, **kwargs):
                result = original(*args, **kwargs)
                if mode == "exit":
                    raise SystemExit(9)
                with (self.source / "notes.json").open("ab") as f:
                    f.write(b" ")
                return result
            with patch.object(migration, "_verify_copy", interrupt):
                with self.assertRaises(SystemExit if mode == "exit" else ValueError):
                    migrate(self.source, target, expected=expected, confirmed=True)
            self.assertTrue((target / RESTORE_PENDING).is_file())
            with self.assertRaises(ValueError):
                existing_identity(target, self.area / "program")
            with self.assertRaises(ValueError):
                Store(target)
            self.assertEqual((self.source / "files/fixture.txt").read_bytes(), self.raw)
