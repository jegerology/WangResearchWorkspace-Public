"""Local-only literature catalog and PDF text snapshots. No model or external provider."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from datetime import datetime
from uuid import uuid4
import re
import json

from wj_core import asset_path
from wj_projects import projects, require_project, links, change, object_key

PDF_MAX=20*1024*1024
PAGES_MAX=300
PAGE_TEXT_MAX=160000
TOTAL_TEXT_MAX=2*1024*1024

DDL="""
CREATE TABLE IF NOT EXISTS literature (
 id TEXT PRIMARY KEY, file_id TEXT NOT NULL, file_sha TEXT NOT NULL UNIQUE, title TEXT NOT NULL,
 authors TEXT NOT NULL, reference TEXT NOT NULL, project TEXT NOT NULL, digest TEXT NOT NULL,
 pages INTEGER NOT NULL, extraction TEXT NOT NULL, rev INTEGER NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS literature_pages (
 article_id TEXT NOT NULL, page_no INTEGER NOT NULL, body TEXT NOT NULL, text_hash TEXT NOT NULL,
 PRIMARY KEY(article_id,page_no)
);
CREATE TABLE IF NOT EXISTS literature_marks (
 id TEXT PRIMARY KEY, article_id TEXT NOT NULL, page_no INTEGER NOT NULL, text_hash TEXT NOT NULL,
 start_at INTEGER NOT NULL, end_at INTEGER NOT NULL, quote TEXT NOT NULL, note TEXT NOT NULL,
 rev INTEGER NOT NULL, updated TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS literature_marks_page ON literature_marks(article_id,page_no,start_at);
"""

GLOSSARY=(
    ('wild type','野生型'),('negative control','阴性对照'),('positive control','阳性对照'),
    ('confidence interval','置信区间'),('selection bias','选择偏倚'),('sample size','样本量'),
    ('effect size','效应量'),('standard error','标准误'),('standard deviation','标准差'),
    ('technical replicate','技术重复'),('biological replicate','生物学重复'),
    ('active site','活性位点'),('substrate specificity','底物特异性'),('binding affinity','结合亲和力'),
    ('reaction mechanism','反应机制'),('limit of detection','检出限'),('authentic standard','标准品'),
    ('retention time','保留时间'),('sequence identity','序列一致性'),('residual activity','残余活性'),
    ('reaction product','反应产物'),('controls','对照'),('substrate','底物'),('assay','测定'),
    ('mutant','突变体'),('inference','推断'),('evidence','证据'),
)


class LiteratureNotFound(ValueError):pass
class ExtractionLimit(ValueError):pass


def stamp():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def text(value,maximum,name,required=False):
    if not isinstance(value,str) or len(value)>maximum or '\0' in value:
        raise ValueError(name+'格式不正确或超出长度')
    try:value.encode('utf-8')
    except UnicodeError:raise ValueError(name+'含不支持的字符') from None
    value=value.strip()
    if required and not value:raise ValueError(name+'不能为空')
    return value


def ident(value, name='记录 ID'):
    return text(value,250,name,True)


def integer(value,low,high,name):
    if type(value) is not int or not low<=value<=high:
        raise ValueError(name+'超出范围')
    return value


def exact_file(c, file_id):
    r=c.execute('SELECT id,name,sha,size FROM files WHERE id=?',(file_id,)).fetchone()
    if r is None:raise LiteratureNotFound('未找到原始文件')
    if Path(r['name']).suffix.casefold()!='.pdf':
        raise ValueError('只支持 PDF')
    return r


def pinned_bytes(path, sha):
    with path.open('rb') as f:b=f.read(PDF_MAX+1)
    if len(b)>PDF_MAX:raise ValueError('单篇可索引 PDF 不得超过 20 MiB')
    if sha256(b).hexdigest()!=sha:raise ValueError('原件哈希变化；请重新选择受信任原件')
    return b


def file_snapshot(path, sha):
    b=pinned_bytes(path,sha)
    try:
        from pypdf import PdfReader
        import pypdf
    except ImportError:raise ValueError('本地 PDF 文本提取组件不可用；未添加索引') from None
    try:
        r=PdfReader(BytesIO(b),strict=False)
        if r.is_encrypted:raise ExtractionLimit('加密 PDF 未建立索引')
        n=len(r.pages)
        if not 1<=n<=PAGES_MAX:raise ExtractionLimit('PDF 页数须为 1–300')
        out=[];total=0
        for p in r.pages:
            body=(p.extract_text() or '').replace('\r\n','\n').replace('\r','\n').replace('\0','')
            # Text anchors use Unicode codepoints, not portable PDF layout offsets.
            raw=body.encode('utf-8',errors='replace')
            body=raw.decode('utf-8')
            total+=len(raw)
            if len(body)>PAGE_TEXT_MAX or total>TOTAL_TEXT_MAX:
                raise ExtractionLimit('抽取文本超过本地索引限额')
            out.append((body,sha256(raw).hexdigest()))
    except ExtractionLimit:raise
    except Exception:raise ValueError('无法解析此 PDF；原文件保留，未建立索引') from None
    return out,'pypdf '+pypdf.__version__


def exact_article(c,article_id):
    r=c.execute('SELECT * FROM literature WHERE id=?',(article_id,)).fetchone()
    if not r:raise LiteratureNotFound('未找到文献条目')
    return r


def exact_page(c,article_id,page):
    r=c.execute('SELECT * FROM literature_pages WHERE article_id=? AND page_no=?',(article_id,page)).fetchone()
    if not r:raise LiteratureNotFound('未找到此页')
    return r


def with_project_links(c, value):
    value['project_ids']=links(c,'article',value['id'])
    previous=value.get('project')
    known={p['id'] for p in projects(c,archived=True)}
    value['legacy_project_label']=previous if previous and previous not in known else ''
    return value


def original(store, article_id):
    article_id=ident(article_id,'文献 ID')
    with store.connect() as c:
        a=exact_article(c,article_id)
        f=exact_file(c,a['file_id'])
        if f['sha']!=a['file_sha']:raise ValueError('文献原件标识变化')
        name=f['name']
    try:
        path=asset_path(store.dir,a['file_sha'],name)
        if path.resolve()!=path:raise ValueError('文献原件路径异常')
        body=pinned_bytes(path,a['file_sha'])
    except OSError:raise LiteratureNotFound('文献原件不可读取') from None
    return name,body


def _position_key(article_id):
    return 'wj_literature_position_v1:'+sha256(article_id.encode('utf-8')).hexdigest()

def _position(c, article):
    row=c.execute('SELECT value FROM meta WHERE key=?',(_position_key(article['id']),)).fetchone()
    if row is None:return {'revision':0,'page':1}
    try:
        value=json.loads(row[0])
        if (type(value) is not dict or set(value)!={'revision','page','file_sha'} or
                type(value['revision']) is not int or value['revision']<1 or
                type(value['page']) is not int or not 1<=value['page']<=article['pages'] or
                value['file_sha']!=article['file_sha']):
            raise ValueError('无效阅读位置')
        return {'revision':value['revision'],'page':value['page']}
    except (ValueError,TypeError,KeyError) as e:
        raise ValueError('阅读位置无法读取；未覆盖旧位置') from e

def save_position(store,d,conflict):
    if set(d)!={'id','page','expected_revision'} or type(d['expected_revision']) is not int or d['expected_revision']<0:
        raise ValueError('阅读位置请求无效')
    i=ident(d['id'],'文献 ID')
    with store.lock,store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        article=exact_article(c,i)
        n=integer(d['page'],1,article['pages'],'页码')
        exact_page(c,i,n)
        old=_position(c,article)
        if old['revision']!=d['expected_revision']:
            raise conflict('阅读位置已在另一窗口更新；未覆盖')
        if old['page']==n:return old
        result={'revision':old['revision']+1,'page':n}
        c.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                  (_position_key(i),json.dumps({**result,'file_sha':article['file_sha']},sort_keys=True)))
        return result

def get(store,path,arg):
    if path=='/api/lit/capabilities':
        return {'reader':True,'offline_glossary':True,'sentence_translation':False,'ocr':False}
    if path=='/api/lit/source-for-file':
        fid=ident(arg('file_id'),'原件 ID')
        with store.connect() as c:
            f=exact_file(c,fid)
            a=c.execute('SELECT id,pages FROM literature WHERE file_sha=?',(f['sha'],)).fetchone()
            return {'article':dict(a) if a else None}
    if path=='/api/lit/catalog':
        q=text(arg('q'),250,'查询')
        scope=arg('project');scope=text(scope,250,'项目')
        with store.connect() as c:
            if scope:require_project(c,scope)
            v=[with_project_links(c,dict(r)) for r in c.execute("""
             SELECT l.id,l.title,l.authors,l.reference,l.project,l.pages,l.updated,f.name file_name
             FROM literature l JOIN files f ON f.id=l.file_id
             WHERE (?='' OR instr(lower(l.title || ' ' || l.authors || ' ' || l.reference || ' ' || l.digest || ' ' || f.name),lower(?))>0)
             AND (?='' OR EXISTS(SELECT 1 FROM project_articles p WHERE p.article_id=l.id AND p.project_id=?))
             ORDER BY l.updated DESC,l.title LIMIT 200
            """,(q,q,scope,scope))]
            files=[dict(r) for r in c.execute("""
             SELECT f.id,f.name,f.size FROM files f
             WHERE lower(f.name) LIKE '%.pdf' AND NOT EXISTS(SELECT 1 FROM literature l WHERE l.file_sha=f.sha)
             ORDER BY f.created DESC,f.name LIMIT 200
            """)]
            return {'articles':v,'choices':files,'projects':[{k:v for k,v in p.items() if k!='archived'} for p in projects(c)]}
    i=ident(arg('id'),'文献 ID')
    with store.connect() as c:
        if path=='/api/lit/position':return _position(c,exact_article(c,i))
        if path=='/api/lit/article':
            r=with_project_links(c,dict(exact_article(c,i)))
            r['file_name']=exact_file(c,r['file_id'])['name']
            r['marks']=[dict(x) for x in c.execute("""
             SELECT id,page_no,substr(quote,1,53) as quote FROM literature_marks WHERE article_id=? ORDER BY page_no,start_at,id LIMIT 1000
            """,(i,))]
            return r
        if path=='/api/lit/search':
            exact_article(c,i)
            q=text(arg('q'),250,'页内检索',True)
            query=(
                "SELECT page_no,substr(body,max(1,instr(lower(body),lower(?))-54),165) AS snippet "
                "FROM literature_pages WHERE article_id=? AND instr(lower(body),lower(?))>0 "
                "ORDER BY page_no LIMIT 50"
            )
            return {'results':[dict(row) for row in c.execute(query,(q,i,q))]}
        if path=='/api/lit/page':
            try:p=int(arg('page'))
            except (ValueError,TypeError):raise ValueError('页码格式不正确') from None
            p=integer(p,1,PAGES_MAX,'页码')
            r=dict(exact_page(c,i,p))
            r['marks']=[dict(x) for x in c.execute("""
             SELECT * FROM literature_marks WHERE article_id=? AND page_no=? ORDER BY start_at,id
            """,(i,p))]
            return r
    raise LiteratureNotFound('没有此文献功能')


def new_article(store,d,conflict):
    fid=ident(d.get('file_id'),'原件 ID')
    project=text(d.get('project',''),250,'项目')
    with store.lock,store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        f=dict(exact_file(c,fid))
        if f['size']>PDF_MAX:raise ValueError('单篇可索引 PDF 不得超过 20 MiB')
        if project:require_project(c,project)
        existing=c.execute('SELECT id,rev,pages FROM literature WHERE file_sha=?',(f['sha'],)).fetchone()
        if existing:
            i=existing['id']
            object_key(store,c,'article',i,verify=True)
            if project:change(c,'article',i,project,True)
            selectable=c.execute("SELECT count(*) FROM literature_pages WHERE article_id=? AND trim(body,char(9)||char(10)||char(13)||' ')<>''",(i,)).fetchone()[0]
            return dict(existing,reused=True,selectable_pages=selectable)
        pages, extraction=file_snapshot(asset_path(store.dir,f['sha'],f['name']), f['sha'])
        i='L-'+uuid4().hex
        title=text(d.get('title') or Path(f['name']).stem,280,'题名',True)
        authors=text(d.get('authors',''),500,'作者')
        ref=text(d.get('reference',''),500,'标识 / 来源')
        c.execute('INSERT INTO literature VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                  (i,fid,f['sha'],title,authors,ref,'','',len(pages),extraction,1,stamp()))
        c.executemany('INSERT INTO literature_pages VALUES(?,?,?,?)',
                      ((i,p,a,h) for p,(a,h) in enumerate(pages,1)))
        if project:change(c,'article',i,project,True)
    return {'id':i,'rev':1,'pages':len(pages),'selectable_pages':sum(bool(x[0].strip()) for x in pages),'reused':False}


def revise_article(store,d,conflict):
    i=ident(d.get('id'),'文献 ID')
    rev=integer(d.get('rev'),1,2**31-2,'版本')
    title=text(d.get('title'),280,'题名',True)
    authors=text(d.get('authors'),500,'作者')
    reference=text(d.get('reference'),500,'标识 / 来源')
    digest=text(d.get('digest',''),60000,'读书摘要')
    with store.lock,store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        old=exact_article(c,i)
        if rev!=old['rev']:raise conflict('文献已改动，请重新加载')
        # Older clients may explicitly attach, but a metadata edit can never detach.
        project=text(d.get('project',''),250,'项目')
        if project and project!=old['project']:
            require_project(c,project)
            object_key(store,c,'article',i,verify=True)
            change(c,'article',i,project,True)
        c.execute("""
         UPDATE literature SET title=?,authors=?,reference=?,digest=?,rev=?,updated=? WHERE id=?
        """,(title,authors,reference,digest,rev+1,stamp(),i))
    return {'id':i,'rev':rev+1}


def mark_selection(store,d,conflict):
    action=d.get('action')
    i=ident(d.get('article_id'),'文献 ID')
    note=text(d.get('note',''),5000,'批注')
    with store.lock,store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        exact_article(c,i)
        if action=='add':
            p=integer(d.get('page'),1,PAGES_MAX,'页码')
            r=exact_page(c,i,p)
            start=integer(d.get('start'),0,len(r['body']),'起点')
            end=integer(d.get('end'),start+1,min(len(r['body']),start+2000),'终点')
            quote=r['body'][start:end]
            if d.get('text_hash')!=r['text_hash'] or d.get('quote')!=quote or not quote.strip():
                raise conflict('选区已变化，请重新选取')
            if c.execute('SELECT count(*) FROM literature_marks WHERE article_id=?',(i,)).fetchone()[0]>=1000:
                raise ValueError('文献批注数达到限额')
            if c.execute('SELECT count(*) FROM literature_marks WHERE article_id=? AND page_no=?',(i,p)).fetchone()[0]>=200:
                raise ValueError('当前页批注数达到限额')
            m='M-'+uuid4().hex
            c.execute('INSERT INTO literature_marks VALUES(?,?,?,?,?,?,?,?,?,?)',
                      (m,i,p,r['text_hash'],start,end,quote,note,1,stamp()))
            return {'id':m,'rev':1}
        if action in ('edit','remove'):
            m=ident(d.get('id'),'批注 ID')
            rev=integer(d.get('rev'),1,2**31-2,'版本')
            old=c.execute('SELECT rev FROM literature_marks WHERE id=? AND article_id=?',(m,i)).fetchone()
            if old is None:raise LiteratureNotFound('未找到批注')
            if rev!=old['rev']:raise conflict('批注版本已变化，请重新加载')
            if action=='remove':c.execute('DELETE FROM literature_marks WHERE id=? AND article_id=?',(m,i))
            else:c.execute('UPDATE literature_marks SET note=?,rev=?,updated=? WHERE id=? AND article_id=?',
                           (note,rev+1,stamp(),m,i))
            return {'id':m,'rev':rev+1}
    raise ValueError('不支持的批注操作')


def glossary(selection):
    q=text(selection,2000,'选区',True).casefold()
    out=[]
    for english,zh in GLOSSARY:
        # EN whole terms; avoid matching substrings inside other technical words.
        if re.search(r'(?<![a-z])'+re.escape(english)+r'(?![a-z])',q):
            out.append({'term':english,'gloss':zh})
    return {'matches':out,'mode':'offline_glossary','translation_available':False}


def post(store,path,d,conflict):
    if not isinstance(d,dict):raise ValueError('请求必须是对象')
    if path=='/api/lit/catalog':
        if d.get('action')=='add':return new_article(store,d,conflict)
        if d.get('action')=='update':return revise_article(store,d,conflict)
    if path=='/api/lit/position':return save_position(store,d,conflict)
    if path=='/api/lit/mark':return mark_selection(store,d,conflict)
    if path=='/api/lit/glossary':return glossary(d.get('selection'))
    raise LiteratureNotFound('没有此文献功能')
