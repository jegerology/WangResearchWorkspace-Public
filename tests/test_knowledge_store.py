import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from wj_knowledge_store import KnowledgeStore, Conflict, digest, revision_id, remote_envelope


def meta(**changes):
    return dict(title="Synthetic knowledge", category="enzyme", kind="knowledge",
                review="verified", format="markdown", attachments={}) | changes


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name)/"work.db"
        self.s = KnowledgeStore(self.db)
        self.count = 0

    def op(self):
        self.count += 1
        return dict(op=f"op-{self.count}", actor="synthetic-user")

    def stage(self, body, v=1, parent=None, m=None, source="catalog-a", slug="doc", deleted=False, assets=None):
        m = m or meta()
        h = revision_id(remote_envelope(source, slug, v, parent, body, m, deleted))
        return self.s.stage(source, slug, v, parent, body, m, h, deleted=deleted, assets=assets)

    def installed(self, body=b"base", m=None):
        o = self.stage(body, m=m)
        return self.s.resolve(self.s.preview(o["id"]), "take_remote", approved=True, **self.op())

    def table(self, name):
        with closing(sqlite3.connect(self.db)) as c:
            return c.execute("SELECT COUNT(*) FROM "+name).fetchone()[0]

    def test_stage_is_inert_and_replay_idempotent(self):
        o = self.stage(b"base")
        self.assertIsNone(self.s.get(o["id"])["body"])
        self.assertEqual(self.stage(b"base"), o)
        self.assertEqual(self.table("kc_stage_events"), 1)
        n = self.s.resolve(self.s.preview(o["id"]), "take_remote", **self.op())
        self.assertEqual(self.s.get(n["id"])["body"], b"base")
        nxt = self.stage(b"v2", 2, n["seen"])
        self.assertEqual(self.stage(b"base"), nxt)
        self.assertEqual(self.table("kc_stage_events"), 2)

    def test_source_namespaces_and_same_titles_do_not_coalesce(self):
        a = self.stage(b"same")
        b = self.stage(b"same", source="catalog-b")
        local = self.s.create_local(b"same", meta(), **self.op())
        self.assertEqual(len({a["id"], b["id"], local["id"]}), 3)
        self.assertEqual(self.table("kc_blobs"), 1)
        self.assertEqual(self.table("kc_objects"), 3)

    def test_metadata_only_change_and_parent_identity(self):
        a = self.installed()
        b = self.stage(b"base", 2, a["seen"], meta(category="chemistry"))
        self.assertNotEqual(a["seen"], b["seen"])
        self.assertEqual(self.s.preview(a["id"])["state"], "remote_only")
        with self.assertRaises(Conflict):
            self.stage(b"next", 3, digest(b"base"))
        self.stage(b"next", 3, b["seen"])

    def test_bad_hash_and_history_gap_are_atomic(self):
        with self.assertRaises(Conflict):
            self.s.stage("catalog-a", "doc", 1, None, b"base", meta(), "0"*64)
        with self.assertRaises(Conflict):
            self.stage(b"gap", 2, "0"*64)
        self.assertEqual(self.table("kc_objects"), 0)
        self.assertEqual(self.table("kc_blobs"), 0)

    def test_cas_after_local_edit_and_remote_stage(self):
        a = self.installed()
        b = self.stage(b"remote", 2, a["seen"])
        plan = self.s.preview(a["id"])
        e = self.s.edit(a["id"], b["generation"], b"local", meta(), **self.op())
        with self.assertRaises(Conflict):
            self.s.resolve(plan, "take_remote", **self.op())
        plan = self.s.preview(a["id"])
        self.stage(b"remote3", 3, b["seen"])
        with self.assertRaises(Conflict):
            self.s.resolve(plan, "take_remote", **self.op())
        self.assertEqual(self.s.get(a["id"])["body"], b"local")

    def test_keep_local_does_not_advance_base(self):
        a = self.installed()
        e = self.s.edit(a["id"], a["generation"], b"local", meta(), **self.op())
        b = self.stage(b"remote", 2, a["seen"])
        n = self.s.resolve(self.s.preview(a["id"]), "keep_local", **self.op())
        self.assertEqual(n["accepted"], a["accepted"])
        self.assertEqual(n["working"], e["working"])
        self.assertEqual(self.s.preview(a["id"])["state"], "reviewed_local")
        self.assertEqual(self.s.preview(a["id"], reconsider=True)["state"], "diverged")
        self.stage(b"new remote", 3, b["seen"])
        p = self.s.preview(a["id"])
        self.assertEqual(p["state"], "diverged")
        self.assertEqual(p["base"], a["accepted"])

    def test_merge_retains_three_versions_and_annotation(self):
        a = self.installed()
        aid = self.s.annotate(a["id"], a["working"], b"annotation")
        e = self.s.edit(a["id"], a["generation"], b"local", meta(), **self.op())
        b = self.stage(b"remote", 2, a["seen"])
        plan = self.s.preview(a["id"])
        self.assertEqual(plan["state"], "diverged")
        with self.assertRaises(Conflict):
            self.s.resolve(plan, "merge_draft", body=b"merged", meta=meta(), **self.op())
        n = self.s.resolve(plan, "merge_draft", body=b"merged", meta=meta(), approved=True, **self.op())
        self.assertEqual(n["accepted"], b["seen"])
        self.assertEqual(self.s.get(a["id"], e["working"])["body"], b"local")
        self.assertEqual(self.s.get(a["id"], a["working"])["body"], b"base")
        self.assertEqual(self.s.get(a["id"], b["seen"])["body"], b"remote")
        self.assertEqual(self.s.get(a["id"])["body"], b"merged")
        self.assertEqual(self.s.annotations(a["id"])[0]["id"], aid)

    def test_idempotent_resolution_and_operation_reuse(self):
        o = self.stage(b"base")
        p = self.s.preview(o["id"])
        args = self.op()
        a = self.s.resolve(p, "take_remote", **args)
        self.assertEqual(self.s.resolve(p, "take_remote", **args), a)
        with self.assertRaises(Conflict):
            self.s.resolve(p, "keep_local", **args)
        self.assertEqual(self.table("kc_events"), 1)

    def test_local_tombstone_and_explicit_restore(self):
        a = self.installed(b"verse\r\n")
        with self.assertRaises(Conflict):
            self.s.edit(a["id"], a["generation"], b"lost", meta(), deleted=True, **self.op())
        self.s.edit(a["id"], a["generation"], b"verse\r\n", meta(), deleted=True, **self.op())
        b = self.stage(b"new verse", 2, a["seen"])
        p = self.s.preview(a["id"])
        self.assertEqual(p["state"], "local_tombstone")
        with self.assertRaises(Conflict):
            self.s.resolve(p, "take_remote", **self.op())
        restored = self.s.restore(a["id"], b["generation"], a["working"], **self.op())
        self.assertEqual(self.s.get(a["id"])["body"], b"verse\r\n")
        self.assertNotEqual(restored["working"], a["working"])
        self.assertEqual(restored["accepted"], a["accepted"])

    def test_remote_withdrawal_does_not_delete(self):
        a = self.installed()
        self.stage(b"base", 2, a["seen"], deleted=True)
        p = self.s.preview(a["id"])
        self.assertEqual(p["state"], "deletion_review")
        self.assertEqual(p["choices"], ["keep_local"])
        self.s.resolve(p, "keep_local", **self.op())
        self.assertEqual(self.s.get(a["id"])["body"], b"base")

    def test_sop_pending_even_when_same_body(self):
        m = meta(kind="sop")
        a = self.stage(b"10 mM", m=m)
        p = self.s.preview(a["id"])
        with self.assertRaises(Conflict):
            self.s.resolve(p, "take_remote", **self.op())
        a = self.s.resolve(p, "take_remote", approved=True, **self.op())
        self.stage(b"10 mM", 2, a["seen"], meta(kind="sop", review="pending"))
        p = self.s.preview(a["id"])
        self.assertTrue(p["approval_required"])
        with self.assertRaises(Conflict):
            self.s.resolve(p, "take_remote", **self.op())

    def test_unapproved_stage_cannot_restore(self):
        a = self.installed()
        b = self.stage(b"new", 2, a["seen"])
        with self.assertRaises(Conflict):
            self.s.restore(a["id"], b["generation"], b["seen"], **self.op())

    def test_separate_is_distinct_and_preserves_local(self):
        a = self.installed()
        self.s.edit(a["id"], a["generation"], b"local", meta(), **self.op())
        b = self.stage(b"remote", 2, a["seen"])
        n = self.s.resolve(self.s.preview(a["id"]), "save_separate", **self.op())
        self.assertEqual(self.s.get(n["separate_id"])["body"], b"remote")
        self.assertEqual(self.s.get(a["id"])["body"], b"local")
        self.assertEqual(n["accepted"], a["accepted"])
        self.assertNotIn("save_separate", self.s.preview(a["id"], reconsider=True)["choices"])

    def test_missing_and_corrupt_attachments_rollback(self):
        data = b"synthetic attachment"
        h = digest(data)
        m = meta(attachments={"asset":h})
        with self.assertRaises(Conflict):
            self.stage(b"body", m=m)
        self.assertEqual(self.table("kc_objects"), 0)
        a = self.stage(b"body", m=m, assets={h:data})
        self.assertEqual(self.table("kc_blobs"), 2)
        with self.assertRaises(ValueError):
            self.stage(b"changed", 2, a["seen"], m, assets={h:b"bad"})
        self.assertEqual(self.s.preview(a["id"])["remote"], a["seen"])

    def test_fault_after_revision_insertion_rolls_back(self):
        a = self.installed()
        self.s.edit(a["id"], a["generation"], b"local", meta(), **self.op())
        self.stage(b"remote", 2, a["seen"])
        p = self.s.preview(a["id"])
        before = [self.table(n) for n in ("kc_revisions","kc_blobs","kc_events")]
        with patch.object(self.s, "_event", side_effect=RuntimeError("injected failure")):
            with self.assertRaises(RuntimeError):
                self.s.resolve(p, "merge_draft", body=b"merged", meta=meta(), approved=True, **self.op())
        self.assertEqual(before, [self.table(n) for n in ("kc_revisions","kc_blobs","kc_events")])
        self.assertEqual(self.s.preview(a["id"]), p)
        self.assertEqual(self.s.get(a["id"])["body"], b"local")

    def test_backup_reopen_preserves_full_history(self):
        a = self.installed()
        self.s.annotate(a["id"], a["working"], b"note")
        e = self.s.edit(a["id"], a["generation"], b"local", meta(), **self.op())
        self.stage(b"remote", 2, a["seen"])
        dest = Path(self.tmp.name)/"backup.db"
        with closing(sqlite3.connect(self.db)) as c, closing(sqlite3.connect(dest)) as d:
            c.backup(d)
        restored = KnowledgeStore(dest)
        self.assertEqual(restored.preview(a["id"]), self.s.preview(a["id"]))
        self.assertEqual(restored.history(a["id"]), self.s.history(a["id"]))
        self.assertEqual(restored.annotations(a["id"]), self.s.annotations(a["id"]))
        self.assertEqual(restored.events(a["id"]), self.s.events(a["id"]))
        self.assertEqual(restored.get(a["id"])["body"], b"local")

    def test_strict_text_and_types(self):
        for body in (b"a\0b", b"\xff", bytearray(b"not immutable")):
            with self.assertRaises((ValueError, UnicodeError)):
                self.stage(body)
        with self.assertRaises(ValueError):
            self.stage(b"body", deleted="false")
        with self.assertRaises(ValueError):
            self.stage(b"body", v=True)
        self.assertEqual(self.table("kc_objects"), 0)

    def test_integrity_tamper_detected(self):
        a = self.installed()
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("UPDATE kc_blobs SET content=? WHERE sha=?", (b"damaged", digest(b"base")))
        with self.assertRaises(Conflict):
            self.s.preview(a["id"])

    def test_concurrent_writers_one_winner(self):
        import concurrent.futures
        import threading
        a = self.installed()
        barrier = threading.Barrier(2)
        def writer(i):
            other = KnowledgeStore(self.db)
            barrier.wait(timeout=5)
            try:
                other.edit(a["id"], a["generation"], str(i).encode(), meta(), op=f"thread-{i}", actor="test")
                return "ok"
            except Conflict:
                return "stale"
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(writer, (1, 2))), ["ok", "stale"])
        self.assertEqual(self.table("kc_events"), 2)

    def test_two_connections_serialize_and_reject_stale_write(self):
        a = self.installed()
        other = KnowledgeStore(self.db)
        self.s.edit(a["id"], a["generation"], b"first", meta(), **self.op())
        with self.assertRaises(Conflict):
            other.edit(a["id"], a["generation"], b"second", meta(), **self.op())
        self.assertEqual(other.get(a["id"])["body"], b"first")


if __name__ == "__main__":
    unittest.main()
