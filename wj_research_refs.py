"""User-confirmed evidence anchors for projects and experiment records."""
import json
from hashlib import sha256

from wj_literature import exact_article, exact_page, ident, stamp
from wj_projects import require_project, links, object_key
from wj_recovery import active_row, check_state, blank

DDL="""
CREATE TABLE IF NOT EXISTS experiment_refs (
 record_id TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('mark','result')),
 object_id TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(record_id,kind,object_id)
);
"""


def context(c, record_id, *, writing=False):
    record_id=ident(record_id,'实验记录 ID')
    row=c.execute('SELECT payload FROM legacy WHERE id=1').fetchone()
    value=check_state(json.loads(row[0]) if row and row[0] else blank())
    record=active_row(value,'records',record_id)
    if not record:raise ValueError('未找到活动实验记录')
    project=record.get('project')
    if writing:require_project(c,project)
    return project


def snapshots(c, record):
    return [json.loads(r[0]) for r in c.execute(
        'SELECT payload FROM experiment_refs WHERE record_id=? ORDER BY kind,object_id',(record,))]


def read(store, record):
    with store.connect() as c:
        project=context(c,record)
        evidence=snapshots(c,record)
        try:require_project(c,project)
        except ValueError:return dict(project_id=None,evidence=evidence,articles=[],assets=[])
        articles=[dict(r) for r in c.execute(
            'SELECT l.id,l.title FROM literature l JOIN project_articles p ON l.id=p.article_id WHERE p.project_id=? ORDER BY l.title LIMIT 100',(project,))]
        assets=[dict(r) for r in c.execute(
            'SELECT id,name FROM files WHERE id IN (SELECT min(f.id) FROM files f JOIN project_assets p ON f.sha=p.sha WHERE p.project_id=? GROUP BY f.sha) ORDER BY name LIMIT 100',(project,))]
        return dict(project_id=project,evidence=evidence,articles=articles,assets=assets)


def write(store, data):
    if not isinstance(data,dict) or data.get('confirm') is not True:
        raise ValueError('请明确确认固定证据')
    kind=data.get('kind')
    wanted={'record_id','kind','confirm'}|({'article_id','mark_id'} if kind=='mark' else {'file_id'})
    if kind not in ('mark','result') or set(data)!=wanted:
        raise ValueError('证据字段不合法')
    record=ident(data.get('record_id'),'实验记录 ID')
    with store.lock,store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        project=context(c,record,writing=True)
        if kind=='mark':
            i=ident(data.get('article_id'),'文献 ID'); key=ident(data.get('mark_id'),'批注 ID')
            if project not in links(c,'article',i):raise ValueError('该文献没有关联到实验所属项目')
            a=exact_article(c,i)
            m=c.execute('SELECT * FROM literature_marks WHERE id=? AND article_id=?',(key,i)).fetchone()
            if not m:raise ValueError('批注不存在或不属于文献')
            page=exact_page(c,i,m['page_no'])
            quote=page['body'][m['start_at']:m['end_at']]
            if (not quote or quote!=m['quote'] or page['text_hash']!=m['text_hash'] or
                sha256(page['body'].encode('utf-8')).hexdigest()!=m['text_hash']):
                raise ValueError('批注定位或原文散列不一致')
            object_key(store,c,'article',i,verify=True)
            payload=dict(kind=kind,article_id=i,mark_id=key,mark_revision=m['rev'],
                page=m['page_no'],start=m['start_at'],end=m['end_at'],quote=quote,
                text_hash=m['text_hash'],file_sha=a['file_sha'],title=a['title'])
        else:
            f=ident(data.get('file_id'),'文件 ID')
            key=object_key(store,c,'asset',f,verify=True)
            if project not in links(c,'asset',key):raise ValueError('该原件没有关联到实验所属项目')
            row=c.execute('SELECT name,size FROM files WHERE id=?',(f,)).fetchone()
            payload=dict(kind=kind,file_id=f,file_sha=key,title=row['name'],size=row['size'])
        payload.update(project_id=project,pinned_at=stamp())
        result=c.execute('INSERT OR IGNORE INTO experiment_refs VALUES(?,?,?,?)',
            (record,kind,key,json.dumps(payload,ensure_ascii=False,sort_keys=True)))
        return dict(changed=result.rowcount==1,evidence=snapshots(c,record))
