"""Local shared document extraction. No database, network, or LLM calls.

Experimental trusted-input worker. Run behind a resource-limited isolated process
before accepting arbitrary untrusted files. Dependencies: Pillow, pypdfium2,
and host-approved Tesseract executable + language packs. No auto-install.
"""
import csv
from contextlib import closing
import hashlib
import io
import subprocess
from pathlib import Path
from time import monotonic

MAX_BYTES = 32 * 1024 * 1024
MAX_PIXELS = 12_000_000
MAX_PAGES = 100
MAX_TEXT = 200_000
LANGUAGES = {'eng', 'chi_sim', 'eng+chi_sim'}


def extract(raw, *, tesseract, language='eng+chi_sim', force_ocr=False,
            page_numbers=None, timeout=90):
    from PIL import Image, ImageOps
    import pypdfium2 as pdfium

    if type(raw) is not bytes or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError('invalid input size')
    if language not in LANGUAGES or type(force_ocr) is not bool:
        raise ValueError('invalid OCR options')
    if type(timeout) is not int or not 1 <= timeout <= 180:
        raise ValueError('invalid time budget')
    executable = Path(tesseract)
    if not executable.is_absolute() or not executable.is_file():
        raise ValueError('host-approved absolute executable required')
    deadline = monotonic() + timeout
    source = hashlib.sha256(raw).hexdigest()

    def remaining():
        seconds = deadline - monotonic()
        if seconds <= 0:
            raise TimeoutError('extraction deadline exceeded')
        return seconds

    def ocr(image, page):
        remaining()
        if image.width * image.height > MAX_PIXELS:
            raise ValueError('image exceeds pixel budget')
        image = image.convert('RGB')
        buffer = io.BytesIO()
        image.save(buffer, format='PNG')
        result = subprocess.run([str(executable), 'stdin', 'stdout', '-l', language,
                                 '--psm', '3', 'tsv'], input=buffer.getvalue(),
                                capture_output=True, timeout=remaining(), check=True)
        if len(result.stdout) > 4_000_000:
            raise ValueError('OCR output exceeds budget')
        rows = csv.DictReader(io.StringIO(result.stdout.decode('utf-8')), delimiter='\t')
        words, lines = [], {}
        for row in rows:
            word = row['text'].strip()
            if row['level'] != '5' or not word:
                continue
            confidence = float(row['conf'])
            x, y, w, h = (int(row[k]) for k in ('left', 'top', 'width', 'height'))
            if not (0 <= x <= x+w <= image.width and 0 <= y <= y+h <= image.height and 0 <= confidence <= 100):
                raise ValueError('invalid OCR coordinates or confidence')
            words.append({'text': word, 'confidence': confidence, 'box_px': [x,y,w,h]})
            lines.setdefault(tuple(row[k] for k in ('block_num','par_num','line_num')), []).append(word)
        text = '\n'.join(' '.join(line) for line in lines.values())
        if len(text) > MAX_TEXT:
            raise ValueError('page text exceeds budget')
        return {'page':page, 'method':'ocr', 'text':text, 'words':words,
                'raster_size':[image.width,image.height], 'coordinate_space':'rendered-image-pixels',
                'review_required':True}

    pages = []
    if raw.startswith(b'%PDF-'):
        with pdfium.PdfDocument(raw) as doc:
            if len(doc) > MAX_PAGES:
                raise ValueError('PDF exceeds page budget')
            selected = list(range(1,len(doc)+1)) if page_numbers is None else page_numbers
            if (type(selected) is not list or not selected or len(set(selected)) != len(selected)
                    or any(type(n) is not int or not 1 <= n <= len(doc) for n in selected)):
                raise ValueError('invalid page selection')
            for n in selected:
                remaining()
                with closing(doc[n-1]) as page:
                    with closing(page.get_textpage()) as textpage:
                        text = textpage.get_text_range().strip()
                    if len(text) > MAX_TEXT:
                        raise ValueError('page text exceeds budget')
                    if text and not force_ocr:
                        pages.append({'page':n,'method':'native','text':text,'words':[],
                                      'review_required':True,'warning':'Embedded images and damaged text layers may need forced OCR.'})
                    else:
                        w,h = page.get_size()
                        scale = 200 / 72
                        if w <= 0 or h <= 0 or (w*scale+2)*(h*scale+2)>MAX_PIXELS:
                            raise ValueError('render exceeds pixel budget')
                        with closing(page.render(scale=scale)) as bitmap:
                            pages.append(ocr(bitmap.to_pil(),n))
    else:
        if page_numbers is not None and page_numbers != [1]:
            raise ValueError('image has one page')
        with Image.open(io.BytesIO(raw), formats=['PNG','JPEG']) as image:
            if image.width*image.height > MAX_PIXELS or getattr(image,'n_frames',1)!=1:
                raise ValueError('image exceeds budget or is animated')
            pages.append(ocr(ImageOps.exif_transpose(image),1))
    remaining()
    return {'source_sha256':source,'pages':pages,'engine':'tesseract+pdfium',
            'language':language,'saved':False,'review_required':True}
