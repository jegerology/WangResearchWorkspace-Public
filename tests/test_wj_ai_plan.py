import unittest
from wj_ai_plan import Engine, plan

class SharedAIPlanTests(unittest.TestCase):
    def setUp(self):
        self.engines = [
            Engine("tiny-fixture", "a"*64, "generate", "tiny", 1200, 0, 4096),
            Engine("standard-fixture", "b"*64, "generate", "standard", 4000, 3200, 8192, True),
            Engine("embedding-fixture", "c"*64, "embed", "embedding", 1400, 0, 4096),
            Engine("ocr-fixture", "d"*64, "ocr", "ocr", 1800, 0, 1),
        ]
        self.keys = {(e.identity,e.digest) for e in self.engines}
    def runplan(self, task, **kw):
        return plan(task, **(dict(engines=self.engines, trusted=self.keys,
            installed=self.keys, enabled=True, ram_mib=6000, cpu_threads=16) | kw))
    def test_tiny_only_for_low_risk(self):
        self.assertEqual(self.runplan("title")["engine"],"tiny-fixture")
        self.assertEqual(self.runplan("translate")["engine"],"standard-fixture")
        self.assertEqual(self.runplan("organize",ram_mib=2000)["state"],"no-approved-engine")
    def test_independent_capabilities(self):
        self.assertEqual(self.runplan("embed")["engine"],"embedding-fixture")
        self.assertEqual(self.runplan("ocr")["engine"],"ocr-fixture")
        self.assertEqual(self.runplan("calculate")["state"],"deterministic-tool-required")
    def test_light_no_gpu(self):
        x=self.runplan("summarize",gpu_allowed=True,vram_mib=8000)
        self.assertEqual((x["device"],x["cpu_threads"],x["keep_alive_seconds"]),("cpu-only",2,0))
    def test_gpu_requires_all_gates(self):
        x=self.runplan("summarize",profile="balanced",gpu_allowed=True,vram_mib=4000)
        self.assertEqual(x["device"],"gpu-eligible")
        self.assertEqual(self.runplan("summarize",profile="balanced",gpu_allowed=True,vram_mib=1000)["device"],"cpu-only")
    def test_no_untrusted_or_uninstalled(self):
        for field in ("trusted","installed"):
            self.assertEqual(self.runplan("title",**{field:set()})["state"],"no-approved-engine")
    def test_disabled_and_busy(self):
        self.assertEqual(self.runplan("title",enabled=False)["state"],"disabled")
        self.assertEqual(self.runplan("title",busy=True)["state"],"queued")
    def test_no_silent_context_reduction(self):
        self.assertEqual(self.runplan("summarize",context=8192)["state"],"context-budget-exceeded")
    def test_plan_never_executes(self):
        x=self.runplan("title")
        self.assertFalse(x["executed"] or x["saved"] or x["network_allowed"] or x["auto_download"])
        self.assertTrue(x["requires_runtime_verification"] and x["requires_review"])
