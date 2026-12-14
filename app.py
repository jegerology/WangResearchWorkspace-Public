#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Wang local workspace. Python standard library only. No remote execution."""
import argparse, secrets, hmac, datetime, hashlib, html, io, json, mimetypes, os, re, shutil, sqlite3, tempfile, threading, time, uuid, webbrowser, zipfile, sys
from wj_core import initialize_workspace, asset_path, asset_directory, atomic_write, select_location, assistant_chat, search_context, export_text, workspace_backup, workspace_restore, WorkspaceLock
from wj_recovery import blank as recovery_blank, check_state, public_read, perform as recovery_action, calculator as recovery_calculator
from wj_literature import DDL as LITERATURE_DDL, PDF_MAX as LITERATURE_PDF_MAX, LiteratureNotFound, get as lit_get, post as lit_post, original as lit_original
from wj_upgrade import APP_VERSION, CURRENT_SCHEMA, preflight as schema_preflight, upgrade_database, install_fence
from wj_projects import migrate as migrate_projects, get as get_project_links, update as update_project_links, project_objects
from wj_core import file_sha
from wj_startup_feedback import desktop_fallback_text, open_workspace, report_failure, start_desktop
from wj_backup_status import BackupStatus
from wj_original_read import verified_open
from wj_import_stages import mark_stage, PAYLOAD
from wj_archive_policy import read as archive_policy, save as save_archive_policy, admit as admit_archive, ensure_space as ensure_archive_space
from wj_learning_bundle import receive as receive_learning_bundle, mapping as learning_mapping, _key as learning_key
from wj_note_workbench import snapshot as note_snapshot, export_word as note_word
from wj_review_import import import_review
from wj_context_assistant import local_draft as context_draft, dilution as context_dilution, public_search as context_search
from wj_public_search import search as multi_public_search
from wj_ai_preferences import get as ai_preferences, set_preferences as set_ai_preferences, require_public_search
from wj_qa_router import route as qa_route
from wj_global_qa import answer as qa_answer
from wj_lit_ai import LocalModelUnavailable, config as lit_ai_status, configure as lit_ai_config, draft as lit_ai_draft
from wj_daily import DRAFT_DDL, DRAFT_MAX, drafts as daily_drafts, change_draft, consume_draft, restore_fresh
from wj_recovery import FIELDS as RECOVERY_FIELDS
from wj_note_drafts import read as note_drafts, change as change_note_draft, consume as consume_note_draft, MAX_BYTES as NOTE_DRAFT_MAX
from wj_sop_calc import DDL as SOP_CALC_DDL, execute as sop_calc
from wj_research_refs import DDL as EXPERIMENT_REFS_DDL, read as read_experiment_refs, write as write_experiment_refs
from wj_agenda import snapshot as agenda_snapshot, history as agenda_history
from wj_ui_preferences import read as ui_preferences, save as save_ui_preferences, read_reader, save_reader
from wj_workbench_layout import read as workbench_layout, save as save_workbench_layout
from wj_zotero_workspace import read_page as zotero_page
from wj_project_export import catalog as paper_catalog, preview as paper_preview, write_package as paper_package
from wj_experiment_data import DDL as EXPERIMENT_DATA_DDL, read as read_experiment_data, save as save_experiment_data
from wj_experiment_results import attach as attach_experiment_result, read_results as read_experiment_results, table_preview as experiment_table_preview, record_links as experiment_record_links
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
TYPES={".pdf",".png",".jpg",".jpeg",".webp",".txt",".md",".sh",".py",".r",".inp",".mdp",".pml",".csv",".tsv",".xvg",".fasta",".faa",".fa",".pdb",".cif",".json",".zip",".docx",".xlsx",".pptx"}
def now(): return datetime.datetime.now().astimezone().isoformat(timespec="seconds")
def dump(x): return json.dumps(x,ensure_ascii=False,separators=(",",":"))
def safe_name(s):
    s=Path(str(s).replace("\\","/")).name
    s=re.sub(r'[\x00-\x1f<>:"|?*]','_',s).strip(" .")
    return (s or "file")[:180]
class Conflict(Exception): pass
class Store:
    def __init__(self, directory):
        self.dir=Path(directory).expanduser().resolve()
        if self.dir.is_relative_to(APP_HOME):
            raise ValueError('工作区必须位于程序目录之外；请选择原来的独立工作区目录。')
        self.db=self.dir/"database"/"workspace.db"
        schema_preflight(self.db)  # newer unknown schema is refused before writing metadata
        self.workspace=initialize_workspace(self.dir)
        self.files=self.dir/"library"/"attachments"
        self.lock=threading.RLock()
        self.import_lock=threading.Lock()
        self.index_lock=threading.Lock()
        self.backup_status=BackupStatus()
        self.startup_recovery=None
        existing=self.db.exists()
        self.upgrade_backup=upgrade_database(self.dir,self.db) if existing else None
        with self.connect() as c:
            c.executescript("""PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY,title TEXT NOT NULL,category TEXT NOT NULL,kind TEXT NOT NULL,body TEXT NOT NULL,payload TEXT NOT NULL,version INTEGER NOT NULL,updated TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS notes_category ON notes(category,kind);
                CREATE TABLE IF NOT EXISTS revisions(note_id TEXT,version INTEGER,payload TEXT NOT NULL,PRIMARY KEY(note_id,version));
                CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY,name TEXT NOT NULL,sha TEXT NOT NULL,size INTEGER NOT NULL,created TEXT NOT NULL,category TEXT NOT NULL,text_content TEXT DEFAULT '');
                CREATE INDEX IF NOT EXISTS files_sha ON files(sha);
                CREATE TABLE IF NOT EXISTS legacy(id INTEGER PRIMARY KEY CHECK(id=1),rev INTEGER NOT NULL,payload TEXT);
                INSERT INTO legacy (id,rev,payload) SELECT 1,0,NULL
                WHERE NOT EXISTS (SELECT 1 FROM legacy WHERE id=1);
            """)
            c.executescript(LITERATURE_DDL)
            c.executescript(DRAFT_DDL)
            c.executescript(SOP_CALC_DDL)
            c.executescript(EXPERIMENT_REFS_DDL)
            c.executescript(EXPERIMENT_DATA_DDL)
            migrate_projects(c)
            # Personal legacy seeds are never loaded from the program directory.
            # Existing workspace data remains unchanged; migrate old standalone
            # Library resources through an explicit, reviewed local import.
            if not existing:
                if not c.in_transaction:c.execute('BEGIN IMMEDIATE')
                install_fence(c)
    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.db,timeout=15)
        try:
            c.row_factory=sqlite3.Row
            c.execute('PRAGMA busy_timeout=15000')
            # Every writer connection explicitly requests a durable WAL commit.
            c.execute('PRAGMA synchronous=FULL')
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
    def save_note(self,n,*,note_draft=None,learning_bundle=None):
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
            previous=json.loads(r['payload']) if r else {}
            # Preserve existing legacy references during unrelated edits, but
            # never introduce a new dangling file ID. Historical rows stay intact.
            old_ids={i for i in [previous.get('file_id'),*(previous.get('attachments') or [])] if isinstance(i,str) and i}
            new_ids={i for i in [out['file_id'],*out['attachments']] if i}
            for fid in new_ids-old_ids:
                if c.execute('SELECT 1 FROM files WHERE id=?',(fid,)).fetchone() is None:
                    raise ValueError('新增附件不存在，请先导入原件')
            if note_draft is not None:consume_note_draft(c,note_draft,out['id'],expected,Conflict)
            if r:c.execute("INSERT OR IGNORE INTO revisions VALUES(?,?,?)",(out['id'],r['version'],r['payload']))
            if learning_bundle is not None:
                if r or expected!=0:raise Conflict('学习资料只能创建新条目，不覆盖既有笔记')
                c.execute('INSERT INTO meta(key,value) VALUES(?,?)',(learning_key(out['id']),dump(learning_bundle)))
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
        # Serialize this workspace's file staging without blocking normal record writes.
        with self.import_lock:
            return self._import_file(name,stream,n,index_text=index_text)
    def _import_file(self,name,stream,n,*,index_text=True):
        name=safe_name(name);suffix=Path(name).suffix.lower()
        if suffix not in TYPES:raise ValueError("不支持该文件类型；不导入可执行程序。")
        admit_archive(self,n)
        # Own the unpublished stage for the entire operation, including connection
        # and BEGIN failures. Published library bytes are outside this directory.
        with tempfile.TemporaryDirectory(dir=self.dir,prefix='.wj-original-') as staging:
            mark_stage(Path(staging),self.workspace['id'])
            h=hashlib.sha256()
            tmp=Path(staging)/PAYLOAD
            with tmp.open('xb') as f:
                try:
                    remaining=n
                    while remaining:
                        data=stream.read(min(1024*1024,remaining))
                        if not data:raise ValueError("上传中断")
                        if len(data)>remaining:raise ValueError('上传长度不一致')
                        ensure_archive_space(self.dir,remaining)
                        f.write(data);h.update(data);remaining-=len(data)
                    # Do not acknowledge a DB reference until the original bytes have
                    # been flushed through the OS. Failed flush leaves no catalog row.
                    f.flush();os.fsync(f.fileno())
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
                    if target.resolve()!=target:
                        raise ValueError('原件路径异常；不会写入或覆盖')
                    if target.exists():
                        if not target.is_file() or target.stat().st_size!=n or file_sha(target)!=sha:
                            raise ValueError('现有原件哈希校验失败；不会覆盖')
                    else:
                        target.parent.mkdir(parents=True,exist_ok=True);tmp.replace(target)
                    # Repeat the directory barrier on retries after a failed flush.
                    # Windows directory durability still needs native verification.
                    if os.name=='posix':
                        with target.open('rb') as original:os.fsync(original.fileno())
                        fd=os.open(target.parent,os.O_RDONLY|os.O_DIRECTORY)
                        try:os.fsync(fd)
                        finally:os.close(fd)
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
                elif suffix=='.pdf' and index_text and n<=20*1024*1024:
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
        if type(x) is not dict or type(x.get('rev')) is not int or x['rev']<0:
            raise ValueError("工作区修订号无效")
        # Enforce the same admission rules used by recovery readers before
        # consuming a draft or changing the authoritative revision.
        v=check_state(x.get('data'))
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
    def daily_snapshots(self):
        # Only names produced by the daily backup service, including old releases.
        pattern=re.compile(r'WJ_(\d{4}-\d{2}-\d{2})(?:_\d{6}_\d{6}_[0-9a-f]{12})?\.zip')
        found=[]
        for p in (self.dir/"backups").iterdir():
            m=pattern.fullmatch(p.name)
            if not m or p.is_symlink() or not p.is_file():continue
            try:day=datetime.date.fromisoformat(m[1])
            except ValueError:continue
            found.append((day,p))
        return found
    def daily_backup(self):
        # Separate verified snapshots: never replace today's earlier recovery point.
        stamp=datetime.datetime.now()
        name="WJ_"+stamp.strftime("%Y-%m-%d_%H%M%S_%f_")+uuid.uuid4().hex[:12]+".zip"
        target=self.dir/"backups"/name
        with self.lock:
            if target.exists() or target.is_symlink():raise FileExistsError("备份标识冲突")
            self.backup(target)
            # Do not infer restorability from a filename or date. Until there is
            # an explicit verified retention operation, preserve every old ZIP.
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
    def send_file(self,p,mime,name,inline=True,*,expected=None):
        with (verified_open(p,*expected) if expected is not None else p.open('rb')) as f:
            self.send_open_file(f,mime,name,inline)
    def send_open_file(self,f,mime,name,inline):
        size=os.fstat(f.fileno()).st_size;start=0;end=size-1;status=200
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
            if path in ('/context-assistant.js','/context-assistant.css','/ui-preferences.js','/ui-preferences.css','/zotero-local.js','/wj-attachment-input.js','/wj-attachment-input.css'):
                name=path[1:];static=BASE/'assets'/name
                if not static.is_file():self.j({'error':'未找到'},404);return
                self.send_data(static.read_bytes(),'application/javascript; charset=utf-8' if name.endswith('.js') else 'text/css; charset=utf-8');return
            if path in ('/','/app.js','/style.css','/legacy','/recovery.js','/recovery.css','/literature','/literature.js','/literature.css'):
                name={'/':'index.html','/legacy':'recovery.html','/app.js':'app.js','/style.css':'style.css','/recovery.js':'recovery.js','/recovery.css':'recovery.css','/literature':'literature.html','/literature.js':'literature.js','/literature.css':'literature.css'}[path]
                mime={'html':'text/html; charset=utf-8','js':'application/javascript; charset=utf-8','css':'text/css; charset=utf-8'}[name.split('.')[-1]]
                extra={'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; frame-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"} if path=='/' else None
                if path in ('/legacy','/literature'):
                    extra={'Content-Security-Policy':"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; object-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"}
                static=BASE/'assets'/name
                if not static.is_file():self.j({'error':'未找到'},404);return
                self.send_data(static.read_bytes(),mime,extra=extra);return
            if path=='/api/lit/page-image':
                from wj_pdf_render import render_png
                try:page_no=int(arg('page'));width=int(arg('width','1600'))
                except (TypeError,ValueError):raise ValueError('PDF 渲染参数无效') from None
                if not 1<=page_no<=300 or not 400<=width<=2400:raise ValueError('PDF 渲染参数超出范围')
                _,raw=lit_original(self.store,arg('id'))
                self.send_data(render_png(raw,page_no,width),'image/png',extra={'Content-Security-Policy':"default-src 'none'; sandbox"});return
            if path=='/api/lit/original':
                name,data=lit_original(self.store,arg('id'))
                self.send_data(data,'application/pdf',extra={
                    'Content-Disposition':"attachment; filename*=UTF-8''"+quote(name),
                    'Content-Security-Policy':"default-src 'none'; sandbox",
                });return
            if path=='/api/context/preferences':self.j(ai_preferences(self.store));return
            if path=='/api/lit/ai/status':self.j(lit_ai_status(self.store));return
            if path.startswith('/api/lit/'):self.j(lit_get(self.store,path,arg));return
            if path=='/api/startup-recovery':self.j({'checked':self.store.startup_recovery is not None,'result':self.store.startup_recovery});return
            if path=='/api/backup-status':self.j(self.store.backup_status.snapshot());return
            if path=='/api/info':self.j({'dir':str(self.store.dir),'notes':len(self.store.list_notes()),'files':len(self.store.list_files()),'legacyRev':self.store.legacy()['rev'],'workspaceId':self.store.workspace['id'],'database':str(self.store.db),'appVersion':APP_VERSION,'workspaceSchema':CURRENT_SCHEMA});return
            if path=='/api/note-drafts':self.j(note_drafts(self.store,arg('entry') if 'entry' in q else None));return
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
            if path=='/api/experiment-results/by-file':self.j(experiment_record_links(self.store,arg('file_id')));return
            if path=='/api/experiment-results/table':self.j(experiment_table_preview(self.store,arg('record_id'),arg('file_id')));return
            if path=='/api/project-export/catalog':self.j(paper_catalog(self.store,arg('project_id')));return
            if path=='/api/experiment-data':self.j(read_experiment_data(self.store,arg('record_id')));return
            if path=='/api/experiment-results':self.j(read_experiment_results(self.store,arg('record_id')));return
            if path=='/api/experiment-refs':self.j(read_experiment_refs(self.store,arg('record_id')));return
            if path=='/api/recovery':
                x=self.store.legacy()
                self.j(public_read(check_state(recovery_blank() if x['data'] is None else x['data']),x['rev']));return
            if path=='/api/agenda/history':self.j(agenda_history(self.store,scope=arg('scope','all'),project_id=arg('project_id'),query=arg('q'),start=arg('start'),end=arg('end'),offset=int(arg('offset','0'))));return
            if path=='/api/agenda':self.j(agenda_snapshot(self.store,arg('start'),arg('end'),arg('scope'),arg('project_id')));return
            if path=='/api/workbench-layout':self.j(workbench_layout(self.store,arg('scope')));return
            if path=='/api/reader-layout':self.j(read_reader(self.store));return
            if path=='/api/learning-bundle':self.j(learning_mapping(self.store,arg('id')));return
            if path=='/api/local-index':
                from wj_local_index import index_status
                self.j(index_status(self.store));return
            if path=='/api/archive-policy':self.j(archive_policy(self.store));return
            if path=='/api/ui-preferences':self.j(ui_preferences(self.store));return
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
            self.send_file(asset_path(self.store.dir,r['sha'],r['name']),mime,r['name'],ext in ('.pdf','.png','.jpg','.jpeg','.webp') and arg('download')!='1',expected=(r['sha'],r['size']))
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
            if u.path=='/api/zotero-local/page':self.j(zotero_page(self.read_json(4096)));return
            if u.path.startswith('/api/lit/'):self.j(lit_post(self.store,u.path,self.read_json(),Conflict));return
            if u.path=='/api/context/draft':
                self.j(context_draft(self.read_json(12000)));return
            if u.path=='/api/context/dilution':
                self.j(context_dilution(self.read_json(4096)));return
            if u.path=='/api/context/preferences':
                self.j(set_ai_preferences(self.store,self.read_json(1024)));return
            if u.path=='/api/context/search-multi':
                require_public_search(self.store)
                self.j(multi_public_search(self.read_json(4096)));return
            if u.path=='/api/context/search':
                require_public_search(self.store)
                self.j(context_search(self.read_json(4096)));return
            if u.path=='/api/review/import':
                result=import_review(self.store,self.read_json(4*1024*1024),asset_path=asset_path)
                if result['state']=='created':
                    try:result['snapshot']=note_snapshot(self.store,{'id':result['note_id'],'version':result['version']})
                    except (ValueError,OSError):result['snapshot_warning']='笔记已保存；文件副本生成失败，请在笔记详情重试'
                self.j(result);return
            if u.path=='/api/note/files':
                self.j(note_snapshot(self.store,self.read_json(4096)));return
            if u.path=='/api/note/word':
                raw,name=note_word(self.store,self.read_json(4096))
                self.send_data(raw,'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                    extra={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(Path(name).name)});return
            if u.path=='/api/qa':
                x=self.read_json(8192)
                if (not isinstance(x,dict) or set(x)!={'question','model','profile','confirmed','gpu_allowed'}
                        or x['confirmed'] is not True or type(x['gpu_allowed']) is not bool):
                    raise PermissionError('请明确确认本地模型读取知识库')
                rows=[];mapping={};total=0
                with self.store.lock:
                    listed=self.store.list_notes()
                    if len(listed)>1000:raise ValueError('当前知识库超过原型检索上限，需分区索引')
                    for item in listed:
                        n=self.store.get_note(item['id'])
                        if n is None:continue
                        body=n['body'];total+=len(body.encode())
                        if total>16000000 or len(body)>200000 or len(n['title'])>300:
                            raise ValueError('当前知识库超过原型检索上限，需分区索引')
                        oid='note:'+hashlib.sha256(n['id'].encode()).hexdigest()[:32]
                        rev=hashlib.sha256(dump(n).encode()).hexdigest()
                        mapping[oid]=n['id']
                        rows.append({'id':oid,'revision':rev,'title':n['title'],'body':body})
                prepared=qa_route(x['question'],snapshot=rows,scope=[(n['id'],n['revision']) for n in rows])
                result=qa_answer(prepared,model=x['model'],profile=x['profile'],confirmed=True,gpu_allowed=x['gpu_allowed'])
                if 'notice' in prepared:result['notice']=prepared['notice']
                for source in result.get('sources',[]):source['note_id']=mapping[source['id']]
                self.j(result);return
            if u.path=='/api/note-drafts':self.j(change_note_draft(self.store,self.read_json(NOTE_DRAFT_MAX*2),Conflict));return
            if u.path=='/api/note':self.j(self.store.save_note(self.read_json()));return
            if u.path=='/api/workbench-layout':self.j(save_workbench_layout(self.store,self.read_json(32768),Conflict));return
            if u.path=='/api/reader-layout':self.j(save_reader(self.store,self.read_json(4096)));return
            if u.path=='/api/learning-bundle':
                if self.headers.get('Content-Type')!='application/zip':raise ValueError('请选择学习资料 ZIP')
                self.j(receive_learning_bundle(self.store,self.rfile,int(self.headers.get('Content-Length','0')),mode=self.headers.get('X-WJ-Learning'),expected=self.headers.get('X-WJ-Bundle-SHA256',''),conflict=Conflict));return
            if u.path=='/api/local-index':
                request=self.read_json(1024)
                if not isinstance(request,dict) or set(request)!={'confirmed','retry'} or request['confirmed'] is not True or type(request['retry']) is not bool:
                    raise PermissionError('请明确确认本地索引操作')
                if not self.store.index_lock.acquire(blocking=False):
                    raise Conflict('已有本地索引批次正在处理')
                try:
                    from wj_local_index import rebuild_missing
                    try:result=rebuild_missing(self.store,confirmed=True,retry=request['retry'])
                    except (ValueError,OSError,sqlite3.Error,RuntimeError):
                        raise ValueError('本地索引未完成；当前批次未确认成功，请核查原件及备份。') from None
                    self.j(result)
                finally:self.store.index_lock.release()
                return
            if u.path=='/api/archive-policy':self.j(save_archive_policy(self.store,self.read_json(4096),Conflict));return
            if u.path=='/api/ui-preferences':self.j(save_ui_preferences(self.store,self.read_json(4096)));return
            if u.path=='/api/profile':self.j(self.store.save_profile(self.read_json()));return
            if u.path=='/api/assistant':self.j(assistant_chat(self.read_json()));return
            if u.path=='/api/export':self.j(export_text(self.store.dir,self.read_json()));return
            if u.path=='/api/daily-backup':self.j({'path':str(self.store.backup_status.attempt(self.store,'manual',raise_failure=True))});return
            if u.path=='/api/legacy':self.j(self.store.write_legacy(self.read_json()));return
            if u.path=='/api/daily/drafts':self.j(change_draft(self.store,self.read_json(DRAFT_MAX*2),RECOVERY_FIELDS,Conflict));return
            if u.path=='/api/daily/restore':
                if self.headers.get('Content-Type')!='application/zip':raise ValueError('仅接收明确选择的 ZIP')
                if self.headers.get('X-WJ-Restore')!='fresh-directory':raise ValueError('请先确认恢复到新目录')
                self.j(restore_fresh(self.store,self.rfile,int(self.headers.get('Content-Length','0'))));return
            if u.path=='/api/recovery':self.j(recovery_action(self.store,self.read_json(),Conflict));return
            if u.path=='/api/sop-calc':self.j(sop_calc(self.store,self.read_json(8192),Conflict));return
            if u.path=='/api/project-export/preview':self.j(paper_preview(self.store,self.read_json(262144)));return
            if u.path=='/api/project-export/download':
                request=self.read_json(262144)
                with tempfile.TemporaryDirectory() as td:
                    fmt=request.get('format') if isinstance(request,dict) else None
                    formats={'csv':('experiment_records.csv','text/csv; charset=utf-8'),'markdown':('paper_materials.md','text/markdown; charset=utf-8'),'word':('paper_materials.docx','application/vnd.openxmlformats-officedocument.wordprocessingml.document'),'zip':('paper_materials.zip','application/zip')}
                    if not isinstance(fmt,str) or fmt not in formats:raise ValueError('导出格式不合法')
                    filename,mime=formats[fmt]
                    target=Path(td)/filename
                    paper_package(self.store,request,target)
                    self.send_file(target,mime,filename,False)
                return
            if u.path=='/api/experiment-data':self.j(save_experiment_data(self.store,self.read_json(262144)));return
            if u.path=='/api/experiment-results/upload':
                params=parse_qs(u.query,keep_blank_values=True)
                if set(params)!={'record_id','project_id','name'} or any(len(v)!=1 for v in params.values()):raise ValueError('结果附件参数不合法')
                self.j(attach_experiment_result(self.store,params['record_id'][0],params['project_id'][0],safe_name(params['name'][0]),self.rfile,int(self.headers.get('Content-Length','0')),confirmed=self.headers.get('X-WJ-Result')=='attach'));return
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
            for p,mime in (('/wj-attachment-input.js','application/javascript'),('/wj-attachment-input.css','text/css')):
                assert fetch('GET',p)[0]==403,p
                status,headers,body=fetch('GET',p,cookie=cookie)
                assert status==200 and headers['Content-Type'].startswith(mime) and body,p
            assert fetch('GET','/wj-attachment-input.js/extra',cookie=cookie)[0]==404
            for p in ('/','/app.js','/style.css','/legacy','/recovery.js','/recovery.css','/literature','/literature.js','/literature.css'):
                assert fetch('GET',p,cookie=cookie)[0]==200,p
            assert json.loads(fetch('GET','/api/recovery',cookie=cookie)[2])['rev']==0
            caps=json.loads(fetch('GET','/api/lit/capabilities',cookie=cookie)[2])
            assert caps['reader'] is True and caps['sentence_translation'] is False
            ai=json.loads(fetch('GET','/api/lit/ai/status',cookie=cookie)[2])
            assert ai['enabled'] is False and ai['model'] is None
            assert ai['endpoint']=='127.0.0.1:11434'
            assert fetch('GET','/api/lit/ai/status')[0]==403
            # Note draft API is session-protected and uses the real Store transaction.
            assert fetch('GET','/api/workbench-layout?scope=desk')[0]==403
            assert fetch('GET','/api/backup-status')[0]==403
            assert fetch('GET','/api/startup-recovery')[0]==403
            assert json.loads(fetch('GET','/api/backup-status',cookie=cookie)[2])['state']=='not_checked'
            assert json.loads(fetch('GET','/api/startup-recovery',cookie=cookie)[2])['checked'] is False
            layout={'scope':'desk','expected_revision':0,'values':{'left':True,'right':False,'leftWidth':260,'rightWidth':240}}
            assert json.loads(fetch('GET','/api/workbench-layout?scope=desk',cookie=cookie)[2])=={'revision':0,'values':None}
            assert fetch('POST','/api/workbench-layout',obj=layout)[0]==403
            status,_,data=fetch('POST','/api/workbench-layout',cookie=cookie,obj=layout)
            assert status==200
            layout_ack=json.loads(data)
            assert layout_ack=={'revision':1,'values':layout['values']}
            assert fetch('POST','/api/workbench-layout',cookie=cookie,obj=layout)[0]==409
            assert json.loads(fetch('GET','/api/workbench-layout?scope=desk',cookie=cookie)[2])==layout_ack
            assert fetch('GET','/api/note-drafts')[0]==403
            draft_file=st.import_file('synthetic.txt',io.BytesIO(b'smoke'),5)
            draft_id='U-'+'c'*32
            draft_values={'title':'','category':'Synthetic','kind':'专业知识','status':'草稿',
                'source':'','body':'未完成正文','code':'','ext':'txt','file':'','file_id':'',
                'editor':'','change':'','page':0,'attachments':[draft_file['id']]}
            status,_,payload=fetch('POST','/api/note-drafts',cookie=cookie,obj={
                'action':'put','entry':draft_id,'token':'','base':0,'values':draft_values})
            assert status==200
            draft_ack=json.loads(payload);draft_token=draft_ack['token']
            status,_,payload=fetch('GET','/api/note-drafts?entry='+draft_id,cookie=cookie)
            assert status==200 and json.loads(payload)['draft']['values']==draft_values
            status,_,_=fetch('POST','/api/note-drafts',cookie=cookie,obj={
                'action':'finalize','entry':draft_id,'token':draft_token})
            assert status==400
            assert json.loads(fetch('GET','/api/note-drafts?entry='+draft_id,cookie=cookie)[2])['draft']['token']==draft_token
            draft_values['title']='Synthetic finalized note'
            status,_,payload=fetch('POST','/api/note-drafts',cookie=cookie,obj={
                'action':'put','entry':draft_id,'token':draft_token,'base':0,'values':draft_values})
            assert status==200
            new_token=json.loads(payload)['token']
            status,_,_=fetch('POST','/api/note-drafts',cookie=cookie,obj={
                'action':'put','entry':draft_id,'token':draft_token,'base':0,'values':draft_values})
            assert status==409
            status,_,payload=fetch('POST','/api/note-drafts',cookie=cookie,obj={
                'action':'finalize','entry':draft_id,'token':new_token})
            assert status==200 and json.loads(payload)['version']==1
            assert json.loads(fetch('GET','/api/note-drafts?entry='+draft_id,cookie=cookie)[2])['draft'] is None
            assert st.get_note(draft_id)['attachments']==[draft_file['id']]
            s,_,data=fetch('POST','/api/lit/glossary',cookie=cookie,obj={'selection':'active site'})
            assert s==200 and json.loads(data)['matches']==[{'term':'active site','gloss':'活性位点'}]
            named={'kind':'linear','values':{'slope':2,'intercept':1,'response':7}}
            status,_,data=fetch('POST','/api/recovery-calc',cookie=cookie,obj=named)
            assert status==200 and next(iter(json.loads(data).values()))==3
            request={'action':'save','rev':0,'kind':'records','id':'','values':{'title':'Synthetic recovery record','date':'2026-12-11'}}
            assert fetch('POST','/api/recovery',obj=request)[0]==403
            status,_,payload=fetch('POST','/api/recovery',cookie=cookie,obj=request)
            assert status==200 and json.loads(payload)['rev']==1
            status,_,payload=fetch('GET','/api/backup',cookie=cookie)
            assert status==200
            archive=root/'checked.zip';archive.write_bytes(payload)
            recovered=Store(workspace_restore(archive,root/'new_workspace'))
            assert recovered.legacy()==st.legacy() and len(recovered.list_files())==1
            assert workbench_layout(recovered,'desk')==layout_ack
            path='/api/file/'+draft_file['id']
            assert fetch('GET',path)[0]==403
            status,_,data=fetch('GET',path,cookie=cookie)
            assert status==200 and data==b'smoke'
            row=st.file_row(draft_file['id'])
            asset_path(st.dir,row['sha'],row['name']).write_bytes(b'bad!!')
            assert fetch('GET',path,cookie=cookie)[0]==400
            assert recovered.file_row(draft_file['id'])['sha']==row['sha']
        finally:
            server.shutdown()
            worker.join(timeout=10)
            server.server_close()

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--data-dir');p.add_argument('--choose-dir',action='store_true')
    p.add_argument('--setup-workspace',action='store_true',help='打开本地工作区设置向导')
    p.add_argument('--index-local',choices=('resume','retry'),help='关闭工作台后恢复一批本地索引，或重试未提取项')
    p.add_argument('--confirm-index',action='store_true',help='明确确认本地索引操作')
    p.add_argument('--port',type=int,default=0);p.add_argument('--no-browser',action='store_true')
    p.add_argument('--browser',action='store_true');p.add_argument('--self-test',action='store_true')
    p.add_argument('--restore',metavar='ZIP',help='校验备份并恢复到 --data-dir 指定的全新目录')
    a=p.parse_args()
    if a.index_local:
        if not a.data_dir or not a.confirm_index or a.restore or a.self_test or a.setup_workspace or a.choose_dir or a.browser:
            p.error('--index-local requires --data-dir and --confirm-index; no other operation')
        from wj_workspace_setup import existing_identity
        from wj_local_index import rebuild_missing
        try:
            selected=existing_identity(a.data_dir, APP_HOME)
            with WorkspaceLock(selected['path']):
                if existing_identity(selected['path'], APP_HOME)['id']!=selected['id']:
                    raise ValueError('工作区身份变化')
                if schema_preflight(selected['path']/'database'/'workspace.db')!=CURRENT_SCHEMA:
                    raise ValueError('请先完成正常工作区升级')
                store=Store(selected['path'])
                result=rebuild_missing(store,confirmed=True,retry=a.index_local=='retry')
        except (ValueError,OSError,sqlite3.Error,RuntimeError):
            p.exit(1,'本地索引未完成；请核查工作区及原件，保留已有备份。\n')
        if sys.stdout is not None:print(dump(result),flush=True)
        return
    if a.confirm_index:p.error('--confirm-index requires --index-local')
    if a.setup_workspace and (a.data_dir or a.restore or a.self_test or a.no_browser):
        p.error('--setup-workspace requires an interactive standalone launch')
    if a.restore:
        if not a.data_dir:p.error('--restore requires --data-dir')
        from wj_workspace_setup import checked_path
        target=checked_path(a.data_dir, APP_HOME, fresh=True)
        print(workspace_restore(a.restore,target))
        return
    if a.self_test:
        run_self_test()
        return
    from wj_workspace_setup import wizard, checked_path, existing_identity
    selected=None
    def choose_workspace(initial):
        nonlocal selected
        selected=wizard(APP_HOME,initial=initial)
        return selected['path'] if selected else None
    directory,cfg=select_location(a.data_dir,a.choose_dir or a.setup_workspace,a.no_browser,
                                  chooser=choose_workspace)
    if directory is None:return
    if selected is not None and existing_identity(directory,APP_HOME)['id']!=selected['id']:
        raise ValueError('工作区身份已变化，请重新选择')
    if Path(directory).resolve().is_relative_to(APP_HOME) or APP_HOME.is_relative_to(Path(directory).resolve()):
        raise ValueError('工作区与程序目录必须独立')
    with WorkspaceLock(directory) as workspace_lock:
        if selected is not None and existing_identity(directory,APP_HOME)['id']!=selected['id']:
            raise ValueError('工作区身份已变化，请重新选择')
        store=open_workspace(Store,directory)
        store.startup_recovery=workspace_lock.recovery
        if any(store.startup_recovery.values()) and sys.stderr is not None:
            print('WJ import recovery: '+dump(store.startup_recovery),file=sys.stderr,flush=True)
        if store.upgrade_backup is not None and sys.stdout is not None:
            print('Verified pre-upgrade backup: '+str(store.upgrade_backup),flush=True)
        atomic_write(cfg,dump({'dir':str(store.dir),'id':store.workspace['id']}).encode())
        store.backup_status.attempt(store,'startup',skip_existing=True)
        httpd=WorkspaceServer(a.port,store)
        url=httpd.launch_url
        try:
            if sys.platform=='win32' and not a.browser and not a.no_browser:
                worker=threading.Thread(target=httpd.serve_forever,daemon=True);worker.start()
                try:
                    started,failure_log=start_desktop(url,config_root=cfg.parent)
                    if started:return
                    # Browser fallback stays local; log the desktop error before opening it.
                    import tkinter as tk
                    try:browser_started=webbrowser.open(url)
                    except Exception:browser_started=False
                    r=tk.Tk();r.title('Wang · 本地工作台')
                    tk.Label(r,text=desktop_fallback_text(failure_log,browser_started),
                             padx=24,pady=18,wraplength=540,justify='left').pack()
                    tk.Button(r,text='打开工作台',command=lambda:webbrowser.open(url)).pack(pady=4)
                    tk.Button(r,text='退出',command=r.destroy).pack(pady=8)
                    r.mainloop()
                finally:
                    httpd.shutdown();worker.join(timeout=10)
            else:
                print('Wang '+APP_VERSION+' | '+str(store.dir)+' | '+url,flush=True)
                if not a.no_browser:threading.Timer(.3,lambda:webbrowser.open(url)).start()
                httpd.serve_forever()
        except KeyboardInterrupt:pass
        finally:
            httpd.server_close()
            store.backup_status.attempt(store,'shutdown',raise_failure=True)
if __name__=='__main__':
    try:main()
    except Exception as e:
        report_failure(e,sys.argv[1:],platform=sys.platform,frozen=getattr(sys,"frozen",False),stderr=sys.stderr)
        raise
