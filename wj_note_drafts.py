"""Recoverable local note drafts. Reuse the existing authored_drafts table."""
import json
import re
from uuid import uuid4
from datetime import datetime

KIND = 'note'
MAX_BYTES = 16 * 1024 * 1024
TEXT_FIELDS = ('title','category','kind','status','source','body','code','ext',
               'file','file_id','editor','change')

def _id(value):
    if type(value) is not str or not 1 <= len(value) <= 250 or any(ord(c)<32 for c in value):
        raise ValueError('笔记草稿标识无效')
    return value

def _base(c, entry):
    row = c.execute('SELECT version FROM notes WHERE id=?',(entry,)).fetchone()
    if row is not None:
        return row[0]
    return 0 if re.fullmatch(r'U-[0-9a-f]{32}',entry) else None

def _row(c, entry):
    return c.execute('SELECT token,base,updated,payload FROM authored_drafts WHERE kind=? AND entry_id=?',
                     (KIND,entry)).fetchone()

def _values(value):
    required=set((*TEXT_FIELDS,'page','attachments'))
    if type(value) is not dict or set(value)!=required:
        raise ValueError('笔记草稿必须提交完整字段快照；缺字段或多余字段均拒绝')
    if any(type(value.get(k,'')) is not str for k in TEXT_FIELDS):
        raise ValueError('笔记草稿仅接受文本字段')
    out = {k:value.get(k,'') for k in TEXT_FIELDS}
    page=value.get('page',0)
    ids=value.get('attachments',[])
    if type(page) is not int or not 0<=page<=2147483647:
        raise ValueError('页码无效')
    if (type(ids) is not list or len(ids)>100 or
            any(type(i) is not str or not i or len(i)>250 for i in ids) or len(set(ids))!=len(ids)):
        raise ValueError('笔记草稿附件无效')
    out.update(page=page,attachments=ids)
    raw=json.dumps(out,ensure_ascii=False,separators=(',',':'))
    if len(raw.encode('utf-8'))>MAX_BYTES:
        raise ValueError('笔记草稿超过16 MiB；此前保存未覆盖')
    return out,raw

def _token(value):
    if type(value) is not str or (value and not re.fullmatch(r'[0-9a-f]{32}',value)):
        raise ValueError('草稿令牌无效')
    return value

def _match(row, token, conflict):
    if (row['token'] if row is not None else '')!=token:
        raise conflict('笔记草稿已在其他窗口修改；未覆盖')

def read(store, entry=None):
    with store.lock,store.connect() as c:
        if entry is None:
            items=[]
            for row in c.execute('SELECT entry_id,base,updated,payload FROM authored_drafts WHERE kind=? ORDER BY updated DESC,entry_id',(KIND,)):
                try:
                    title=json.loads(row['payload']).get('title','')
                    title=title[:120] if isinstance(title,str) else ''
                except (ValueError,TypeError,AttributeError):
                    title=''
                items.append(dict(entry=row['entry_id'],updated=row['updated'],title=title,
                                  stale=str(_base(c,row['entry_id']))!=row['base']))
            return {'items':items}
        entry=_id(entry)
        base=_base(c,entry)
        row=_row(c,entry)
        if row is None:
            return {'base':base,'draft':None}
        values,_=_values(json.loads(row['payload']))
        return {'base':base,'draft':dict(token=row['token'],base=int(row['base']),
                updated=row['updated'],stale=str(base)!=row['base'],values=values)}

def change(store, request, conflict):
    if type(request) is not dict:
        raise ValueError('笔记草稿请求无效')
    action=request.get('action')
    entry=_id(request.get('entry'))
    token=_token(request.get('token'))
    if action=='finalize':
        if set(request)!={'action','entry','token'} or not token:
            raise ValueError('正式提交请求无效')
        with store.lock:
            with store.connect() as c:
                row=_row(c,entry)
                _match(row,token,conflict)
                if row is None or str(_base(c,entry))!=row['base']:
                    raise conflict('正式笔记已变化；原草稿保留')
                values,_=_values(json.loads(row['payload']))
                version=int(row['base'])
            return store.save_note({**values,'id':entry,'version':version},
                                   note_draft={'entry':entry,'token':token})
    if action not in ('put','discard'):
        raise ValueError('笔记草稿操作无效')
    expected={'action','entry','token'}|({'base','values'} if action=='put' else set())
    if set(request)!=expected:
        raise ValueError('笔记草稿请求字段无效')
    with store.lock,store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row=_row(c,entry)
        _match(row,token,conflict)
        if action=='discard':
            c.execute('DELETE FROM authored_drafts WHERE kind=? AND entry_id=?',(KIND,entry))
            return {'discarded':True}
        base=_base(c,entry)
        if base is None or type(request['base']) is not int or request['base']!=base or (row is not None and row['base']!=str(base)):
            raise conflict('正式笔记已变化；原草稿保留')
        values,raw=_values(request['values'])
        # Keep incomplete drafts recoverable, but require every new attachment ID
        # to be registered before acknowledging it.
        prior=c.execute('SELECT payload FROM notes WHERE id=?',(entry,)).fetchone()
        old=json.loads(prior[0]) if prior else {}
        old_ids={i for i in [old.get('file_id'),*(old.get('attachments') or [])] if isinstance(i,str) and i}
        for fid in set([values['file_id'],*values['attachments']])-old_ids-{''}:
            if c.execute('SELECT 1 FROM files WHERE id=?',(fid,)).fetchone() is None:
                raise ValueError('新增附件不存在；此前草稿未覆盖')
        new=uuid4().hex
        updated=datetime.now().astimezone().isoformat(timespec='seconds')
        c.execute("""INSERT INTO authored_drafts VALUES(?,?,?,?,?,?) ON CONFLICT(kind,entry_id)
                  DO UPDATE SET token=excluded.token,base=excluded.base,updated=excluded.updated,payload=excluded.payload""",
                  (KIND,entry,new,str(base),updated,raw))
        return {'token':new,'base':base,'updated':updated}

def consume(c, request, entry, version, conflict):
    """Only inside the same transaction that publishes the formal note."""
    if type(request) is not dict or set(request)!={'entry','token'} or request['entry']!=entry:
        raise ValueError('正式笔记与草稿不匹配')
    token=_token(request['token'])
    if not token:
        raise ValueError('缺少草稿令牌')
    row=_row(c,entry)
    _match(row,token,conflict)
    if row is None or row['base']!=str(version) or _base(c,entry)!=version:
        raise conflict('正式笔记已变化；原草稿保留')
    c.execute('DELETE FROM authored_drafts WHERE kind=? AND entry_id=?',(KIND,entry))
