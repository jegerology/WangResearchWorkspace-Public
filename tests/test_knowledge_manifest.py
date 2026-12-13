import hashlib
import json
import unittest

from wj_knowledge_manifest import (
    KnowledgeManifestError, LocalRevision, parse_manifest, preview, verify_text,
)


def row(text=b"hello", **kw):
    return {
        "id": "alpha", "category": "general", "kind": "knowledge",
        "version": 1, "parent": None, "review": "verified",
        "sha256": hashlib.sha256(text).hexdigest(), **kw,
    }


def parse(*rows):
    return parse_manifest(json.dumps({"schema": "wj.knowledge/1", "items": rows}).encode())


class KnowledgeManifestTests(unittest.TestCase):
    def test_valid_utf8_keeps_exact_bytes(self):
        data = "样例\r\n".encode()
        self.assertEqual(verify_text(parse(row(data))[0], data), "样例\r\n")

    def test_reject_duplicate_and_unsafe_identifiers(self):
        for records in ((row(), row()), (row(id="../test"),), (row(category="https://host"),)):
            with self.subTest(records=records), self.assertRaises(KnowledgeManifestError):
                parse(*records)
        with self.assertRaises(KnowledgeManifestError):
            parse_manifest(b'{"schema":"wj.knowledge/1","schema":"wj.knowledge/1","items":[]}')

    def test_reject_unknown_fields_version_and_nontext_kind(self):
        for record in (row(exec="noop"), row(version=True), row(kind="script"), row(version=2)):
            with self.subTest(record=record), self.assertRaises(KnowledgeManifestError):
                parse(record)

    def test_local_edits_and_wrong_history_never_plan_apply(self):
        base, = parse(row())
        nxt, = parse(row(b"new", version=2, parent=base.sha256))
        dirty = {"alpha": LocalRevision(base, "0" * 64)}
        clean = {"alpha": LocalRevision(base, base.sha256)}
        self.assertEqual(preview([nxt], dirty)[0].state, "local_edit")
        self.assertEqual(preview([nxt], clean)[0].state, "eligible")
        gap, = parse(row(b"gap", version=3, parent=base.sha256))
        fork, = parse(row(b"fork", version=2, parent="f" * 64))
        self.assertEqual(preview([gap, fork], clean)[0].state, "history_required")
        self.assertEqual(preview([gap, fork], clean)[1].state, "history_required")
        self.assertEqual(preview([nxt], {})[0].state, "history_required")
        self.assertEqual(dirty["alpha"].working_sha256, "0" * 64)

    def test_equal_version_rewrite_and_older_revision(self):
        base, = parse(row())
        different, = parse(row(b"different"))
        later, = parse(row(b"later", version=2, parent=base.sha256))
        self.assertEqual(preview([base, different], {"alpha": LocalRevision(base, base.sha256)})[0].state, "unchanged")
        self.assertEqual(preview([different], {"alpha": LocalRevision(base, base.sha256)})[0].state, "conflict")
        self.assertEqual(preview([base], {"alpha": LocalRevision(later, later.sha256)})[0].state, "stale")

    def test_sop_and_unreviewed_content_always_require_review(self):
        sop, pending = parse(row(kind="sop"), row(id="beta", review="pending"))
        self.assertEqual([d.state for d in preview([sop, pending], {})], ["review_required"] * 2)
        self.assertEqual(preview([sop], {}, paused={"general"})[0].state, "paused")
        newer, = parse(row(b"v2", kind="sop", version=2, parent=sop.sha256))
        self.assertEqual(preview([newer], {"alpha": LocalRevision(sop, sop.sha256)})[0].state, "review_required")

    def test_bad_checksum_and_invalid_utf8(self):
        with self.assertRaises(KnowledgeManifestError):
            verify_text(parse(row())[0], b"changed")
        malformed = b"\xff"
        with self.assertRaises(KnowledgeManifestError):
            verify_text(parse(row(malformed))[0], malformed)


if __name__ == "__main__":
    unittest.main()
