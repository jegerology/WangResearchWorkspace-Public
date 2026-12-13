"""Local original PDF page raster preview; trusted local PDFs only.
No network, no writes, no change to text anchors. Native parser isolation is a
separate release gate; bounded pixel and concurrency limits are not a sandbox.
"""
from contextlib import closing
from io import BytesIO
from math import isfinite, sqrt, ceil
from threading import Lock

MAX_PIXELS=8_000_000
MAX_SIDE=3200
MAX_PNG=24*1024*1024
_RENDER=Lock()

def render_png(raw, page_no, width):
    if type(raw) is not bytes or not raw.startswith(b'%PDF-') or len(raw)>20*1024*1024:
        raise ValueError('无效或过大的 PDF')
    if type(page_no) is not int or not 1<=page_no<=300 or type(width) is not int or not 400<=width<=2400:
        raise ValueError('页码或渲染宽度超出范围')
    try:
        import pypdfium2 as pdfium
    except ImportError:
        raise ValueError('本地 PDF 原版渲染组件未安装；可继续文字阅读或下载原件') from None
    # PDFium calls must not overlap within a process.
    if not _RENDER.acquire(timeout=15):
        raise ValueError('PDF 渲染忙，请重试')
    try:
        with closing(pdfium.PdfDocument(raw)) as doc:
            if not 1<=len(doc)<=300 or page_no>len(doc):
                raise ValueError('PDF 页码超出范围')
            with closing(doc[page_no-1]) as page:
                w,h=page.get_size()
                if not all(isfinite(x) and x>0 for x in (w,h)):
                    raise ValueError('PDF 页面尺寸无效')
                scale=min(width/w,MAX_SIDE/max(w,h),sqrt(MAX_PIXELS/w/h)*.995)
                if not isfinite(scale) or scale<=0 or min(w,h)*scale<1 or ceil(w*scale)*ceil(h*scale)>MAX_PIXELS:
                    raise ValueError('PDF 页面尺寸超出渲染预算')
                with closing(page.render(scale=scale)) as bitmap:
                    with bitmap.to_pil() as image:
                        if image.width*image.height>MAX_PIXELS:
                            raise ValueError('PDF 渲染像素超限')
                        output=BytesIO()
                        image.save(output,format='PNG')
                        result=output.getvalue()
        if len(result)>MAX_PNG:
            raise ValueError('PDF 渲染输出超限')
        return result
    except ValueError:
        raise
    except Exception:
        raise ValueError('无法渲染原版 PDF；原件和批注未修改') from None
    finally:
        _RENDER.release()
