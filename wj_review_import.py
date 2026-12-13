"""Explicit review-file import into existing versioned notes, not a remote watcher."""
import hashlib
from pathlib import Path
from wj_review_exchange import report, digest, MAX
from wj_note_files import report_markdown


def _text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c)<32 for c in value):
        raise ValueError('invalid title, category or file identity')
    return value.strip()


def import_review(store, obj, *, asset_path):
    """Store owns the workspace lock, note CAS and file catalog. No new schema.
    Task and result are user-selected, not proof that a remote model read the PDF.
    A second report for the same task is a conflict, never an overwrite.
    """
    fields = {'task','result','title','category','file_id','confirmed'}
    if type(obj) is not dict or set(obj)!=fields or obj['confirmed'] is not True:
        raise PermissionError('explicit import consent required')
    title=_text(obj['title'],200); category=_text(obj['category'],100)
    if not isinstance(obj['result'],str) or len(obj['result'])>MAX:
        raise ValueError('invalid result size')
    raw=obj['result'].encode('utf-8'); task=obj['task']; verified=report(task,raw)
    key='REVIEW-'+task['id']; file_id=obj['file_id']
    if not isinstance(file_id,str): raise ValueError('invalid file ID')
    if task['channel']=='work-local': file_id=_text(file_id,250)
    elif file_id: raise ValueError('DOI-only task cannot claim a verified PDF')
    source='精读交换 / '+task['channel']+'\n任务 SHA-256: '+digest(task)+'\n结果 SHA-256: '+verified['result_sha256']
    if task['doi']: source+='\nDOI: '+task['doi']
    if task['pdf_sha256']: source+='\nPDF SHA-256: '+task['pdf_sha256']
    body=report_markdown(task,raw,title=title)
    with store.lock:
        existing=store.get_note(key)
        if existing:
            first=existing if existing['version']==1 else next((n for n in store.history(key) if n['version']==1),None)
            if not first or first.get('source')!=source or first.get('file_id')!=file_id:
                raise ValueError('review task conflicts with existing note; create a new task')
            return {'state':'unchanged','note_id':key,'version':existing['version'],'review_required':True}
        if file_id:
            with store.connect() as c:
                row=c.execute('SELECT name,sha,size FROM files WHERE id=?',(file_id,)).fetchone()
            if row is None or row['sha']!=task['pdf_sha256'] or Path(row['name']).suffix.lower()!='.pdf' or not 0<row['size']<=64*1024*1024:
                raise ValueError('original PDF does not match task')
            path=asset_path(store.dir,row['sha'],row['name'])
            if path.resolve()!=path or not path.is_file() or path.stat().st_size!=row['size']:
                raise ValueError('original PDF unavailable')
            raw_pdf=path.read_bytes()
            if not raw_pdf.startswith(b'%PDF-') or hashlib.sha256(raw_pdf).hexdigest()!=row['sha']:
                raise ValueError('original PDF changed')
        note=store.save_note({'id':key,'version':0,'title':title,'category':category,
            'kind':'专业知识','status':'AI 精读草稿 · 待核验','source':source,'body':body,
            'file_id':file_id,'attachments':[],'change':'导入精读交换结果'})
        return {'state':'created','note_id':key,'version':note['version'],'review_required':True}
