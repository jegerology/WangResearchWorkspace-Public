import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import Store
from wj_core import asset_path, workspace_restore
from lit_fixture import sample_pdf


class PrivateWorkspaceTests(unittest.TestCase):
    def test_adjacent_legacy_library_is_not_implicitly_loaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            program = root / "program"
            library = program / "Library"
            library.mkdir(parents=True)
            # Deliberately malformed content must not be read during normal startup.
            files = library / "files.json"
            notes = library / "notes.json"
            files.write_bytes(b"synthetic invalid legacy manifest")
            notes.write_bytes(b"synthetic invalid legacy notes")
            with patch("app.APP_HOME", program), patch("app.LIBRARY", library):
                store = Store(root / "private")
                self.assertEqual(store.list_notes(), [])
                self.assertEqual(store.list_files(), [])
                with self.assertRaises(ValueError):
                    Store(program / "workspace")
            self.assertEqual(files.read_bytes(), b"synthetic invalid legacy manifest")
            self.assertEqual(notes.read_bytes(), b"synthetic invalid legacy notes")
            self.assertFalse((program / "workspace").exists())

    def test_external_workspace_survives_program_switch_and_verified_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve(strict=True)
            p1, p2 = root / "program-v1", root / "program-v2"
            p1.mkdir()
            p2.mkdir()
            workspace = root / "private-workspace"
            raw = sample_pdf()
            with patch("app.APP_HOME", p1):
                store = Store(workspace)
                asset = store.import_file("synthetic.pdf", io.BytesIO(raw), len(raw))
                note = store.save_note(dict(title="Synthetic local-only note",
                                            body="SYNTHETIC_LOCAL_ONLY_SENTINEL",
                                            kind="专业知识", category="test", version=0,
                                            attachments=[asset["id"]]))
                changed = store.save_note({**note, "body": "Synthetic revised private note"})
                backup = root / "private-backup.zip"
                store.backup(backup)
            with patch("app.APP_HOME", p2):
                reopened = Store(workspace)
                restored = Store(workspace_restore(backup, root / "private-restored"))
                for st in (reopened, restored):
                    self.assertEqual(st.get_note(note["id"])["body"], changed["body"])
                    self.assertEqual(st.history(note["id"])[0]["body"], note["body"])
                    row = st.file_row(asset["id"])
                    self.assertEqual(asset_path(st.dir, row["sha"], row["name"]).read_bytes(), raw)
            self.assertEqual(list(p1.iterdir()), [])
            self.assertEqual(list(p2.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
