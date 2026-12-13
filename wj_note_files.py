"""Readable derived note tree; host serializes writes and authorizes all input.
Not a canonical store, external edit importer, or untrusted filesystem sandbox.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

MODULES = {'knowledge', 'literature', 'projects', 'personal', 'sop', 'experiments'}
TOKEN = re.compile(r'[a-z0-9][a-z0-9_-]{0,63}')
HASH = re.compile(r'[a-f0-9]{64}')
MAX_ATTACHMENT = 32 * 1024 * 1024
EXTENSIONS = {'.pdf', '.png', '.jpg', '.jpeg', '.webp', '.docx', '.xlsx', '.csv', '.txt', '.zip'}
HEADINGS = {'abstract':'摘要','background':'研究背景','methods':'材料与方法','figures':'图表解读',
            'results':'结果','innovation':'创新性','limitations':'局限性','relevance':'课题关联'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def token(value):
    if not isinstance(value,str) or not TOKEN.fullmatch(value) or value in {'con','prn','aux','nul',*(f'{p}{i}' for p in ('com','lpt') for i in range(10))}:
        raise ValueError('invalid directory identity')
    return value


def literal(value):
    if not isinstance(value,str) or '\0' in value:
        raise ValueError('invalid text')
    return re.sub(r'([\\`*_{}\[\]()#+.!<>|~-])',r'\\\1',value)


def report_markdown(task, raw, *, title):
    from wj_review_exchange import report
    result = report(task,raw)
    lines = ['# '+literal(title), '', '> AI 精读草稿；原文证据尚待人工核验。', '',
             '任务 ID：'+result['task_id'], '报告 SHA-256：'+result['result_sha256'], '']
    for row in result['sections']:
        lines.extend(['## '+HEADINGS[row['heading']], '', literal(row['text']), ''])
    return '\n'.join(lines)


def _attachment(name, raw):
    if not isinstance(name,str) or not name or len(name)>250 or any(ord(c)<32 for c in name):
        raise ValueError('invalid display name')
    if type(raw) is not bytes or not 0<len(raw)<=MAX_ATTACHMENT:
        raise ValueError('invalid attachment bytes')
    ext=Path(name).suffix.lower()
    ext=ext if ext in EXTENSIONS else '.bin'
    if ext=='.pdf' and not raw.startswith(b'%PDF-'): raise ValueError('PDF signature mismatch')
    if ext=='.png' and not raw.startswith(b'\x89PNG\r\n\x1a\n'): raise ValueError('PNG signature mismatch')
    if ext in ('.jpg','.jpeg') and not raw.startswith(b'\xff\xd8\xff'): raise ValueError('JPEG signature mismatch')
    if ext=='.webp' and not (raw[:4]==b'RIFF' and raw[8:12]==b'WEBP'): raise ValueError('WebP signature mismatch')
    filename=sha(raw)+ext
    path='attachments/'+filename
    label=literal(name)
    link=f'[{label}]({path})'
    if ext in ('.png','.jpg','.jpeg','.webp'): link='!'+link
    elif ext=='.pdf': link=f'![[{path}]]\n\n'+link
    return filename,link


def _directory(root, parts):
    path=root
    for part in parts:
        path=path/part
        if path.is_symlink(): raise ValueError('symlink refused')
        path.mkdir(exist_ok=True)
        if path.resolve()!=path or not path.is_dir(): raise ValueError('unsafe directory')
    return path


def materialize(root, *, module, category, object_id, revision, markdown, attachments=(), confirmed=False):
    """Create a revision snapshot under exports/workspace-view; never overwrite.
    Caller supplies a trusted workspace and serializes access. Return relative paths.
    Existing copies are checked, including notes changed by an outside editor.
    """
    if confirmed is not True: raise PermissionError('explicit host confirmation required')
    if module not in MODULES or not isinstance(revision,str) or not HASH.fullmatch(revision): raise ValueError('invalid module/revision')
    category=token(category); object_id=token(object_id)
    if not isinstance(markdown,str) or '\0' in markdown or len(markdown.encode())>2_000_000: raise ValueError('invalid markdown')
    if len(attachments)>64: raise ValueError('attachment count exceeds budget')
    payload={}; links=[]; total=0
    for name,raw in attachments:
        filename,link=_attachment(name,raw); total+=len(raw)
        if total>64*1024*1024: raise ValueError('total attachment budget exceeded')
        payload['attachments/'+filename]=raw; links.append(link)
    text=markdown.rstrip()+'\n'
    if links: text+='\n## 附件\n\n'+'\n\n'.join(links)+'\n'
    payload['note.md']=text.encode()
    manifest={'module':module,'category':category,'object_id':object_id,'revision':revision,
              'files':{k:sha(v) for k,v in sorted(payload.items())}}
    payload['manifest.json']=json.dumps(manifest,ensure_ascii=False,sort_keys=True).encode()
    root=Path(root).resolve(strict=True)
    parent=_directory(root,['exports','workspace-view',module,category,object_id])
    dest=parent/revision
    def verify():
        if dest.is_symlink() or not dest.is_dir(): raise ValueError('unsafe snapshot directory')
        for name,data in payload.items():
            path=dest/name
            if path.resolve()!=path or not path.is_file() or path.stat().st_size!=len(data) or sha(path.read_bytes())!=sha(data):
                raise ValueError('existing snapshot changed; review external edits')
    if dest.exists() or dest.is_symlink(): verify(); state='unchanged'
    else:
        tmp=Path(tempfile.mkdtemp(prefix='.wj-',dir=parent))
        try:
            for name,data in payload.items():
                path=tmp/name; path.parent.mkdir(exist_ok=True)
                with path.open('xb') as f: f.write(data); f.flush(); os.fsync(f.fileno())
            if dest.exists() or dest.is_symlink(): raise ValueError('snapshot appeared concurrently')
            tmp.rename(dest)
        finally:
            if tmp.exists(): shutil.rmtree(tmp)
        verify(); state='created'
    return {'state':state,'note':(dest/'note.md').relative_to(root).as_posix(),
            'manifest':(dest/'manifest.json').relative_to(root).as_posix(),
            'canonical':False,'review_required':True}
