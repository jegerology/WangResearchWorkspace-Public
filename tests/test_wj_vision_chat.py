import io
import json
import unittest
from wj_vision_chat import build_vision_request

try:
    from PIL import Image
except ImportError:
    Image = None

@unittest.skipIf(Image is None, "optional Pillow unavailable")
class VisionChatTests(unittest.TestCase):
    def setUp(self):
        b = io.BytesIO()
        Image.new("RGB", (32, 16), "white").save(b, format="PNG")
        self.raw = b.getvalue()
        self.kw = dict(model="fixture", digest="a"*64, approved_vision={"fixture":"a"*64})
    def test_payload(self):
        result = build_vision_request(self.raw, "Read visible units", confirmed=True, **self.kw)
        p = json.loads(result["payload"])
        self.assertEqual(p["model"], "fixture")
        self.assertEqual(len(p["messages"][1]["images"]), 1)
        self.assertFalse(result["inferred"])
        self.assertTrue(result["requires_runtime_recheck"])
        self.assertNotIn("image_bytes", result["image"])
    def test_consent_and_pin(self):
        with self.assertRaises(PermissionError):
            build_vision_request(self.raw, "Read", **self.kw)
        self.kw["digest"] = "b"*64
        with self.assertRaises(PermissionError):
            build_vision_request(self.raw, "Read", confirmed=True, **self.kw)

if __name__ == "__main__":
    unittest.main()
