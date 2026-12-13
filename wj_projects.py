"""Explicit workspace-local project links. Display names are never identifiers."""
import json
from wj_core import asset_path, file_sha

MIGRATION='wj_project_links_v1'
DDL="""
CREATE TABLE IF NOT EXISTS project_articles (
 project_id TEXT NOT NULL, article_id TEXT NOT NULL REFERENCES literature(id),
 PRIMARY KEY(project_id,article_id)
);
CREATE INDEX IF NOT EXISTS project_articles_object ON project_articles(article_id);
CREATE TABLE IF NOT EXISTS project_assets (
 project_id TEXT NOT NULL, sha TEXT NOT NULL CHECK(length(sha)=64),
 PRIMARY KEY(project_id,sha)
);
CREATE INDEX IF NOT EXISTS project_assets_object ON project_assets(sha);
"""


def projects(c, *, archived=False):
    row=c.execute("SELECT payload FROM legacy WHERE id=1").fetchone()
    value=json.loads(row[0]) if row and row[0] else {}
    seq=value.get('projects',[]) if isinstance(value,dict) else []
    if not isinstance(seq,list):return []
    return [dict(id=r['id'],name=r.get('name') or r['id'],
                 archived=bool(r.get('archived') or r.get('_wj_deleted')))
            for r in seq if isinstance(r,dict) and isinstance(r.get('id'),str) and r['id']
            and (archived or not (r.get('archived') or r.get('_wj_deleted')))]


def require_project(c, value, *, archived=False):
    if not isinstance(value,str) or not value or len(value)>250 or '\0' in value:
        raise ValueError('项目 ID 不合法')
    if not any(p['id']==value for p in projects(c,archived=archived)):
        raise ValueError('项目不存在或已归档')
    return value


def migrate(c):
    c.executescript(DDL)
    c.execute('BEGIN IMMEDIATE')
    if c.execute('SELECT 1 FROM meta WHERE key=?',(MIGRATION,)).fetchone():return
    ids={p['id'] for p in projects(c,archived=True)}
    for row in c.execute("SELECT id,project FROM literature WHERE project<>''"):
        if row['project'] in ids:
            change(c,'article',row['id'],row['project'],True)
    c.execute("INSERT INTO meta VALUES(?,?)",(MIGRATION,'1'))


def location(kind):
    if kind=='article':return 'project_articles','article_id'
    if kind=='asset':return 'project_assets','sha'
    raise ValueError('关联对象类型不合法')


def links(c, kind, key):
    tab,col=location(kind)
    return [r[0] for r in c.execute(f'SELECT project_id FROM {tab} WHERE {col}=? ORDER BY project_id',(key,))]


def change(c, kind, key, project, attach):
    tab,col=location(kind)
    if attach:
        result=c.execute(f'INSERT OR IGNORE INTO {tab} (project_id,{col}) VALUES(?,?)',(project,key))
    else:
        result=c.execute(f'DELETE FROM {tab} WHERE project_id=? AND {col}=?',(project,key))
    return result.rowcount==1


def object_key(store,c,kind,ident,*,verify=False):
    if not isinstance(ident,str) or not ident or len(ident)>250 or '\0' in ident:
        raise ValueError('对象 ID 不合法')
    if kind=='article':
        row=c.execute('SELECT f.name,f.sha,f.size FROM literature l JOIN files f ON f.id=l.file_id AND f.sha=l.file_sha WHERE l.id=?',(ident,)).fetchone()
        key=ident
    elif kind=='asset':
        row=c.execute('SELECT name,sha,size FROM files WHERE id=?',(ident,)).fetchone()
        key=row['sha'] if row else None
    else:raise ValueError('关联对象类型不合法')
    if row is None:raise ValueError('对象不存在或原件身份不一致')
    if verify:
        path=asset_path(store.dir,row['sha'],row['name'])
        if not path.is_file() or path.stat().st_size!=row['size'] or file_sha(path)!=row['sha']:
            raise ValueError('原件不存在或哈希校验失败；未建立关联')
    return key


def get(store, kind, ident):
    with store.connect() as c:
        key=object_key(store,c,kind,ident)
        return dict(project_ids=links(c,kind,key),projects=projects(c,archived=True))


def update(store, value):
    if not isinstance(value,dict) or set(value)!={'kind','id','project_id','action'}:
        raise ValueError('关联请求字段不合法')
    kind,ident,project,action=(value[k] for k in ('kind','id','project_id','action'))
    if action not in ('attach','detach'):raise ValueError('不支持的关联操作')
    with store.lock,store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        require_project(c,project,archived=action=='detach')
        key=object_key(store,c,kind,ident,verify=action=='attach')
        changed=change(c,kind,key,project,action=='attach')
        return dict(changed=changed,project_ids=links(c,kind,key))


def project_objects(store,c,project):
    require_project(c,project)
    articles=[dict(r) for r in c.execute("""
        SELECT l.id,l.title,l.updated FROM literature l
        JOIN project_articles p ON p.article_id=l.id WHERE p.project_id=?
        ORDER BY l.updated DESC,l.id LIMIT 30
    """,(project,))]
    assets=[dict(r) for r in c.execute("""
        SELECT f.id,f.name,f.size,f.created FROM files f
        WHERE f.id IN (
          SELECT min(f2.id) FROM files f2 JOIN project_assets p ON p.sha=f2.sha
          WHERE p.project_id=? GROUP BY f2.sha
        ) ORDER BY f.created DESC,f.id LIMIT 30
    """,(project,))]
    return dict(articles=articles,assets=assets)
