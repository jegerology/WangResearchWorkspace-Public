import unittest
from wj_external_search import search_snapshots

class ExternalSearchTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            dict(path=r"D:\Fixture\a.txt", text="Background\nclock paper tag", revision="r1", authorized=True),
            dict(path=r"D:\Fixture\b.txt", text="clock only", revision="r2", authorized=True),
            dict(path=r"D:\Fixture2\c.txt", text="clock paper secret", revision="r3", authorized=True),
            dict(path=r"D:\Fixture\d.txt", text="clock paper revoked", revision="r4", authorized=False)]
    def test_scope_rank_and_anchor(self):
        hits = search_snapshots("clock paper", self.rows, roots=[r"D:\Fixture"], enabled=True)
        self.assertEqual([h["revision"] for h in hits], ["r1", "r2"])
        self.assertEqual(hits[0]["line"], 2)
        self.assertEqual(hits[0]["quote"], "clock paper tag")
        self.assertTrue(hits[0]["requires_grant_recheck"])
    def test_default_and_budget(self):
        self.assertEqual(search_snapshots("clock", self.rows, roots=[r"D:\Fixture"]), [])
        with self.assertRaises(ValueError):
            search_snapshots("clock", self.rows * 100, roots=[r"D:\Fixture"], enabled=True)

if __name__ == "__main__":
    unittest.main()
