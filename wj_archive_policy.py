"""Local archive admission policy; separate from parser, preview and model budgets."""
import json
import shutil
from pathlib import Path

KEY='wj_archive_policy_v1'
DEFAULT_LIMIT=512*1024*1024
FREE_RESERVE=256*1024*1024
MAX_REPRESENTABLE=(1<<63)-1
DEFAULT={'revision':0,'max_file_bytes':DEFAULT_LIMIT}

def _limit(value):
    if type(value) is not int or not 0<=value<=MAX_REPRESENTABLE:
        raise ValueError('原件大小限制必须为非负整数；0 表示不设应用层限制')
    return value

def _load(c):
    row=c.execute('SELECT value FROM meta WHERE key=?',(KEY,)).fetchone()
    if row is None:return dict(DEFAULT)
    try:
        state=json.loads(row[0])
        if type(state) is not dict or set(state)!={'revision','max_file_bytes'} or type(state['revision']) is not int or state['revision']<1:
            raise ValueError('配置版本无效')
        _limit(state['max_file_bytes'])
        return state
    except (ValueError,TypeError,KeyError) as exc:
        raise ValueError('原件容量设置损坏；未覆盖原设置') from exc

def read(store):
    with store.connect() as c:return _load(c)

def save(store,request,conflict):
    if type(request) is not dict or set(request)!={'expected_revision','max_file_bytes'} or type(request['expected_revision']) is not int or request['expected_revision']<0:
        raise ValueError('原件容量设置请求无效')
    limit=_limit(request['max_file_bytes'])
    with store.lock,store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        old=_load(c)
        if old['revision']!=request['expected_revision']:
            raise conflict('原件容量设置已变化，请刷新')
        if old['max_file_bytes']==limit:return old
        new={'revision':old['revision']+1,'max_file_bytes':limit}
        c.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                  (KEY,json.dumps(new,separators=(',',':'))))
        return new

def admit(store,size):
    if type(size) is not int or not 0<size<=MAX_REPRESENTABLE:
        raise ValueError('文件大小为空或超出平台可表示范围')
    limit=read(store)['max_file_bytes']
    if limit and size>limit:
        raise ValueError('文件超过当前原件容量设置；可在存储与数据保护中修改限制')
    ensure_space(store.dir,size)

def ensure_space(root,remaining):
    # A conservative preflight, not a reservation against external processes.
    if shutil.disk_usage(Path(root)).free < remaining+FREE_RESERVE:
        raise ValueError('磁盘可用空间不足；保留安全余量，未提交原件')
