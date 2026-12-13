import unittest
from wj_model_router import choose_model

class RouterTests(unittest.TestCase):
    def setUp(self):
        self.approved = [
            dict(name="tiny", digest="a"*64, capabilities=["generate"], validated=True, tier=1, ram_mib=1000, vram_mib=0),
            dict(name="vision", digest="b"*64, capabilities=["generate", "vision"], validated=True, tier=2, ram_mib=2000, vram_mib=4000)]
        self.installed = [dict(name=x["name"], digest=x["digest"], local=True) for x in self.approved]
    def choose(self, task, **kw):
        return choose_model(task, self.approved, self.installed, ram_mib=3000, vram_mib=5000, **kw)
    def test_roles(self):
        self.assertEqual(self.choose("label", gpu_allowed=True)["name"], "tiny")
        self.assertEqual(self.choose("vision", gpu_allowed=True)["name"], "vision")
        self.assertIsNone(self.choose("embedding", gpu_allowed=True))
    def test_budget(self):
        self.assertIsNone(self.choose("vision"))
        self.assertEqual(self.choose("answer")["name"], "tiny")
    def test_digest_and_approval(self):
        self.installed[1]["digest"] = "c"*64
        self.assertIsNone(self.choose("vision", gpu_allowed=True))
        self.installed[1]["digest"] = "b"*64
        self.approved[1]["validated"] = False
        self.assertIsNone(self.choose("vision", gpu_allowed=True))

if __name__ == "__main__":
    unittest.main()
