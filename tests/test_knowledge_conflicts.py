import unittest
from uuid import UUID

from wj_knowledge_conflicts import Key, Snapshot, classify, exact_identity_candidates


def snapshot(body, ident=1, source="catalog-a/doc-1", deleted=False):
    return Snapshot(Key(UUID(int=ident), source), body, deleted)


class KnowledgeConflictTests(unittest.TestCase):
    def test_concurrent_edits_retain_all_three_versions(self):
        base, local, remote = [snapshot(b) for b in (b"line\n", b"local\n", b"remote\n")]
        result = classify(base, local, remote)
        self.assertEqual(result.state, "diverged")
        self.assertEqual((result.base, result.local, result.remote), (base, local, remote))
        self.assertEqual(result.choices, ("keep_local", "take_remote", "merge_draft", "save_separate"))
        ldiff, rdiff = result.diffs()
        self.assertIn("+local\n", ldiff)
        self.assertIn("+remote\n", rdiff)

    def test_only_one_side_edited(self):
        base = snapshot(b"base")
        new = snapshot(b"next")
        self.assertEqual(classify(base, new, base).state, "local_only")
        self.assertEqual(classify(base, base, new).state, "remote_only")
        self.assertEqual(classify(base, new, new).state, "same_body")

    def test_local_tombstone_cannot_be_restored_by_remote(self):
        base = snapshot(b"base")
        tombstone = snapshot(b"base", deleted=True)
        result = classify(base, tombstone, snapshot(b"next"))
        self.assertEqual(result.state, "local_tombstone")
        self.assertEqual(result.choices, ())
        self.assertEqual(result.local.body, b"base")

    def test_remote_deletion_requires_review(self):
        base = snapshot(b"base")
        self.assertEqual(classify(base, base, snapshot(b"base", deleted=True)).state, "deletion_review")

    def test_identity_not_body_title_or_bare_uuid(self):
        base = snapshot(b"same")
        for other in (snapshot(b"same", 2), snapshot(b"same", source="catalog-b/doc-1")):
            with self.assertRaises(ValueError):
                classify(base, base, other)

    def test_dedup_preserves_linebreaks_scientific_differences_and_sources(self):
        items = tuple(snapshot(b, i, f"doc-{i}") for i, b in enumerate(
            (b"line\n10 mM", b"line\n10 mM", b"line\n100 mM", b"line\r\n10 mM", b"line\nnot 10 mM"), 1))
        self.assertEqual(exact_identity_candidates(items), ((items[0].key, items[1].key),))
        self.assertEqual(len(items), 5)
        with self.assertRaises(ValueError):
            exact_identity_candidates((items[0], items[0]))

    def test_large_diffs_require_section_view_without_losing_sources(self):
        base, remote = snapshot(b"line\n" * 1001), snapshot(b"updated")
        result = classify(base, base, remote)
        with self.assertRaises(ValueError):
            result.diffs()
        self.assertEqual(result.base.body, base.body)


if __name__ == "__main__":
    unittest.main()
