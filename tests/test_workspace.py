import io, json, os, shutil, sqlite3, tempfile, threading, unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.request import build_opener, HTTPCookieProcessor
from urllib.error import HTTPError
from contextlib import closing
from unittest.mock import patch
from app import Store, Conflict, WorkspaceServer
from wj_core import initialize_workspace, assistant_chat, search_context, export_text, asset_path, WorkspaceLock

class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)/"workspace"
        self.st=Store(self.root)
    def tearDown(self):
        self.tmp.cleanup()
    def note(self, title="alpha test", body="keyword sentinel"):
        return self.st.save_note(dict(title=title,body=body,category="test",kind="专业知识",version=0))
    def test_persistence_revision_attachments(self):
        f=self.st.import_file("note.txt",io.BytesIO(b"hello"),5)
        n=self.note()
        n2=self.st.save_note({**n,"body":"changed","attachments":[f["id"]]})
        self.assertEqual(n2["version"],2)
        self.assertEqual(Store(self.root).get_note(n["id"])["attachments"],[f["id"]])
        self.assertEqual(self.st.history(n["id"])[0]["body"],"keyword sentinel")
        with self.assertRaises(Conflict): self.st.save_note(n)
    def test_connection_commits_rolls_back_and_releases_handles(self):
        with self.st.connect() as committed:
            committed.execute("INSERT INTO meta VALUES('commit-test','value')")
        with self.assertRaises(sqlite3.ProgrammingError):
            committed.execute("SELECT 1")
        with self.assertRaisesRegex(RuntimeError,"abort transaction"):
            with self.st.connect() as aborted:
                aborted.execute("INSERT INTO meta VALUES('rollback-test','never committed')")
                raise RuntimeError("abort transaction")
        with self.assertRaises(sqlite3.ProgrammingError):
            aborted.execute("SELECT 1")
        with self.st.connect() as conn:
            self.assertEqual(conn.execute("SELECT value FROM meta WHERE key='commit-test'").fetchone()[0],"value")
            self.assertIsNone(conn.execute("SELECT value FROM meta WHERE key='rollback-test'").fetchone())

    def test_workspace_can_move_and_delete_after_http_session(self):
        expected=self.note()
        server=WorkspaceServer(0,self.st)
        server.daemon_threads=False
        worker=threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        try:
            url=server.origin
            opener=build_opener(HTTPCookieProcessor())
            with opener.open(server.launch_url,timeout=5) as launch:
                self.assertEqual(launch.geturl(),url+"/")
            for _ in range(4):
                with opener.open(url+"/api/notes",timeout=5) as response:
                    notes=json.load(response)
                self.assertEqual([note["id"] for note in notes],[expected["id"]])
            with opener.open(url+"/api/backup",timeout=5) as response:
                self.assertEqual(response.read(4),b"PK\x03\x04")
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)
        self.assertFalse(worker.is_alive())
        moved=self.root.rename(self.root.with_name("moved workspace"))
        self.assertFalse(self.root.exists())
        self.assertEqual(Store(moved).get_note(expected["id"])["body"],expected["body"])
        shutil.rmtree(moved)
        self.assertFalse(moved.exists())

    def test_backup_move_restore(self):
        n=self.note()
        f=self.st.import_file("example.txt",io.BytesIO(b"example"),7)
        self.st.save_profile({"name":"Test","initials":"WJ"})
        e=export_text(self.root,{"name":"share.html","text":"<html>approved only</html>"})
        self.assertTrue((self.root/e["path"]).exists())
        z=self.st.daily_backup()
        restored=Path(self.tmp.name)/"restored"
        shutil.unpack_archive(str(z),restored)
        st=Store(restored)
        self.assertEqual(st.get_note(n["id"])["body"],"keyword sentinel")
        row=st.file_row(f["id"])
        self.assertEqual(asset_path(restored,row["sha"],row["name"]).read_bytes(),b"example")
        self.assertEqual(st.profile()["name"],"Test")
        self.assertTrue((restored/e["path"]).exists())
    def test_legacy_state_conflict(self):
        state={"schema":8,"records":[{"id":"R1","title":"record"}],"tasks":[]}
        self.st.write_legacy({"rev":0,"data":state})
        self.assertEqual(Store(self.root).legacy()["data"],state)
        with self.assertRaises(Conflict):self.st.write_legacy({"rev":0,"data":state})
    def test_migrate_v12(self):
        n=self.note()
        f=self.st.import_file("example.txt",io.BytesIO(b"example"),7)
        old=Path(self.tmp.name)/"v12";old.mkdir();(old/"files").mkdir()
        with closing(sqlite3.connect(self.st.db)) as src, closing(sqlite3.connect(old/"workspace.sqlite3")) as dst:src.backup(dst)
        with closing(sqlite3.connect(self.st.db)) as c:
            rows=c.execute("select distinct sha,name from files").fetchall()
        for sha,name in rows:shutil.copyfile(asset_path(self.root,sha,name),old/"files"/sha)
        st=Store(old)
        self.assertEqual(st.get_note(n["id"])["title"],"alpha test")
        self.assertTrue((old/"workspace.sqlite3").exists())
        row=st.file_row(f["id"]);self.assertTrue(asset_path(old,row["sha"],row["name"]).exists())
    def test_search(self):
        n=self.note()
        self.assertTrue(any(r["id"]==n["id"] for r in search_context(self.st,"sentinel")))
        self.assertEqual(search_context(self.st,""),[])
    def test_lock(self):
        with WorkspaceLock(self.root):
            with self.assertRaises(RuntimeError):
                with WorkspaceLock(self.root):pass
    def test_export_validation(self):
        with self.assertRaises(ValueError):export_text(self.root,{"name":"x.exe","text":"no"})
        e=export_text(self.root,{"name":"../../safe.txt","text":"ok"})
        self.assertTrue((self.root/e["path"]).resolve().is_relative_to(self.root.resolve()))

class AssistantTests(unittest.TestCase):
    def test_confirmation_and_tls(self):
        with self.assertRaises(ValueError):assistant_chat({})
        obj=dict(approved=True,question="q",context="",model="m",endpoint="http://example.com/v1",mode="external")
        with self.assertRaises(ValueError):assistant_chat(obj)
        obj["mode"]="local"
        with self.assertRaises(ValueError):assistant_chat(obj)
    def test_real_local_stub(self):
        captured=[]
        class Stub(BaseHTTPRequestHandler):
            def do_POST(self):
                captured.append((self.path,json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                b=json.dumps({"choices":[{"message":{"content":"mock response"}}]}).encode()
                self.send_response(200);self.send_header("Content-Type","application/json");self.end_headers();self.wfile.write(b)
            def log_message(self,*args):pass
        server=HTTPServer(("127.0.0.1",0),Stub)
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        try:
            obj=dict(approved=True,question="q",context="selected excerpt",model="m",endpoint=f"http://127.0.0.1:{server.server_port}/v1",mode="local")
            self.assertEqual(assistant_chat(obj)["text"],"mock response")
            self.assertEqual(captured[0][0],"/v1/chat/completions")
            self.assertIn("selected excerpt",captured[0][1]["messages"][1]["content"])
            self.assertNotIn("tools",captured[0][1])
        finally:server.shutdown();server.server_close();t.join()

if __name__=="__main__":unittest.main()
