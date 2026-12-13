"""Direct ELN result attachments using existing immutable experiment evidence."""
import csv
import hashlib
import io
import json
import sqlite3
from pathlib import Path

from wj_core import asset_path
from wj_literature import ident, stamp
from wj_projects import change, object_key, require_project
from wj_recovery import blank, check_state
from wj_research_refs import context, snapshots

MAX_RESULT_BYTES = 64 * 1024 * 1024
EXTENSIONS = frozenset({'.png','.jpg','.jpeg','.webp','.pdf','.xlsx','.csv','.tsv',
                        '.txt','.docx','.pptx','.zip','.xvg','.pdb','.cif','.fasta','.faa','.fa',
                        '.py','.r','.md','.json','.inp','.mdp','.pml'})


def _project(c, record, expected_project):
    if not isinstance(expected_project, str):
        raise ValueError('需要当前实验所属项目')
    project = context(c, record) or ''
    if project != expected_project:
        raise ValueError('实验项目已变化；请刷新记录后重试')
    if project:
        require_project(c, project)
    return project


def read_results(store, record):
    record = ident(record, '实验记录 ID')
    with store.connect() as c:
        row = c.execute('SELECT payload FROM legacy WHERE id=1').fetchone()
        state = check_state(json.loads(row[0]) if row and row[0] else blank())
        if not any(x['id'] == record for x in state['records']):
            raise ValueError('实验记录不存在')
        return {'items': [x for x in snapshots(c, record) if x['kind'] == 'result']}


def attach(store, record, expected_project, name, stream, size, *, confirmed=False):
    """Catalog import commits first; project link + evidence commit together.
    If final attachment fails, report catalog recovery instead of claiming success.
    """
    if confirmed is not True:
        raise PermissionError('请确认将原件添加到该实验结果')
    record = ident(record, '实验记录 ID')
    if not isinstance(name,str) or not name or len(name)>180 or Path(name).suffix.lower() not in EXTENSIONS:
        raise ValueError('不支持该结果文件类型或文件名过长')
    if type(size) is not int or size<=0:
        raise ValueError('结果文件不能为空')
    # The host Store enforces the shared archive policy and disk safeguards.
    # Result preview and analysis retain their own bounded processing budgets.
    with store.connect() as c:
        _project(c,record,expected_project)
    imported = store.import_file(name,stream,size,index_text=False)
    fid = imported['id']
    try:
        with store.lock,store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            project = _project(c,record,expected_project)
            key = object_key(store,c,'asset',fid,verify=True)
            f = c.execute('SELECT name,size FROM files WHERE id=?',(fid,)).fetchone()
            if project:
                change(c,'asset',key,project,True)
            payload = dict(kind='result', file_id=fid, file_sha=key, title=name,
                           size=f['size'], project_id=project or None, pinned_at=stamp(),
                           origin='direct-result-upload', catalog_name=f['name'])
            result = c.execute('INSERT OR IGNORE INTO experiment_refs VALUES(?,?,?,?)',
                (record,'result',key,json.dumps(payload,ensure_ascii=False,sort_keys=True)))
            changed = result.rowcount==1
        return {'state':'attached','file_id':fid,'changed':changed,'reused':bool(imported.get('reused'))}
    except (ValueError,OSError,sqlite3.Error):
        return {'state':'imported_unlinked','file_id':fid,'changed':False,
                'message':'原件已保存在资料库，但实验关联未完成；刷新后重新导入可复用原件。'}


def table_preview(store, record, file_id):
    """Small UTF-8 CSV/TSV previews only; never evaluate spreadsheet formulas."""
    file_id = ident(file_id, '文件 ID')
    items = read_results(store, record)['items']
    item = next((x for x in items if x['file_id'] == file_id), None)
    if item is None:
        raise PermissionError('该文件不是本实验的结果附件')
    with store.connect() as c:
        row = c.execute('SELECT name,sha,size FROM files WHERE id=?',(file_id,)).fetchone()
    if row is None or row['sha'] != item['file_sha'] or row['size'] != item['size']:
        raise ValueError('附件身份不一致')
    suffix = Path(row['name']).suffix.lower()
    if suffix not in ('.csv','.tsv') or row['size'] > 256*1024:
        return {'state':'download_only','message':'此格式或文件大小暂不支持内嵌预览，请下载原件。'}
    path = asset_path(store.dir,row['sha'],row['name'])
    with path.open('rb') as f:
        raw = f.read(256*1024+1)
    if len(raw)!=row['size'] or hashlib.sha256(raw).hexdigest()!=row['sha']:
        raise ValueError('原件哈希校验失败')
    try:
        text = raw.decode('utf-8-sig')
        reader = csv.reader(io.StringIO(text,newline=''),delimiter=',' if suffix=='.csv' else '\t',strict=True)
        rows, truncated = [], False
        for i, cells in enumerate(reader):
            if i >= 12:
                truncated = True
                break
            truncated |= len(cells)>20 or any(len(x)>200 for x in cells[:20])
            rows.append([x[:200] for x in cells[:20]])
        return {'state':'preview','rows':rows,'truncated':bool(truncated),'source_sha256':row['sha']}
    except (UnicodeError,csv.Error):
        return {'state':'download_only','message':'无法可靠解析 UTF-8 表格，请下载原件。'}



def record_links(store, file_id):
    """Find experiment links for an exact catalog object, including archived records."""
    file_id = ident(file_id, '文件 ID')
    with store.connect() as c:
        key = object_key(store,c,'asset',file_id)
        row = c.execute('SELECT payload FROM legacy WHERE id=1').fetchone()
        state = check_state(json.loads(row[0]) if row and row[0] else blank())
        ids = {r[0] for r in c.execute(
            "SELECT record_id FROM experiment_refs WHERE kind='result' AND object_id=?",(key,))}
        records = [dict(id=x['id'],title=x.get('title') or x['id'],date=x.get('date') or '',
                        archived=bool(x.get('_wj_deleted'))) for x in state['records'] if x['id'] in ids]
        return {'records':records[:100],'truncated':len(records)>100}
