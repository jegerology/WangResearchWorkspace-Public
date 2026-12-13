"""Local verified learning-bundle import, never a workspace restore."""
import hashlib
import json
import re
import sqlite3
import stat
import tempfile
import unicodedata
import zipfile
from pathlib import Path, PurePosixPath
from wj_archive_policy import ensure_space

MAX_PACKAGE=128*1024*1024
MAX_EXPANDED=128*1024*1024
MAX_TEXT=2*1024*1024
MAX_MEMBER=64*1024*1024
MAX_FILES=96
HASH=re.compile(r'[0-9a-f]{64}')
RESERVED={'con','prn','aux','nul',*(p+str(i) for p in ('com','lpt') for i in range(1,10))}
IMAGE_EXT={'.png','.jpg','.jpeg','.webp'}

def _unique(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('资料清单包含重复字段')
        result[key]=value
    return result

def _name(name):
    if type(name) is not str or not name or len(name)>240:
        raise ValueError('资料包路径无效')
    parts=name.split('/')
    if len(parts)>2 or (len(parts)==2 and parts[0]!='images'):
        raise ValueError('仅支持顶层文档和 images 图片目录')
    for part in parts:
        if (not part or len(part)>180 or part in ('.','..') or part!=part.strip(' .') or
                any(ord(c)<32 or c in '\\:*?"<>|' for c in part) or
                part.split('.')[0].casefold() in RESERVED or
                unicodedata.normalize('NFC',part)!=part):
            raise ValueError('资料包包含不安全的路径')
    ext=PurePosixPath(name).suffix.lower()
    if len(parts)==2 and ext not in IMAGE_EXT:raise ValueError('图片格式不受支持')
    if len(parts)==1 and ext not in {'.docx','.md','.txt','.json'}:
        raise ValueError('资料包含不支持的文件类型')
    if ext=='.json' and name!='manifest.json':raise ValueError('仅接受指定资料清单')
    return name

def _digest(z,info,limit,collect=False):
    if info.file_size<=0 or info.file_size>limit:raise ValueError('资料成员大小超过处理预算')
    h=hashlib.sha256();n=0;chunks=[];prefix=b''
    with z.open(info) as source:
        for chunk in iter(lambda:source.read(1024*1024),b''):
            n+=len(chunk)
            if n>info.file_size or n>limit:raise ValueError('实际解压长度超过预算')
            if len(prefix)<12:prefix=(prefix+chunk)[:12]
            h.update(chunk)
            if collect:chunks.append(chunk)
    if n!=info.file_size:raise ValueError('实际解压长度与清单不符')
    return h.hexdigest(),b''.join(chunks) if collect else prefix

def inspect(z):
    """Verify every member and return metadata and editable Markdown; no extraction."""
    infos=z.infolist()
    if not 2<=len(infos)<=MAX_FILES+1:raise ValueError('资料包文件数量超过处理预算')
    if sum(x.file_size for x in infos)>MAX_EXPANDED:raise ValueError('资料包解压体积超限')
    members={};seen=set()
    for info in infos:
        name=_name(info.orig_filename)
        key=name.casefold()
        mode=(info.external_attr>>16)&0o170000
        if (key in seen or info.is_dir() or mode not in (0,stat.S_IFREG) or
                info.flag_bits&1 or info.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED)):
            raise ValueError('资料包包含重复、不安全或不支持的 ZIP 成员')
        seen.add(key);members[name]=info
    if 'manifest.json' not in members:raise ValueError('缺少资料包校验清单')
    _,raw=_digest(z,members.pop('manifest.json'),256*1024,True)
    manifest=json.loads(raw.decode('utf-8'),object_pairs_hook=_unique)
    if (type(manifest) is not dict or manifest.get('type')!='wj-learning-staging-bundle' or
            manifest.get('native_wj_backup') is not False):
        raise ValueError('不是受支持的学习资料包；不能用此接口恢复工作区')
    files=manifest.get('files')
    if type(files) is not dict or files.keys()!=members.keys():
        raise ValueError('资料清单与实际成员不一致')
    for value in files.values():
        if type(value) is not str or not HASH.fullmatch(value):raise ValueError('资料哈希无效')
    for key in ('title','category'):
        value=manifest.get(key)
        if type(value) is not str or not value.strip() or len(value)>240 or any(ord(c)<32 for c in value):
            raise ValueError('资料标题或分类不合法')
    markdown=[name for name in members if name.lower().endswith('.md')]
    docs=[name for name in members if name.lower().endswith('.docx')]
    if len(markdown)!=1 or len(docs)!=1 or manifest.get('source_sha256')!=files[docs[0]]:
        raise ValueError('资料包须包含一个 Markdown、一个原始 DOCX 和对应原件哈希')
    body=None;rows={}
    for name,info in members.items():
        ext=PurePosixPath(name).suffix.lower()
        digest,data=_digest(z,info,MAX_TEXT if ext in ('.md','.txt') else MAX_MEMBER,ext=='.md')
        if digest!=files[name]:raise ValueError('资料文件 SHA-256 校验失败')
        if ext=='.png' and not data.startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError('PNG 文件头无效')
        if ext in ('.jpg','.jpeg') and not data.startswith(b'\xff\xd8'):raise ValueError('JPEG 文件头无效')
        if ext=='.webp' and not (data[:4]==b'RIFF' and data[8:12]==b'WEBP'):raise ValueError('WebP 文件头无效')
        if ext=='.docx' and not data.startswith(b'PK\x03\x04'):raise ValueError('DOCX 文件头无效')
        if ext=='.md':
            body=data.decode('utf-8')
            if '\0' in body:raise ValueError('Markdown 包含空字符')
        rows[name]={'sha256':digest,'size':info.file_size}
    # The supported inline image form is a standalone Markdown image line with a
    # literal local images/ path. Other Markdown is inert text at the host boundary.
    refs=[]
    for line in body.splitlines():
        if not line.lstrip().startswith('!['):continue
        match=re.fullmatch(r'\s*!\[[^\]\r\n]*\]\((images/[^()\r\n]+)\)\s*',line)
        if not match or match[1] not in rows or PurePosixPath(match[1]).suffix.lower() not in IMAGE_EXT:
            raise ValueError('资料包包含未支持或缺失的图片引用')
        refs.append(match[1])
    return {'title':manifest['title'],'category':manifest['category'],
            'source':docs[0],'markdown':markdown[0],'files':rows,
            'image_references':refs},body

def _key(note_id):
    return 'wj_learning_bundle_v1:'+note_id

def mapping(store,note_id):
    if type(note_id) is not str or not 1<=len(note_id)<=250 or any(ord(c)<32 for c in note_id):
        raise ValueError('资料笔记标识无效')
    with store.connect() as c:
        c.execute('BEGIN')
        row=c.execute('SELECT value FROM meta WHERE key=?',(_key(note_id),)).fetchone()
        if not row:return {'bundle':None}
        note_row=c.execute('SELECT payload FROM notes WHERE id=?',(note_id,)).fetchone()
        if note_row is None:raise ValueError('资料笔记不存在')
        note=json.loads(note_row[0]);data=json.loads(row[0])
        # Use one read snapshot; removed attachments must not be resurrected.
        allowed=set(note.get('attachments',[]))|{note.get('file_id','')}
        return {'bundle':{**data,'files':{k:v for k,v in data['files'].items() if v['id'] in allowed}}}

def receive(store,stream,size,*,mode,expected='',conflict):
    if mode not in ('preview','import'):raise PermissionError('请选择预检或明确确认导入')
    if type(size) is not int or not 0<size<=MAX_PACKAGE:raise ValueError('资料整包处理预算为128 MiB；原件可单独存档')
    if mode=='import' and (type(expected) is not str or not HASH.fullmatch(expected)):
        raise ValueError('请先预检并确认资料包哈希')
    ensure_space(store.dir,size)
    with tempfile.TemporaryDirectory(dir=store.dir,prefix='.wj-learning-') as tmp:
        path=Path(tmp)/'bundle.zip'
        h=hashlib.sha256();remaining=size
        with path.open('xb') as target:
            while remaining:
                chunk=stream.read(min(remaining,1024*1024))
                if not chunk or len(chunk)>remaining:raise ValueError('资料包上传长度不一致')
                ensure_space(store.dir,remaining)
                target.write(chunk);h.update(chunk);remaining-=len(chunk)
        digest=h.hexdigest()
        if mode=='import' and digest!=expected:raise ValueError('资料包在确认后已变化，请重新预检')
        try:
            with zipfile.ZipFile(path) as z:
                plan,body=inspect(z)
                preview={**plan,'bundle_sha256':digest,'processing_budget_bytes':MAX_PACKAGE}
                if mode=='preview':return {'state':'preview',**preview}
                note_id='U-'+digest[:32]
                def existing():
                    note=store.get_note(note_id)
                    if not note:return None
                    prior=mapping(store,note_id)['bundle']
                    if not prior or prior['bundle_sha256']!=digest:raise conflict('资料笔记身份冲突；未覆盖')
                    return {'state':'already_imported','note_id':note_id,'version':note['version']}
                with store.lock:
                    prior=existing()
                    if prior:return prior
                catalog={}
                # No Store lock while streaming imports: import_lock -> Store.lock.
                # Each registered object is recoverable if a later step fails.
                try:
                    with path.open('rb') as raw:
                        original=store.import_file('learning-'+digest+'.zip',raw,size,index_text=False)
                    actual=store.file_row(original['id'])
                    if actual is None or actual['sha']!=digest or actual['size']!=size:
                        raise ValueError('原始资料包身份不一致')
                    catalog['bundle.zip']={'id':original['id'],'sha256':digest,'size':size}
                    for name,row in plan['files'].items():
                        with z.open(name) as raw:
                            item=store.import_file(PurePosixPath(name).name,raw,row['size'],index_text=False)
                        actual=store.file_row(item['id'])
                        if actual is None or actual['sha']!=row['sha256'] or actual['size']!=row['size']:
                            raise ValueError('已登记原件身份不一致')
                        catalog[name]={'id':item['id'],**row}
                    meta={'bundle_sha256':digest,'files':catalog,'image_references':plan['image_references'],
                          'source':plan['source'],'markdown':plan['markdown']}
                    note={'id':note_id,'version':0,'title':plan['title'],'category':plan['category'],
                          'kind':'专业知识','status':'学习资料 · 待核验','body':body,
                          'source':'学习资料包 SHA-256：'+digest,'file_id':catalog[plan['source']]['id'],
                          'attachments':list(dict.fromkeys(x['id'] for x in catalog.values()))}
                    with store.lock:
                        prior=existing()
                        if prior:return prior
                        saved=store.save_note(note,learning_bundle=meta)
                    return {'state':'imported','note_id':note_id,'version':saved['version'],'bundle_sha256':digest}
                except (ValueError,OSError,sqlite3.Error) as exc:
                    return {'state':'import_incomplete','bundle_sha256':digest,'catalog':catalog,
                            'message':'知识条目未完成；已登记原件保留，可重试。'+str(exc)}
        except (zipfile.BadZipFile,UnicodeError,RuntimeError,OverflowError,NotImplementedError) as exc:
            raise ValueError('资料包损坏或无法读取') from exc
