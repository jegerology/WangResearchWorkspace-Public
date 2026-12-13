import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import Store
from lit_fixture import sample_pdf
from wj_core import asset_path, workspace_restore
from wj_local_index import coverage, rebuild_missing, index_status


class LocalIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name).resolve() / "workspace")

    def add(self, name, raw):
        return self.store.import_file(name, io.BytesIO(raw), len(raw), index_text=False)["id"]

    def test_pdf_index_local_and_preserve_notes(self):
        raw = sample_pdf()
        fid = self.add("fixture.pdf", raw)
        n = self.store.save_note({"title":"Synthetic", "category":"test", "kind":"专业知识",
                                  "body":"Synthetic note", "attachments":[fid]})
        self.assertEqual(coverage(self.store)["without_extracted_text"], 1)
        with self.assertRaises(PermissionError):
            rebuild_missing(self.store)
        result = rebuild_missing(self.store, confirmed=True)
        self.assertEqual(result["newly_indexed"], 1)
        self.assertEqual(result["with_extracted_text"], 1)
        self.assertIn(fid, [r["id"] for r in self.store.list_files("active site")])
        self.assertEqual(self.store.get_note(n["id"]), n)
        self.assertEqual(self.store.history(n["id"]), [])
        row = self.store.file_row(fid)
        self.assertEqual(asset_path(self.store.dir, row["sha"], row["name"]).read_bytes(), raw)
        self.assertEqual(rebuild_missing(self.store, confirmed=True)["newly_indexed"], 0)

    def test_failed_extraction_not_counted(self):
        fid = self.add("fixture.pdf", sample_pdf())
        with patch("wj_local_index._extract", return_value=None):
            result = rebuild_missing(self.store, confirmed=True)
        self.assertEqual(result["newly_indexed"], 0)
        self.assertEqual(result["without_extracted_text"], 1)
        self.assertEqual(self.store.file_row(fid)["text_content"], "")

    def test_skipped_type_is_not_integrity_evidence(self):
        from PIL import Image
        stream = io.BytesIO()
        Image.new("RGB", (2, 1), "blue").save(stream, format="PNG")
        fid = self.add("fixture.png", stream.getvalue())
        row = self.store.file_row(fid)
        path = asset_path(self.store.dir, row["sha"], row["name"])
        path.write_bytes(b"corrupted")
        result = rebuild_missing(self.store, confirmed=True)
        self.assertEqual(result["reasons"], {"unsupported-type": 1})
        self.assertEqual(result["attempted"], 0)
        with self.assertRaises(ValueError):
            self.store.backup(self.store.dir.parent / "invalid.zip")

    def test_tampered_original_rejected(self):
        fid = self.add("fixture.pdf", sample_pdf())
        row = self.store.file_row(fid)
        path = asset_path(self.store.dir, row["sha"], row["name"])
        path.write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            rebuild_missing(self.store, confirmed=True)
        self.assertEqual(self.store.file_row(fid)["text_content"], "")
        self.assertEqual(path.read_bytes(), b"tampered")

    def test_persistent_batches_skip_terminal_rows_and_restore(self):
        a = self.add("unreadable.json", b"\xff\xfe")
        b = self.add("fixture.json", b'{"marker":"synthetic searchable clock"}')
        # Force deterministic order independent of the generated IDs.
        with self.store.connect() as c:
            c.execute("UPDATE files SET id='a' WHERE id=?", (a,))
            c.execute("UPDATE files SET id='b' WHERE id=?", (b,))
        self.assertEqual(index_status(self.store)["pending"], 2)
        with patch("wj_local_index.ITEM_MAX", 1):
            first = rebuild_missing(self.store, confirmed=True)
            self.assertEqual(first["pending"], 1)
            self.assertEqual(first["original_only"], 1)
            # Back up between batches, then resume in an independent directory.
            backup = Path(self.tmp.name) / "fixture.zip"
            self.store.backup(backup)
            other = Store(workspace_restore(backup, Path(self.tmp.name) / "restored"))
            self.assertEqual(index_status(other)["pending"], 1)
            second = rebuild_missing(other, confirmed=True)
            self.assertEqual(second["pending"], 0)
            self.assertEqual(second["newly_indexed"], 1)
            self.assertIn("b", [x["id"] for x in other.list_files("searchable clock")])
            self.assertEqual(index_status(self.store)["pending"], 1)
            third = rebuild_missing(other, confirmed=True)
            self.assertEqual(third["attempted"], 0)
            retry = rebuild_missing(other, confirmed=True, retry=True)
            self.assertEqual(retry["original_only"], 1)
            self.assertEqual(retry["newly_indexed"], 0)
            self.assertEqual(retry["attempted"], 1)

    def test_failed_batch_does_not_advance_attempts(self):
        a = self.add("unreadable.json", b"\xff\xfe")
        b = self.add("fixture.json", b'{"marker":"synthetic"}')
        with self.store.connect() as c:
            c.execute("UPDATE files SET id='a' WHERE id=?", (a,))
            c.execute("UPDATE files SET id='b' WHERE id=?", (b,))
        row = self.store.file_row("b")
        asset_path(self.store.dir, row["sha"], row["name"]).write_bytes(b"bad")
        with self.assertRaises(ValueError):
            rebuild_missing(self.store, confirmed=True)
        self.assertEqual(index_status(self.store)["pending"], 2)
        self.assertEqual(index_status(self.store)["original_only"], 0)

    def test_index_backup_and_note_history_across_program_directories(self):
        fid = self.add("fixture.json", b'{"text":"synthetic searchable clock"}')
        note = self.store.save_note({"title":"Synthetic", "category":"Fixture", "kind":"专业知识",
                                    "body":"Initial", "attachments":[fid]})
        changed = self.store.save_note({**note, "body":"Revised"})
        rebuild_missing(self.store, confirmed=True)
        root = Path(self.tmp.name)
        p1, p2 = root/"program-one", root/"program-two"
        p1.mkdir()
        p2.mkdir()
        backup = root/"archive.zip"
        with patch("app.APP_HOME", p1):
            Store(self.store.dir).backup(backup)
        with patch("app.APP_HOME", p2):
            reopened = Store(self.store.dir)
            restored = Store(workspace_restore(backup, root/"restored"))
            for store in (reopened, restored):
                self.assertEqual(store.get_note(note["id"]), changed)
                self.assertEqual(store.history(note["id"]), [note])
                self.assertEqual(index_status(store)["pending"], 0)
                self.assertIn(fid, [x["id"] for x in store.list_files("searchable clock")])
                row = store.file_row(fid)
                self.assertEqual(asset_path(store.dir, row["sha"], row["name"]).read_bytes(),
                                 b'{"text":"synthetic searchable clock"}')
        self.assertEqual(list(p1.iterdir()), [])
        self.assertEqual(list(p2.iterdir()), [])

    def test_attempt_records_bind_name_and_digest_correctly(self):
        fid = self.add("unreadable.json", b"\xff\xfe")
        row = self.store.file_row(fid)
        result = rebuild_missing(self.store, confirmed=True)
        self.assertEqual((result["pending"], result["original_only"]), (0, 1))
        with self.store.connect() as c:
            state = c.execute("SELECT file_id,sha,name,size,status FROM wj_index_attempts_v1").fetchone()
            self.assertEqual(tuple(state), (fid, row["sha"], row["name"], row["size"], "no-extracted-text"))
        self.assertEqual(rebuild_missing(self.store, confirmed=True)["attempted"], 0)

    def test_http_session_and_explicit_confirmation(self):
        from app import WorkspaceServer
        from test_upgrade import submit
        from threading import Thread
        self.add("fixture.json", b'{"text":"synthetic searchable clock"}')
        with WorkspaceServer(0, self.store) as server:
            thread=Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                port=server.server_port
                self.assertEqual(submit(port,"/api/local-index")[0],403)
                status,headers,_=submit(port,"/_launch/"+server.launch_key)
                self.assertEqual(status,303)
                cookie=headers["Set-Cookie"].split(";",1)[0]
                self.assertEqual(submit(port,"/api/local-index",cookie=cookie)[2]["pending"],1)
                self.assertEqual(submit(port,"/api/local-index",{"confirmed":False,"retry":False},cookie)[0],403)
                self.assertEqual(submit(port,"/api/local-index",{"confirmed":True,"retry":"yes"},cookie)[0],403)
                with self.store.index_lock:
                    self.assertEqual(submit(port,"/api/local-index",{"confirmed":True,"retry":False},cookie)[0],409)
                status,_,result=submit(port,"/api/local-index",{"confirmed":True,"retry":False},cookie)
                self.assertEqual(status,200)
                self.assertEqual((result["newly_indexed"],result["pending"]),(1,0))
            finally:
                server.shutdown()
                thread.join()
