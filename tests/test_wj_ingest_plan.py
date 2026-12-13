import unittest
from wj_ingest_plan import plan, SURFACES

class SharedInputTests(unittest.TestCase):
    def test_all_surfaces_use_same_plan(self):
        results=[plan(b"%PDF-1.7",surface=s,page_states=["native","scan","suspect"]) for s in SURFACES]
        self.assertEqual({tuple(t["stage"] for t in r["tasks"]) for r in results},
                         {("native-text","ocr","ocr")})
        self.assertEqual(len({r["source_sha256"] for r in results}),1)
        self.assertTrue(all(r["requires_review"] and not r["network_allowed"] and not r["executed"] for r in results))
    def test_probe_and_force(self):
        self.assertEqual(plan(b"%PDF-1.7",surface="knowledge")["tasks"],[{"stage":"safe-pdf-probe"}])
        self.assertEqual(plan(b"%PDF-1.7",surface="knowledge",page_states=["native"],force_ocr=True)["tasks"][0]["stage"],"ocr")
    def test_disabled_ocr(self):
        self.assertEqual(plan(b"%PDF-1.7",surface="sop",page_states=["scan"],auto_ocr=False)["tasks"][0]["stage"],"await-ocr")
    def test_image_and_utf8(self):
        self.assertEqual(plan(b"\x89PNG\r\n\x1a\n",surface="experiment")["tasks"][1]["stage"],"ocr")
        self.assertEqual(plan("实验记录".encode(),surface="knowledge")["candidate_kind"],"text")
    def test_reject_unsupported(self):
        for raw in (b"\0",b"\xff",b""):
            with self.assertRaises(ValueError): plan(raw,surface="knowledge")
        with self.assertRaises(ValueError): plan(b"ok",surface="invalid")
        with self.assertRaises(ValueError): plan(b"%PDF-1.7",surface="knowledge",page_states=["invented"])
        with self.assertRaises(ValueError): plan(b"ok",surface="knowledge",page_states=["native"])
