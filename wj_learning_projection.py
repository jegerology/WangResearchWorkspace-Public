"""Rebase supported learning-bundle image lines onto verified snapshot assets."""
import re

IMAGE = re.compile(r'\s*!\[([^\]\r\n]*)\]\((images/[^()\r\n]+)\)\s*')
ASSET = re.compile(r'[0-9a-f]{64}\.(?:png|jpg|jpeg|webp)')


def project_images(body, files, catalog):
    """catalog: current attachment ID -> (SHA-256, size, exported basename).

    Input is a note revision and its current attachment mapping. No filesystem
    access or decoding. Not a general Markdown sanitizer; other lines remain
    unchanged. A missing image never triggers a lookup by path or filename.
    """
    if not isinstance(body,str) or type(files) is not dict or type(catalog) is not dict:
        raise ValueError('invalid learning projection input')
    output=[]
    for line in body.splitlines(keepends=True):
        text=line.rstrip('\r\n')
        ending=line[len(text):]
        if not text.lstrip().startswith('!['):
            output.append(line)
            continue
        match=IMAGE.fullmatch(text)
        if not match or match[2] not in files:
            output.append('> 图片未关联或不支持；请查看当前附件。'+ending)
            continue
        alt, path=match.groups()
        row=files[path]
        if type(row) is not dict or type(row.get('id')) is not str:
            raise ValueError('invalid learning image mapping')
        actual=catalog.get(row['id'])
        if actual is None:
            output.append('> 图片已移除或未关联；请查看当前附件。'+ending)
            continue
        digest,size,filename=actual
        if (digest!=row.get('sha256') or size!=row.get('size') or
                not ASSET.fullmatch(filename) or filename.split('.')[0]!=digest):
            raise ValueError('learning image identity mismatch')
        # Escape alt-text punctuation; destination is a validated relative path.
        alt=re.sub(r'([\\`*_{}\[\]()#+.!<>|~-])',r'\\\1',alt)
        output.append('!['+alt+'](attachments/'+filename+')'+ending)
    return ''.join(output)
