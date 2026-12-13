#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Wang local workspace. Python standard library only. No remote execution."""
import argparse, secrets, hmac, datetime, hashlib, html, io, json, mimetypes, os, re, shutil, sqlite3, tempfile, threading, time, uuid, webbrowser, zipfile, sys
from wj_core import initialize_workspace, asset_path, asset_directory, atomic_write, select_location, assistant_chat, search_context, export_text, workspace_backup, workspace_restore, WorkspaceLock
from wj_recovery import blank as recovery_blank, check_state, public_read, perform as recovery_action, calculator as recovery_calculator
from wj_literature import DDL as LITERATURE_DDL, PDF_MAX as LITERATURE_PDF_MAX, LiteratureNotFound, get as lit_get, post as lit_post, original as lit_original
from wj_projects import migrate as migrate_projects, get as get_project_links, update as update_project_links, project_objects
from wj_core import file_sha
from wj_lit_ai import LocalModelUnavailable, config as lit_ai_status, configure as lit_ai_config, draft as lit_ai_draft
from wj_daily import DRAFT_DDL, DRAFT_MAX, drafts as daily_drafts, change_draft, consume_draft, restore_fresh
from wj_recovery import FIELDS as RECOVERY_FIELDS
from wj_sop_calc import DDL as SOP_CALC_DDL, execute as sop_calc
from wj_research_refs import DDL as EXPERIMENT_REFS_DDL, read as read_experiment_refs, write as write_experiment_refs
from pathlib import Path
from contextlib import contextmanager
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs, unquote, quote
BASE=Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parent))
APP_HOME=Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else BASE
LIBRARY=APP_HOME/"Library"
MAX_BODY=64*1024*1024
MAX_FILE=512*1024*1024
TYPES={".pdf",".png",".jpg",".jpeg",".webp",".txt",".md",".sh",".py",".r",".inp",".mdp",".pml",".csv",".tsv",".xvg",".fasta",".faa",".fa",".pdb",".cif",".json",".zip"}
def now(): return datetime.datetime.now().astimezone().isoformat(timespec="seconds")
def dump(x): return json.dumps(x,ensure_ascii=False,separators=(",",":"))
def safe_name(s):
    s=Path(str(s).replace("\\","/")).name
    s=re.sub(r'[\x00-\x1f<>:"|?*]','_',s).strip(" .")
    return (s or "file")[:180]
class Conflict(Exception): pass
class Store:
    def __init__(self, directory):
        self.dir=Path(directory).expanduser().resolve();self.workspace=initialize_workspace(self.dir)
        self.files=self.dir/"library"/"attachments";self.db=self.dir/"database"/"workspace.db"
        self.lock=threading.RLock()
        with self.connect() as c:
            c.executescript("""PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY,title TEXT NOT NULL,category TEXT NOT NULL,kind TEXT NOT NULL,body TEXT NOT NULL,payload TEXT NOT NULL,version INTEGER NOT NULL,updated TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS notes_category ON notes(category,kind);
                CREATE TABLE IF NOT EXISTS revisions(note_id TEXT,version INTEGER,payload TEXT NOT NULL,PRIMARY KEY(note_id,version));
                CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY,name TEXT NOT NULL,sha TEXT NOT NULL,size INTEGER NOT NULL,created TEXT NOT NULL,category TEXT NOT NULL,text_content TEXT DEFAULT '');
                CREATE INDEX IF NOT EXISTS files_sha ON files(sha);
                CREATE TABLE IF NOT EXISTS legacy(id INTEGER PRIMARY KEY CHECK(id=1),rev INTEGER NOT NULL,payload TEXT);
                INSERT OR IGNORE INTO legacy VALUES(1,0,NULL);
            """)
            c.executescript(LITERATURE_DDL)
            c.executescript(DRAFT_DDL)
            c.executescript(SOP_CALC_DDL)
            c.executescript(EXPERIMENT_REFS_DDL)
            migrate_projects(c)
            if (LIBRARY/"files.json").is_file() and (LIBRARY/"notes.json").is_file() and not c.execute("SELECT 1 FROM meta WHERE key='seed_v12'").fetchone():
                for f in json.loads((LIBRARY/'files.json').read_text(encoding='utf-8')):
                    src=LIBRARY/'files'/f['name'];sha=f['sha'];target=asset_path(self.dir,sha,f['name'])
                    if not src.is_file() and not target.exists(): continue
                    if not target.exists():
                        if hashlib.sha256(src.read_bytes()).hexdigest()!=sha: raise ValueError('内置原件校验失败: '+f['name'])
                        target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,target)
                    c.execute("INSERT OR IGNORE INTO files(id,name,sha,size,created,category) VALUES(?,?,?,?,?,?)",(sha,f['name'],sha,f['size'],now(),'原始PDF'))
                for n in json.loads((LIBRARY/'notes.json').read_text(encoding='utf-8')):
                    if not c.execute("SELECT 1 FROM notes WHERE id=?",(n["id"],)).fetchone(): self._put(c,n)
                c.execute("INSERT INTO meta VALUES('seed_v12',?)",(now(),))
    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.db,timeout=15)
        try:
            c.row_factory=sqlite3.Row
            c.execute('PRAGMA busy_timeout=15000')
            # SQLite's context manager controls the transaction, not the handle.
            with c:
                yield c
        finally:
            c.close()
    def _put(self,c,n):
        c.execute("INSERT INTO notes VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,category=excluded.category,kind=excluded.kind,body=excluded.body,payload=excluded.payload,version=excluded.version,updated=excluded.updated",(n['id'],n['title'],n['category'],n['kind'],n['body']+'\n'+n.get('code','')+'\n'+n.get('source',''),dump(n),n['version'],n['updated']))
    def list_notes(self,q="",cat="",kind=""):
        clauses=[];params=[]
        for v,col in [(cat,'category'),(kind,'kind')]:
            if v:clauses.append(col+'=?');params.append(v)
        if q:
            clauses.append("instr(lower(title||' '||body),lower(?))>0");params.append(q)
        sql="SELECT id,title,category,kind,version,updated,CASE WHEN length(coalesce(json_extract(payload,'$.code'),''))>0 THEN 1 ELSE 0 END AS has_code FROM notes"+(" WHERE "+" AND ".join(clauses) if clauses else "")+" ORDER BY CASE kind WHEN '专业知识' THEN 0 WHEN '脚本' THEN 1 ELSE 2 END,title"
        with self.connect() as c:return [dict(x) for x in c.execute(sql,params)]
    def get_note(self,id):
        with self.connect() as c:
            row=c.execute("SELECT payload FROM notes WHERE id=?",(id,)).fetchone()
            return json.loads(row[0]) if row else None
    def save_note(self,n):
        keys=('title','category','kind','status','source','body','code','ext','file','file_id','editor','change')
        out={k:str(n.get(k,'')) for k in keys}
        if not out['title'].strip():raise ValueError("标题不能为空")
        out['id']=str(n.get('id') or 'U-'+uuid.uuid4().hex[:16])
        out['page']=max(0,int(n.get('page') or 0));out['updated']=now()
        attachments=n.get('attachments',[])
        if not isinstance(attachments,list) or len(attachments)>100 or any(not isinstance(a,str) for a in attachments): raise ValueError('附件列表不合法')
        out['attachments']=list(dict.fromkeys(attachments))
        if out['ext'] and not re.fullmatch(r'[a-zA-Z0-9]{1,10}',out['ext']):raise ValueError("文件扩展名不正确")
        with self.lock,self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            r=c.execute("SELECT payload,version FROM notes WHERE id=?",(out['id'],)).fetchone()
            expected=int(n.get('version',0))
            if r and expected!=r['version']:raise Conflict("此条目已有新版本，请重新加载后编辑。")
            if not r and expected!=0:raise Conflict("条目不存在，请重新加载。")
            if r:c.execute("INSERT OR IGNORE INTO revisions VALUES(?,?,?)",(out['id'],r['version'],r['payload']))
            out['version']=expected+1;self._put(c,out)
        return out
    def history(self,id):
        with self.connect() as c:return [json.loads(r[0]) for r in c.execute("SELECT payload FROM revisions WHERE note_id=? ORDER BY version DESC",(id,))]
    def list_files(self,q=""):
        with self.connect() as c:
            return [dict(x) for x in c.execute("SELECT id,name,size,category,created FROM files WHERE instr(lower(name||' '||text_content),lower(?))>0 OR ?='' ORDER BY created DESC,name",(q,q))]
    def file_row(self,id):
        with self.connect() as c:return c.execute("SELECT * FROM files WHERE id=? OR name=? ORDER BY created DESC LIMIT 1",(id,id)).fetchone()
    def import_file(self,name,stream,n,*,index_text=True):
        name=safe_name(name);suffix=Path(name).suffix.lower()
        if suffix not in TYPES:raise ValueError("不支持该文件类型；不导入可执行程序。")
        if n<=0 or n>MAX_FILE:raise ValueError("文件为空或超过512 MiB")
        h=hashlib.sha256()
        with tempfile.NamedTemporaryFile(dir=self.dir,delete=False) as f:
            tmp=Path(f.name)
            try:
                remaining=n
                while remaining:
                    data=stream.read(min(1024*1024,remaining))
                    if not data:raise ValueError("上传中断")
                    f.write(data);h.update(data);remaining-=len(data)
            except BaseException:
                f.close();tmp.unlink(missing_ok=True);raise
        sha=h.hexdigest()
        # verify expected signature for PDF/images. Text/code files never executed.
        with tmp.open('rb') as f:prefix=f.read(12)
        if suffix=='.pdf' and not prefix.startswith(b'%PDF-'):
            tmp.unlink();raise ValueError("不是有效的PDF文件头")
        if suffix=='.png' and not prefix.startswith(b'\x89PNG\r\n\x1a\n'):
            tmp.unlink();raise ValueError("不是PNG图片")
        if suffix in ('.jpg','.jpeg') and not prefix.startswith(b'\xff\xd8'):
            tmp.unlink();raise ValueError("不是JPEG图片")
        if suffix=='.webp' and not (prefix.startswith(b'RIFF') and prefix[8:12]==b'WEBP'):
            tmp.unlink();raise ValueError("不是WEBP图片")
        with self.lock,self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            try:
                target=asset_path(self.dir,sha,name)
                if target.exists():
                    if not target.is_file() or target.stat().st_size!=n or file_sha(target)!=sha:
                        raise ValueError('现有原件哈希校验失败；不会覆盖')
                else:
                    target.parent.mkdir(parents=True,exist_ok=True);tmp.replace(target)
            finally:
                tmp.unlink(missing_ok=True)
            candidates=c.execute('SELECT id,name,size,text_content FROM files WHERE sha=? ORDER BY created,id',(sha,))
            # Different extensions can represent different metadata/decoder intents.
            # Preserve a typed alias if needed while sharing the same on-disk bytes.
            existing=next((row for row in candidates if Path(row['name']).suffix.lower()==suffix),None)
            if existing:
                return dict(id=existing['id'],name=existing['name'],size=existing['size'],
                            indexed=bool(existing['text_content']),reused=True)
            file_id=uuid.uuid4().hex
            text=""
            if suffix in ('.txt','.md','.sh','.py','.r','.inp','.mdp','.pml','.csv','.tsv') and n<=10*1024*1024:
                text=target.read_text(encoding='utf-8',errors='replace')
            elif suffix=='.pdf' and index_text:
                try:
                    import fitz
                    with fitz.open(str(target)) as d:
                        text='\n'.join(p.get_text() for p in d)[:3000000]
                except Exception:
                    try:
                        from pypdf import PdfReader
                        text="\n".join((p.extract_text() or "") for p in PdfReader(str(target)).pages)[:3000000]
                    except Exception:pass # optional; original PDF remains available
            c.execute("INSERT INTO files VALUES(?,?,?,?,?,?,?)",(file_id,name,sha,n,now(),'用户导入',text))
        return {"id":file_id,"name":name,"size":n,"indexed":bool(text)}
    def legacy(self):
        with self.connect() as c:
            r=c.execute("SELECT rev,payload FROM legacy WHERE id=1").fetchone()
            return dict(rev=r[0],data=json.loads(r[1]) if r[1] else None)
    def write_legacy(self,x,*,authored_draft=None):
        v=x.get('data')
        if not isinstance(v,dict) or v.get('schema')!=8 or not isinstance(v.get('records'),list) or not isinstance(v.get('tasks'),list):raise ValueError("旧版数据格式不受支持")
        with self.lock,self.connect() as c:
            c.execute("BEGIN IMMEDIATE");r=c.execute("SELECT rev FROM legacy WHERE id=1").fetchone()[0]
            if x.get('rev')!=r:raise Conflict("其他窗口已保存新版本，请导出当前草稿并重新打开工作台。")
            if authored_draft is not None:consume_draft(c,authored_draft,Conflict)
            c.execute("UPDATE legacy SET rev=?,payload=? WHERE id=1",(r+1,dump(v)))
        return {"rev":r+1}
    def backup(self,target):
        with self.lock:
            workspace_backup(self.dir,self.db,target)
    def profile(self):
        with self.connect() as c:
            r=c.execute("SELECT value FROM meta WHERE key='wj_profile'").fetchone()
            return json.loads(r[0]) if r else {"name":"","initials":"WJ","organization":""}
    def save_profile(self,v):
        if not isinstance(v,dict):raise ValueError("档案格式错误")
        profile={k:str(v.get(k,""))[:160] for k in ("name","initials","organization")}
        with self.lock,self.connect() as c:
            c.execute("INSERT INTO meta VALUES('wj_profile',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(dump(profile),))
        return profile
    def daily_backup(self):
        name="WJ_"+datetime.date.today().isoformat()+".zip"
        target=self.dir/"backups"/name
        with self.lock:
            self.backup(target)
            # Prune only after successful validation and atomic publication.
            # Never prune the just-published candidate (clock rollback is possible).
            others=sorted((p for p in target.parent.glob("WJ_????-??-??.zip") if p != target),reverse=True)
            for f in others[29:]:
                f.unlink(missing_ok=True)
        return target
class WorkspaceServer(ThreadingHTTPServer):
    def __init__(self, port, store):
        super().__init__(('127.0.0.1',port),Handler)
        self.store=store
        self.launch_key=secrets.token_urlsafe(32)
        self.cookie_name="wj_"+secrets.token_hex(16)
        self.session_key=secrets.token_urlsafe(32)

    @property
    def origin(self):
        return f"http://127.0.0.1:{self.server_port}"

    @property
    def launch_url(self):
        return self.origin+"/_launch/"+self.launch_key

class Handler(BaseHTTPRequestHandler):
    server_version='WJLocal/13'
    def log_message(self,fmt,*a):pass
    @property
    def store(self):return self.server.store
    def allowed(self):return self.headers.get('Host')==f"127.0.0.1:{self.server.server_port}"
    def send_data(self,b,mime='application/json; charset=utf-8',status=200,extra=None):
        self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Cross-Origin-Resource-Policy','same-origin');self.send_header('Referrer-Policy','no-referrer')
        if extra:
            for k,v in extra.items():self.send_header(k,v)
        self.end_headers()
        try:self.wfile.write(b)
        except (BrokenPipeError,ConnectionResetError):pass
    def j(self,x,status=200):self.send_data(dump(x).encode(),status=status)
    def require_session(self):
        if not self.allowed():raise PermissionError("仅允许本机访问")
        # Cookies are host- rather than port-scoped. Explicit Fetch Metadata
        # rejects requests from other origins, including another loopback port.
        # Missing metadata is allowed for compatible webviews and CLI tests.
        if self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'):
            raise PermissionError("请求来源不合法")
        if self.headers.get('Origin') not in (None,self.server.origin):
            raise PermissionError("请求来源不合法")
        try:
            cookies=SimpleCookie(self.headers.get('Cookie',''))
            session=cookies.get(self.server.cookie_name)
        except CookieError:
            session=None
        if session is None or not hmac.compare_digest(session.value.encode(),self.server.session_key.encode()):
            raise PermissionError("会话无效，请从 Wang 重新打开")
    def require_post(self):
        self.require_session()
        if self.headers.get('Origin')!=self.server.origin:raise PermissionError("请求来源不合法")
    def read_json(self,limit=MAX_BODY):
        n=int(self.headers.get('Content-Length','0'))
        if n<=0 or n>limit:raise ValueError("请求过大或为空")
        return json.loads(self.rfile.read(n))
    def send_file(self,p,mime,name,inline=True):
        size=p.stat().st_size;start=0;end=size-1;status=200
        rg=self.headers.get('Range')
        if rg:
            m=re.fullmatch(r'bytes=(\d*)-(\d*)',rg)
            if not m or not (m[1] or m[2]):
                self.send_data(b'',status=416,extra={'Content-Range':f'bytes */{size}'});return
            if m[1]:start=int(m[1]);end=min(end,int(m[2])) if m[2] else end
            else:start=max(0,size-int(m[2]))
            if start>end or start>=size:
                self.send_data(b'',status=416,extra={'Content-Range':f'bytes */{size}'});return
            status=206
        self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(end-start+1));self.send_header('Content-Disposition',('inline' if inline else 'attachment')+"; filename*=UTF-8''"+quote(name));self.send_header('Accept-Ranges','bytes');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Cross-Origin-Resource-Policy','same-origin');self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','no-referrer')
        if status==206:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
        self.end_headers()
        try:
            with p.open('rb') as f:
                f.seek(start);remaining=end-start+1
                while remaining:
                    b=f.read(min(1024*1024,remaining))
                    if not b:break
                    self.wfile.write(b);remaining-=len(b)
        except (BrokenPipeError,ConnectionResetError):pass
    def do_GET(self):
        try:
            if not self.allowed():self.j({'error':'仅允许本机访问'},403);return
            u=urlsplit(self.path);path=unquote(u.path);q=parse_qs(u.query,keep_blank_values=True);arg=lambda k,d='':q.get(k,[d])[0]
            if path.startswith('/_launch/'):
                if not hmac.compare_digest(path.removeprefix('/_launch/').encode(),self.server.launch_key.encode()):
                    raise PermissionError("启动链接无效")
                if self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'):
                    raise PermissionError("请求来源不合法")
                self.send_data(b'',status=303,extra={
                    'Location':'/',
                    'Set-Cookie':f'{self.server.cookie_name}={self.server.session_key}; Path=/; HttpOnly; SameSite=Strict',
                })
                return
            self.require_session()
            if path in ('/','/app.js','/style.css','/legacy','/recovery.js','/recovery.css','/literature','/literature.js','/literature.css'):
                name={'/':'index.html','/legacy':'recovery.html','/app.js':'app.js','/style.css':'style.css','/recovery.js':'recovery.js','/recovery.css':'recovery.css','/literature':'literature.html','/literature.js':'literature.js','/literature.css':'literature.css'}[path]
                mime={'html':'text/html; charset=utf-8','js':'application/javascript; charset=utf-8','css':'text/css; charset=utf-8'}[name.split('.')[-1]]
                extra={'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; frame-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"} if path=='/' else None
                if path in ('/legacy','/literature'):
                    extra={'Content-Security-Policy':"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"}
                static=BASE/'assets'/name
                if not static.is_file():self.j({'error':'未找到'},404);return
                self.send_data(static.read_bytes(),mime,extra=extra);return
            if path=='/api/lit/original':
                name,data=lit_original(self.store,arg('id'))
                self.send_data(data,'application/pdf',extra={
                    'Content-Disposition':"attachment; filename*=UTF-8''"+quote(name),
                    'Content-Security-Policy':"default-src 'none'; sandbox",
                });return
            if path=='/api/lit/ai/status':self.j(lit_ai_status(self.store));return
            if path.startswith('/api/lit/'):self.j(lit_get(self.store,path,arg));return
            if path=='/api/info':self.j({'dir':str(self.store.dir),'notes':len(self.store.list_notes()),'files':len(self.store.list_files()),'legacyRev':self.store.legacy()['rev'],'workspaceId':self.store.workspace['id'],'database':str(self.store.db)});return
            if path=='/api/notes':self.j(self.store.list_notes(arg('q'),arg('cat'),arg('kind')));return
            if path=='/api/note':
                n=self.store.get_note(arg('id'));self.j(n if n else {'error':'未找到'},200 if n else 404);return
            if path=='/api/history':self.j(self.store.history(arg('id')));return
            if path=='/api/project-links':
                self.j(get_project_links(self.store,arg('kind'),arg('id')));return
            if path=='/api/project-objects':
                with self.store.connect() as c:self.j(project_objects(self.store,c,arg('project_id')))
                return
            if path=='/api/files':self.j(self.store.list_files(arg('q')));return
            if path=='/api/legacy':self.j(self.store.legacy());return
            if path=='/api/daily/drafts':self.j(daily_drafts(self.store,arg('kind'),arg('entry') if 'entry' in q else None));return
            if path=='/api/experiment-refs':self.j(read_experiment_refs(self.store,arg('record_id')));return
            if path=='/api/recovery':
                x=self.store.legacy()
                self.j(public_read(check_state(recovery_blank() if x['data'] is None else x['data']),x['rev']));return
            if path=='/api/profile':self.j(self.store.profile());return
            if path=='/api/search':self.j(search_context(self.store,arg('q')));return
            if path=='/api/backup':
                with tempfile.TemporaryDirectory() as td:
                    z=Path(td)/'backup.zip';self.store.backup(z);self.send_file(z,'application/zip','WJ_backup_'+datetime.date.today().isoformat()+'.zip',False)
                return
            if path.startswith('/api/file/'):key=path[len('/api/file/'):]
            elif path.count('/')==1 and path.endswith('.pdf'):key=path[1:]
            else:self.j({'error':'未找到'},404);return
            r=self.store.file_row(key)
            if not r:self.j({'error':'请先导入对应资料'},404);return
            ext=Path(r['name']).suffix.lower()
            mime={'.pdf':'application/pdf','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp'}.get(ext,'application/octet-stream')
            self.send_file(asset_path(self.store.dir,r['sha'],r['name']),mime,r['name'],ext in ('.pdf','.png','.jpg','.jpeg','.webp') and arg('download')!='1')
        except PermissionError as e:self.j({'error':str(e)},403)
        except LiteratureNotFound as e:self.j({'error':str(e)},404)
        except ValueError as e:self.j({'error':str(e)},400)
        except Exception as e:self.j({'error':str(e)},500)
    def do_POST(self):
        try:
            self.require_post();u=urlsplit(self.path)
            if u.path=='/api/project-links':
                self.j(update_project_links(self.store,self.read_json(4096)));return
            if u.path=='/api/lit/upload':
                n=int(self.headers.get('Content-Length','0'))
                name=parse_qs(u.query).get('name',[''])[0]
                if not 0<n<=LITERATURE_PDF_MAX or Path(safe_name(name)).suffix.lower()!='.pdf':
                    raise ValueError('请选择 20 MiB 内的 PDF')
                self.j(self.store.import_file(name,self.rfile,n,index_text=False));return
            if u.path=='/api/lit/ai/config':
                self.j(lit_ai_config(self.store,self.read_json(1024)));return
            if u.path=='/api/lit/ai/draft':
                self.j(lit_ai_draft(self.store,self.read_json(16000),Conflict));return
            if u.path.startswith('/api/lit/'):self.j(lit_post(self.store,u.path,self.read_json(),Conflict));return
            if u.path=='/api/note':self.j(self.store.save_note(self.read_json()));return
            if u.path=='/api/profile':self.j(self.store.save_profile(self.read_json()));return
            if u.path=='/api/assistant':self.j(assistant_chat(self.read_json()));return
            if u.path=='/api/export':self.j(export_text(self.store.dir,self.read_json()));return
            if u.path=='/api/daily-backup':self.j({'path':str(self.store.daily_backup())});return
            if u.path=='/api/legacy':self.j(self.store.write_legacy(self.read_json()));return
            if u.path=='/api/daily/drafts':self.j(change_draft(self.store,self.read_json(DRAFT_MAX*2),RECOVERY_FIELDS,Conflict));return
            if u.path=='/api/daily/restore':
                if self.headers.get('Content-Type')!='application/zip':raise ValueError('仅接收明确选择的 ZIP')
                if self.headers.get('X-WJ-Restore')!='fresh-directory':raise ValueError('请先确认恢复到新目录')
                self.j(restore_fresh(self.store,self.rfile,int(self.headers.get('Content-Length','0'))));return
            if u.path=='/api/recovery':self.j(recovery_action(self.store,self.read_json(),Conflict));return
            if u.path=='/api/sop-calc':self.j(sop_calc(self.store,self.read_json(8192),Conflict));return
            if u.path=='/api/experiment-refs':self.j(write_experiment_refs(self.store,self.read_json(4096)));return
            if u.path=='/api/recovery-calc':
                x=self.read_json()
                if not isinstance(x,dict):raise ValueError('请求格式错误')
                self.j(recovery_calculator(x.get('kind'),x.get('values')));return
            if u.path=='/api/upload':
                name=parse_qs(u.query).get('name',[''])[0];self.j(self.store.import_file(name,self.rfile,int(self.headers.get('Content-Length',0))));return
            self.j({'error':'未找到'},404)
        except PermissionError as e:self.j({'error':str(e)},403)
        except LiteratureNotFound as e:self.j({'error':str(e)},404)
        except LocalModelUnavailable as e:self.j({'error':str(e)},503)
        except Conflict as e:self.j({'error':str(e)},409)
        except (ValueError,TypeError,json.JSONDecodeError) as e:self.j({'error':str(e)},400)
        except Exception as e:self.j({'error':str(e)},500)
def run_self_test():
    """Headless frozen/source acceptance using only synthetic files."""
    import http.client
    from contextlib import closing
    with tempfile.TemporaryDirectory() as td:
        root=Path(td)
        st=Store(root/'workspace')
        server=WorkspaceServer(0,st)
        worker=threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        def fetch(method,path,*,cookie=None,obj=None):
            headers={}
            if cookie is not None:headers['Cookie']=cookie
            if method=='POST':headers['Origin']=server.origin
            data=None if obj is None else dump(obj).encode()
            if data is not None:headers['Content-Type']='application/json'
            with closing(http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)) as c:
                c.request(method,path,data,headers)
                r=c.getresponse()
                return r.status,dict(r.getheaders()),r.read()
        try:
            assert fetch('GET','/api/info')[0]==403
            assert fetch('GET','/legacy')[0]==403
            assert fetch('GET','/literature')[0]==403
            status,headers,_=fetch('GET','/_launch/'+server.launch_key)
            assert status==303 and headers['Location']=='/'
            cookie=headers['Set-Cookie'].split(';',1)[0]
            for p in ('/','/app.js','/style.css','/legacy','/recovery.js','/recovery.css','/literature','/literature.js','/literature.css'):
                assert fetch('GET',p,cookie=cookie)[0]==200,p
            assert json.loads(fetch('GET','/api/recovery',cookie=cookie)[2])['rev']==0
            caps=json.loads(fetch('GET','/api/lit/capabilities',cookie=cookie)[2])
            assert caps['reader'] is True and caps['sentence_translation'] is False
            ai=json.loads(fetch('GET','/api/lit/ai/status',cookie=cookie)[2])
            assert ai['enabled'] is False and ai['model'] is None
            assert ai['endpoint']=='127.0.0.1:11434'
            assert fetch('GET','/api/lit/ai/status')[0]==403
            s,_,data=fetch('POST','/api/lit/glossary',cookie=cookie,obj={'selection':'active site'})
            assert s==200 and json.loads(data)['matches']==[{'term':'active site','gloss':'活性位点'}]
            named={'kind':'linear','values':{'slope':2,'intercept':1,'response':7}}
            status,_,data=fetch('POST','/api/recovery-calc',cookie=cookie,obj=named)
            assert status==200 and next(iter(json.loads(data).values()))==3
            request={'action':'save','rev':0,'kind':'records','id':'','values':{'title':'Synthetic recovery record','date':'2026-12-11'}}
            assert fetch('POST','/api/recovery',obj=request)[0]==403
            status,_,payload=fetch('POST','/api/recovery',cookie=cookie,obj=request)
            assert status==200 and json.loads(payload)['rev']==1
            st.import_file('synthetic.txt',io.BytesIO(b'smoke'),5)
            status,_,payload=fetch('GET','/api/backup',cookie=cookie)
            assert status==200
            archive=root/'checked.zip';archive.write_bytes(payload)
            recovered=Store(workspace_restore(archive,root/'new_workspace'))
            assert recovered.legacy()==st.legacy() and len(recovered.list_files())==1
        finally:
            server.shutdown()
            worker.join(timeout=10)
            server.server_close()

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--data-dir');p.add_argument('--choose-dir',action='store_true')
    p.add_argument('--port',type=int,default=0);p.add_argument('--no-browser',action='store_true')
    p.add_argument('--browser',action='store_true');p.add_argument('--self-test',action='store_true')
    p.add_argument('--restore',metavar='ZIP',help='校验备份并恢复到 --data-dir 指定的全新目录')
    a=p.parse_args()
    if a.restore:
        if not a.data_dir:p.error('--restore requires --data-dir')
        print(workspace_restore(a.restore,a.data_dir))
        return
    if a.self_test:
        run_self_test()
        return
    directory,cfg=select_location(a.data_dir,a.choose_dir,a.no_browser)
    if directory is None:return
    with WorkspaceLock(directory):
        store=Store(directory)
        atomic_write(cfg,dump({'dir':str(store.dir),'id':store.workspace['id']}).encode())
        backup_path=store.dir/"backups"/("WJ_"+datetime.date.today().isoformat()+".zip")
        if not backup_path.exists():store.daily_backup()
        httpd=WorkspaceServer(a.port,store)
        url=httpd.launch_url
        try:
            if sys.platform=='win32' and not a.browser and not a.no_browser:
                worker=threading.Thread(target=httpd.serve_forever,daemon=True);worker.start()
                try:
                    import webview
                    webview.create_window('Wang · Research Workspace',url,width=1380,height=900,min_size=(900,620))
                    webview.start(gui='edgechromium',debug=False)
                except Exception:
                    # Browser fallback still local; explicit control to stop local service.
                    import tkinter as tk
                    webbrowser.open(url)
                    r=tk.Tk();r.title('Wang · 本地工作台')
                    tk.Label(r,text='桌面窗口不可用，已尝试浏览器模式。\\n关闭本窗口以停止工作台。',padx=24,pady=18).pack()
                    tk.Button(r,text='打开工作台',command=lambda:webbrowser.open(url)).pack(pady=4)
                    tk.Button(r,text='退出',command=r.destroy).pack(pady=8)
                    r.mainloop()
                finally:
                    httpd.shutdown();worker.join(timeout=10)
            else:
                print('Wang V13 alpha | '+str(store.dir)+' | '+url,flush=True)
                if not a.no_browser:threading.Timer(.3,lambda:webbrowser.open(url)).start()
                httpd.serve_forever()
        except KeyboardInterrupt:pass
        finally:
            httpd.server_close()
            store.daily_backup()
if __name__=='__main__':
    try:main()
    except Exception as e:
        if sys.platform=="win32" and getattr(sys,"frozen",False) and "--self-test" not in sys.argv:
            try:
                import tkinter as tk
                from tkinter import messagebox
                w=tk.Tk();w.withdraw();messagebox.showerror("Wang 启动失败",str(e));w.destroy()
            except Exception:pass
        raise

