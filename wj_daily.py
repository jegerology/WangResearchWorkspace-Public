"""Local draft envelopes and fresh-directory backup recovery; no finalized data edits."""
import datetime as dt
import hashlib
import json
import re
import tempfile
from pathlib import Path
from uuid import uuid4

from wj_core import workspace_restore

RESTORE_MAX = 512 * 1024 * 1024
DRAFT_MAX = 2 * 1024 * 1024
DRAFT_DDL = """CREATE TABLE IF NOT EXISTS authored_drafts (
    kind TEXT NOT NULL, entry_id TEXT NOT NULL, token TEXT NOT NULL,
    base TEXT NOT NULL, updated TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(kind, entry_id)
);"""
KINDS = frozenset(('records', 'methodEdits'))
PRINT_FIELDS = ('title', 'date', 'materials', 'method', 'result', 'notes')


def _key(kind, entry):
    if not isinstance(kind, str) or kind not in KINDS or not isinstance(entry, str) or len(entry)>250:
        raise ValueError('不支持的草稿目标')
    return kind, entry


def _state(c):
    rev, raw = tuple(c.execute('SELECT rev,payload FROM legacy WHERE id=1').fetchone())
    return rev, json.loads(raw) if raw else {}


def is_new_draft_entry(entry):
    return isinstance(entry,str) and (entry=='' or re.fullmatch(r'draft-new:[0-9a-f]{32}',entry) is not None)


def _base(s, kind, entry):
    if not entry:
        return 'new'
    seq = s.get(kind, [])
    for r in seq.values() if isinstance(seq, dict) else seq:
        if r.get('id') == entry:
            if r.get('_wj_deleted'):return None
            raw = json.dumps(r, ensure_ascii=True, sort_keys=True, separators=(',', ':'))
            return hashlib.sha256(raw.encode('ascii')).hexdigest()
    return 'new' if is_new_draft_entry(entry) else None


def _draft_title(payload):
    # A damaged draft must not hide other recoverable entries from the list.
    try:
        title=json.loads(payload).get('values',{}).get('title','')
        return title[:120] if isinstance(title,str) else ''
    except (ValueError,TypeError,AttributeError):
        return ''


def drafts(store, kind, entry=None):
    if entry is not None:
        _key(kind, entry)
    elif not isinstance(kind,str) or kind not in KINDS:
        raise ValueError('不支持的草稿类型')
    with store.lock, store.connect() as c:
        rev, state = _state(c)
        if entry is None:
            rows = c.execute('SELECT entry_id,base,updated,payload FROM authored_drafts WHERE kind=? ORDER BY updated DESC,entry_id', (kind,))
            return {'items':[{'entry':r['entry_id'],'updated':r['updated'],
                              'title':_draft_title(r['payload']),
                              'stale':_base(state,kind,r['entry_id'])!=r['base']} for r in rows]}
        base = _base(state, kind, entry)
        row = c.execute('SELECT token,base,updated,payload FROM authored_drafts WHERE kind=? AND entry_id=?',(kind,entry)).fetchone()
        if row is None:
            return {'base':base,'draft':None,'rev':rev}
        return {'base':base,'draft':{'token':row['token'],'base':row['base'],'updated':row['updated'],
            'stale':base!=row['base'],**json.loads(row['payload'])},'rev':rev}


def _token(v):
    if not isinstance(v,str) or (v and not re.fullmatch('[a-f0-9]{32}',v)):
        raise ValueError('草稿版本无效')
    return v


def _current(c, kind, entry, token, conflict):
    cur=c.execute('SELECT token,base FROM authored_drafts WHERE kind=? AND entry_id=?',(kind,entry)).fetchone()
    if (cur['token'] if cur else '')!=token:
        raise conflict('草稿已在另一窗口修改；不能覆盖，请保留本页内容并重新打开工作区')
    return cur


def change_draft(store, data, fields, conflict):
    if not isinstance(data,dict):
        raise ValueError('草稿格式无效')
    kind, entry = _key(data.get('kind'), data.get('entry'))
    token=_token(data.get('token'))
    op=data.get('action')
    if op not in ('put','discard'):
        raise ValueError('不支持的草稿操作')
    with store.lock, store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        previous=_current(c,kind,entry,token,conflict)
        if op=='discard':
            c.execute('DELETE FROM authored_drafts WHERE kind=? AND entry_id=?',(kind,entry))
            return {'discarded':True}
        _, state=_state(c)
        base=_base(state,kind,entry)
        if base is None or data.get('base')!=base or (previous and previous['base']!=base):
            raise conflict('正式记录已变化；草稿不能覆盖新内容')
        value=data.get('values')
        if not isinstance(value,dict) or not set(value).issubset(fields[kind]) or any(not isinstance(x,str) or len(x)>100000 for x in value.values()):
            raise ValueError('只允许有效的草稿文本字段')
        refs={}
        for name in ('linked_sops','knowledge_ids'):
            if name not in data:continue
            ids=data[name]
            if not isinstance(ids,list) or len(ids)>200 or any(not isinstance(x,str) or not x or len(x)>250 for x in ids) or len(set(ids))!=len(ids):
                raise ValueError('草稿关联格式无效')
            refs[name]=ids
        payload=json.dumps({'values':value,**refs},ensure_ascii=False,separators=(',',':'))
        if len(payload.encode())>DRAFT_MAX:
            raise ValueError('草稿超过 2 MiB，未覆盖上一次已保存草稿')
        new=uuid4().hex; updated=dt.datetime.now().astimezone().isoformat(timespec='seconds')
        c.execute("""INSERT INTO authored_drafts VALUES(?,?,?,?,?,?) ON CONFLICT(kind,entry_id)
          DO UPDATE SET token=excluded.token,base=excluded.base,updated=excluded.updated,payload=excluded.payload""",
                  (kind,entry,new,base,updated,payload))
        return {'token':new,'updated':updated}


def consume_draft(c, request, conflict):
    """Run in the same transaction as the finalized legacy write."""
    if not isinstance(request,dict) or set(request)!={'kind','entry','token'}:
        raise ValueError('草稿完成标记无效')
    kind, entry = _key(request['kind'],request['entry'])
    token = _token(request['token'])
    if not token:
        raise ValueError('没有可完成的草稿')
    cur=_current(c,kind,entry,token,conflict)
    _, state=_state(c)
    if cur['base']!=_base(state,kind,entry):
        raise conflict('正式记录已变化，既有草稿未被清除')
    c.execute('DELETE FROM authored_drafts WHERE kind=? AND entry_id=?',(kind,entry))


def restore_fresh(store, stream, size):
    if not 0<size<=RESTORE_MAX:
        raise ValueError('请选择 512 MiB 内的工作区 ZIP；更大的文件请使用离线恢复命令')
    # No browser-supplied local path. A UUID sibling is never the live workspace.
    parent=store.dir.resolve().parent
    target=parent/('WJ_restored_'+dt.date.today().isoformat()+'_'+uuid4().hex)
    # The upload staging path is outside the live workspace; the verifier separately checks
    # allowed paths, sizes, hashes, DB and referenced assets before it publishes.
    with tempfile.TemporaryDirectory(dir=parent,prefix='.wj-upload-') as td:
        archive=Path(td)/'input.zip'
        with archive.open('xb') as f:
            left=size
            while left:
                part=stream.read(min(left,1024*1024))
                if not part:
                    raise ValueError('ZIP 上传不完整；原工作区未改变')
                f.write(part);left-=len(part)
        from zipfile import BadZipFile
        try:
            out=workspace_restore(archive,target)
        except (BadZipFile,RuntimeError,EOFError,OverflowError) as e:
            raise ValueError('ZIP 损坏或不可读取；原工作区未改变') from e
    return {'path':str(out),'current_workspace_unchanged':True}
