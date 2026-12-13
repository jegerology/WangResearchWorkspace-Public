import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from wj_legacy_library_preview import preview


class LegacyPreviewTests(unittest.TestCase):
    def test_case_alias_and_falsey_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()/"Library"
            originals=root/"files"
            originals.mkdir(parents=True)
            raw=b"synthetic"
            sha=hashlib.sha256(raw).hexdigest()
            (originals/"f.txt").write_bytes(raw)
            (root/"files.json").write_text(json.dumps([{"name":"f.txt","sha":sha,"size":len(raw)}]),encoding="utf-8")
            notes=root/"notes.json"
            for invalid in (0,False,[],{},1):
                notes.write_text(json.dumps([{"id":"fixture","file_id":invalid}]),encoding="utf-8")
                with self.subTest(invalid=invalid),self.assertRaises(ValueError):
                    preview(root)
            notes.write_text(json.dumps([{"id":"fixture","file_id":None}]),encoding="utf-8")
            self.assertEqual(preview(root)["state"],"integrity-preview-only")
            # On case-sensitive storage both names may coexist. On Windows
            # test the same collision using mismatched manifest spelling.
            alias=originals/"F.txt"
            if not alias.exists():
                alias.write_bytes(b"distinct synthetic bytes")
                with self.assertRaises(ValueError):
                    preview(root)
                alias.unlink()
            (root/"files.json").write_text(json.dumps([{"name":"F.txt","sha":sha,"size":len(raw)}]),encoding="utf-8")
            with self.assertRaises(ValueError):
                preview(root)

    def test_unicode_alias_and_missing_attachment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()/"Library"
            originals=root/"files"
            originals.mkdir(parents=True)
            raw=b"synthetic"
            sha=hashlib.sha256(raw).hexdigest()
            name="caf\u00e9.txt"
            (originals/name).write_bytes(raw)
            (root/"files.json").write_text(json.dumps([{"name":name,"sha":sha,"size":len(raw)}]),encoding="utf-8")
            notes=root/"notes.json"
            notes.write_text(json.dumps([{"id":"fixture","attachments":["b"*64]}]),encoding="utf-8")
            self.assertEqual(preview(root)["unresolved_notes"],["fixture"])
            self.assertEqual(preview(root)["state"],"requires-review")
            alias=originals/"cafe\u0301.txt"
            if not alias.exists():
                alias.write_bytes(b"distinct synthetic bytes")
                with self.assertRaises(ValueError):
                    preview(root)
                alias.unlink()
            notes.write_text(json.dumps([{"id":"fixture","attachments":[False]}]),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"Unsupported note attachment format"):
                preview(root)

    def test_read_only_and_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "Library"
            originals = root / "files"
            originals.mkdir(parents=True)
            data = b"synthetic document"
            sha = hashlib.sha256(data).hexdigest()
            (originals / "fixture.txt").write_bytes(data)
            files = [{"name":"fixture.txt","sha":sha,"size":len(data)}]
            notes = [{"id":"fixture-note","title":"Synthetic note","file_id":sha}]
            (root / "files.json").write_text(json.dumps(files), encoding="utf-8")
            (root / "notes.json").write_text(json.dumps(notes), encoding="utf-8")
            before = {p.relative_to(root):p.read_bytes() for p in root.rglob("*") if p.is_file()}
            result = preview(root)
            self.assertEqual(result["state"],"integrity-preview-only")
            self.assertEqual(result["note_count"],1)
            self.assertFalse(result["imported"])
            self.assertEqual(before,{p.relative_to(root):p.read_bytes() for p in root.rglob("*") if p.is_file()})
            (originals / "unlisted.txt").write_bytes(b"synthetic extra")
            self.assertEqual(preview(root)["state"],"requires-review")
            (originals / "fixture.txt").write_bytes(b"altered")
            with self.assertRaises(ValueError):
                preview(root)
            files[0]["name"] = "../outside.txt"
            (root / "files.json").write_text(json.dumps(files),encoding="utf-8")
            with self.assertRaises(ValueError):
                preview(root)


if __name__ == "__main__":
    unittest.main()
