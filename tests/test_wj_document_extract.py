import hashlib
import io
import shutil
import unittest
try:
    from PIL import Image, ImageDraw, ImageFont
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import ImageReader
    import pypdfium2
    HAS_OCR_DEPS = True
except ImportError:
    HAS_OCR_DEPS = False
from wj_document_extract import extract


@unittest.skipUnless(HAS_OCR_DEPS, 'optional OCR test dependencies unavailable')
class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.exe = shutil.which('tesseract')
        if not self.exe:
            self.skipTest('Tesseract not installed')
        image = Image.new('RGB',(1100,260),'white')
        try: font=ImageFont.truetype('DejaVuSans.ttf',62)
        except OSError: self.skipTest('fixture font unavailable')
        ImageDraw.Draw(image).text((30,70),'Enzyme activity 42', fill='black',font=font)
        b = io.BytesIO(); image.save(b,format='PNG'); self.image = b.getvalue()

    def run_extract(self, raw, **kw):
        return extract(raw,tesseract=self.exe,language='eng',**kw)

    def test_actual_image_ocr(self):
        result=self.run_extract(self.image)
        page=result['pages'][0]
        self.assertIn('Enzyme activity 42',page['text'])
        self.assertTrue(page['words']); self.assertEqual(page['method'],'ocr')
        self.assertEqual(result['source_sha256'],hashlib.sha256(self.image).hexdigest())
        self.assertFalse(result['saved'])

    def test_actual_mixed_pdf(self):
        b=io.BytesIO(); c=canvas.Canvas(b,pagesize=(612,300))
        c.drawString(20,220,'Native text 17'); c.showPage()
        c.drawImage(ImageReader(io.BytesIO(self.image)),20,100,width=550,height=130)
        c.showPage(); c.save(); raw=b.getvalue()
        pages=self.run_extract(raw)['pages']
        self.assertEqual([p['method'] for p in pages],['native','ocr'])
        self.assertIn('Native text 17',pages[0]['text'])
        self.assertIn('Enzyme activity 42',pages[1]['text'])
        self.assertEqual(self.run_extract(raw,page_numbers=[2])['pages'][0]['page'],2)
        self.assertEqual(self.run_extract(raw,page_numbers=[1],force_ocr=True)['pages'][0]['method'],'ocr')
        with self.assertRaises(ValueError): self.run_extract(raw,page_numbers=[3])

    def test_reject_invalid_options(self):
        with self.assertRaises(ValueError): extract(self.image,tesseract='tesseract',language='eng')
        with self.assertRaises(ValueError): self.run_extract(self.image,page_numbers=[2])
        with self.assertRaises(ValueError): extract(self.image,tesseract=self.exe,language='arbitrary')
