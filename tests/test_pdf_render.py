import importlib.util
import unittest
from io import BytesIO
from lit_fixture import sample_pdf
from wj_pdf_render import render_png

@unittest.skipUnless(importlib.util.find_spec('pypdfium2') and importlib.util.find_spec('PIL'),'PDF rendering dependencies absent')
class PDFRenderTests(unittest.TestCase):
    def test_two_real_pages_and_blank(self):
        from PIL import Image
        raw=sample_pdf()
        pages=[render_png(raw,n,1000) for n in (1,2,3)]
        self.assertNotEqual(pages[0],pages[1])
        for p in pages:
            with Image.open(BytesIO(p)) as im:
                self.assertEqual(im.format,'PNG')
                self.assertLessEqual(im.width*im.height,8_000_000)
        with self.assertRaises(ValueError):render_png(raw,4,1000)
        with self.assertRaises(ValueError):render_png(raw,1,9999)
        with self.assertRaises(ValueError):render_png(b'not pdf',1,1000)

if __name__=='__main__':unittest.main()
