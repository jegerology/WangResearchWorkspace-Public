import hashlib
import io
import unittest
try:
    from PIL import Image, PngImagePlugin
    HAS_PIL=True
except ImportError:
    HAS_PIL=False
from wj_vision_input import prepare_image

@unittest.skipUnless(HAS_PIL,'optional vision image decoder unavailable')
class Tests(unittest.TestCase):
    def fixture(self):
        b=io.BytesIO(); meta=PngImagePlugin.PngInfo(); meta.add_text('Private','fixture-secret')
        with Image.new('RGBA',(1600,800),(255,0,0,0)) as im:
            im.save(b,format='PNG',pnginfo=meta)
        return b.getvalue()
    def test_real_decode_resize_strip(self):
        raw=self.fixture(); r=prepare_image(raw,confirmed=True)
        self.assertEqual(r['source_sha256'],hashlib.sha256(raw).hexdigest())
        self.assertEqual(r['input_size'],[1280,640]); self.assertTrue(r['downscaled'])
        self.assertFalse(r['network_allowed']); self.assertFalse(r['inferred'])
        with Image.open(io.BytesIO(r['image_bytes'])) as im:
            self.assertEqual(im.getpixel((0,0)),(255,255,255))
            self.assertNotIn('Private',im.info); self.assertFalse(im.getexif())
    def test_invalid_and_unapproved(self):
        with self.assertRaises(PermissionError): prepare_image(self.fixture())
        with self.assertRaises((ValueError,OSError)): prepare_image(b'not-image',confirmed=True)
    def test_pixel_budget(self):
        b=io.BytesIO()
        with Image.new('1',(4000,4000)) as im: im.save(b,format='PNG')
        with self.assertRaises(ValueError): prepare_image(b.getvalue(),confirmed=True)
