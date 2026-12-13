"""Versioned experiment data annotations and declared analysis provenance.

No automatic analysis execution, original-file changes or scientific validation.
"""
import json
import re
from uuid import uuid4

from wj_literature import ident, stamp
from wj_projects import object_key
from wj_recovery import blank, check_state, active_row
from wj_research_refs import snapshots

ROLES = ('raw', 'processed', 'figure', 'script', 'report', 'other')
MAX_EVENTS = 1000
DDL = """
CREATE TABLE IF NOT EXISTS experiment_data_events (
 record_id TEXT NOT NULL, item_id TEXT NOT NULL, revision INTEGER NOT NULL,
 payload TEXT NOT NULL, PRIMARY KEY(record_id,item_id,revision)
);
CREATE TRIGGER IF NOT EXISTS experiment_data_no_update
 BEFORE UPDATE ON experiment_data_events BEGIN SELECT RAISE(ABORT,'immutable data history'); END;
CREATE TRIGGER IF NOT EXISTS experiment_data_no_delete
 BEFORE DELETE ON experiment_data_events BEGIN SELECT RAISE(ABORT,'immutable data history'); END;
"""


def _record(c, rid, writing=False):
    row=c.execute('SELECT payload FROM legacy WHERE id=1').fetchone()
    state=check_state(json.loads(row[0]) if row and row[0] else blank())
    rec=active_row(state,'records',rid) if writing else next((x for x in state['records'] if x['id']==rid),None)
    if rec is None:
        raise ValueError('实验记录不存在或已归档')
    return rec


def _text(v, maxlen, required=False):
    if not isinstance(v,str) or len(v)>maxlen or '\0' in v or (required and not v.strip()):
        raise ValueError('分析或附件说明字段不合法')
    return v


def _events(c,rid):
    rows=c.execute('SELECT payload FROM experiment_data_events WHERE record_id=? ORDER BY item_id,revision LIMIT ?',
                   (rid,MAX_EVENTS+1)).fetchall()
    if len(rows)>MAX_EVENTS:
        raise ValueError('实验分析历史超过当前读取上限')
    return [json.loads(x[0]) for x in rows]


def _attachments(c,rid):
    return {x['file_id']:x for x in snapshots(c,rid) if x['kind']=='result'}


def _anchor(store,c,assets,fid):
    fid=ident(fid,'附件 ID')
    a=assets.get(fid)
    if a is None:
        raise ValueError('只能选择本实验已关联的原件')
    key=object_key(store,c,'asset',fid,verify=True)
    if key!=a['file_sha']:
        raise ValueError('附件原件身份变化')
    return {'file_id':fid,'file_sha':key,'title':a['title']}


def _anchors(store,c,assets,ids):
    if not isinstance(ids,list) or len(ids)>20 or any(not isinstance(x,str) for x in ids) or len(set(ids))!=len(ids):
        raise ValueError('原件列表不合法（最多20个、不重复）')
    return [_anchor(store,c,assets,x) for x in ids]


def read(store,record):
    rid=ident(record,'实验记录 ID')
    with store.connect() as c:
        rec=_record(c,rid)
        events=_events(c,rid)
        grouped={}
        for e in events:
            grouped.setdefault(e['item_id'],[]).append(e)
        return {'archived':bool(rec.get('_wj_deleted')),'items':[{'current':v[-1],'history':v[:-1]} for v in grouped.values()],
                'attachments':list(_attachments(c,rid).values())}


def save(store,data):
    if not isinstance(data,dict) or data.get('confirmed') is not True:
        raise PermissionError('请确认保存实验数据或分析修订')
    kind=data.get('kind')
    common={'kind','record_id','item_id','expected_revision','reason','confirmed'}
    fields={'file_id','role','description'} if kind=='file' else {'title','method','software','parameters','result','conclusion','inputs','outputs','origin'}
    if kind not in ('file','analysis') or set(data)!=common|fields:
        raise ValueError('分析请求字段不合法')
    rid=ident(data['record_id'],'实验记录 ID')
    rev=data['expected_revision']
    if type(rev) is not int or rev<0:
        raise ValueError('修订编号不合法')
    reason=_text(data['reason'],500,True)
    with store.lock,store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        rec=_record(c,rid,writing=True)
        events=_events(c,rid)
        if len(events)>=MAX_EVENTS:
            raise ValueError('实验分析历史达到当前上限；未改动原件')
        assets=_attachments(c,rid)
        if kind=='file':
            a=_anchor(store,c,assets,data['file_id'])
            item='file:'+a['file_sha']
            if data['item_id'] not in ('',item) or data['role'] not in ROLES:
                raise ValueError('文件分类不合法')
            value={'attachment':a,'role':data['role'],'description':_text(data['description'],4000)}
        else:
            item=data['item_id']
            if item=='':
                item='analysis:'+uuid4().hex
            elif not isinstance(item,str) or not re.fullmatch(r'analysis:[0-9a-f]{32}',item):
                raise ValueError('分析 ID 不合法')
            if data['origin'] not in ('manual','ai_draft','external'):
                raise ValueError('分析来源不合法')
            inputs=_anchors(store,c,assets,data['inputs'])
            outputs=_anchors(store,c,assets,data['outputs'])
            if {x['file_sha'] for x in inputs}&{x['file_sha'] for x in outputs}:
                raise ValueError('同一原件不可同时声明为输入和新输出')
            value={k:_text(data[k],limit,k=='title') for k,limit in (
                ('title',200),('method',12000),('software',2000),('parameters',12000),
                ('result',12000),('conclusion',12000))}
            value.update(inputs=inputs,outputs=outputs,origin=data['origin'],review_state='unverified')
        prior=[e for e in events if e['item_id']==item]
        current=prior[-1]['revision'] if prior else 0
        if (kind=='analysis' and data['item_id'] and not prior) or current!=rev:
            raise ValueError('修订已变化或不存在；请重新读取后编辑')
        event=dict(kind=kind,record_id=rid,item_id=item,revision=current+1,
                   project_id=rec.get('project') or None,reason=reason,saved_at=stamp(),**value)
        c.execute('INSERT INTO experiment_data_events VALUES(?,?,?,?)',
                  (rid,item,current+1,json.dumps(event,ensure_ascii=False,sort_keys=True)))
    return event
