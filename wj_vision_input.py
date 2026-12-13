"""Bounded local vision input preparation; never invokes a model or uploads images."""
import hashlib
import io

MAX_SOURCE = 16 * 1024 * 1024
MAX_PIXELS = 12_000_000
MAX_SIDE = 1280
MAX_OUTPUT = 2 * 1024 * 1024


def prepare_image(raw, *, confirmed=False):
    if confirmed is not True:
        raise PermissionError('请确认本次图片仅供本地视觉处理')
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_SOURCE:
        raise ValueError('无效的图片大小')
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(raw), formats=['PNG','JPEG','WEBP']) as source:
        if source.width * source.height > MAX_PIXELS or getattr(source,'n_frames',1)!=1:
            raise ValueError('图片像素超限或包含多帧')
        with ImageOps.exif_transpose(source) as oriented:
            original_size=list(oriented.size)
            rgba=oriented.convert('RGBA')
            rgba.thumbnail((MAX_SIDE,MAX_SIDE),Image.Resampling.LANCZOS)
            clean=Image.new('RGB',rgba.size,'white')
            clean.paste(rgba,mask=rgba.getchannel('A'))
            buffer=io.BytesIO()
            clean.save(buffer,format='JPEG',quality=92,optimize=True)
            sanitized=buffer.getvalue(); size=list(clean.size)
            rgba.close(); clean.close()
    if len(sanitized)>MAX_OUTPUT: raise ValueError('视觉输入超过传输上限')
    return {'source_sha256':hashlib.sha256(raw).hexdigest(),
            'input_sha256':hashlib.sha256(sanitized).hexdigest(),
            'original_size':original_size,'input_size':size,'downscaled':size!=original_size,
            'mime':'image/jpeg','image_bytes':sanitized,'review_required':True,
            'network_allowed':False,'inferred':False,'saved':False}
