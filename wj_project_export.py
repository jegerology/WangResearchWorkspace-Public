"""Explicit project paper export, not a workspace backup."""
import csv
import hashlib
import html
import io
import json
import re
import zipfile
from pathlib import Path
from wj_core import asset_path
from wj_note_workbench import word_bytes
from wj_recovery import blank, check_state, project, canonical_digest, LABELS

FIELDS=('materials','method','result','notes','sop')
MAX_BYTES=128*1024*1024

def _json(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,indent=2).encode('utf-8')

def _catalog(c,pid):
    row=c.execute('SELECT payload FROM legacy WHERE id=1').fetchone()
    state=check_state(json.loads(row[0]) if row and row[0] else blank())
    p=next((x for x in project(state,'projects') if x['id']==pid),None)
    if p is None:raise ValueError('项目不存在')
    records=[x for x in project(state,'records') if x.get('project')==pid]
    if len(records)>250:raise ValueError('项目实验超过当前导出上限250条')
    out=[]; metadata_bytes=0; entry_count=0
    for rec in records:
        rid=rec['id']
        files=[json.loads(x[0]) for x in c.execute(
            "SELECT payload FROM experiment_refs WHERE record_id=? AND kind='result' ORDER BY object_id LIMIT 1001",(rid,))]
        events={}
        for raw in c.execute('SELECT e.payload FROM experiment_data_events e WHERE e.record_id=? AND e.revision=(SELECT max(x.revision) FROM experiment_data_events x WHERE x.record_id=e.record_id AND x.item_id=e.item_id) ORDER BY e.item_id LIMIT 1001',(rid,)):
            metadata_bytes+=len(raw[0].encode('utf-8'));entry_count+=1
            if metadata_bytes>8*1024*1024 or entry_count>4000:raise ValueError('项目分析清单超过当前导出上限')
            e=json.loads(raw[0]);events[e['item_id']]=e
        if len(events)>1000 or len(files)>1000:raise ValueError('单实验资料清单超过当前导出上限')
        roles={e['attachment']['file_sha']:e['role'] for e in events.values() if e['kind']=='file'}
        analyses=[e for e in events.values() if e['kind']=='analysis']
        out.append((rec,files,roles,analyses))
    return p,out

def _analysis_history(c,rid,current):
    known={(a['item_id'],a['revision']) for a in current}
    rows=c.execute("""SELECT item_id,revision,substr(json_extract(payload,'$.title'),1,200)
        FROM experiment_data_events WHERE record_id=? AND json_extract(payload,'$.kind')='analysis'
        ORDER BY item_id,revision DESC LIMIT 1001""",(rid,)).fetchall()
    if len(rows)>1000:
        raise ValueError('单实验分析版本超过导出清单上限')
    return [{'id':a,'revision':b,'title':c,'current':(a,b) in known} for a,b,c in rows]

def _sources(c,rid,pid,ids=None):
    sql="""SELECT r.object_id,r.payload FROM experiment_refs r
        JOIN project_articles p ON p.article_id=json_extract(r.payload,'$.article_id')
        WHERE r.record_id=? AND r.kind='mark' AND p.project_id=?
          AND json_extract(r.payload,'$.project_id')=?"""
    params=[rid,pid,pid]
    if ids is not None:
        if not ids:return []
        sql+=' AND r.object_id IN ('+','.join('?' for _ in ids)+')'
        params.extend(sorted(ids))
    out=[]
    for oid,payload in c.execute(sql+' ORDER BY r.object_id LIMIT 201',params):
        row=json.loads(payload)
        if row.get('mark_id')!=oid:raise ValueError('文献批注身份不一致')
        if ids is None:
            out.append({'id':oid,'title':row['title'],'page':row['page'],'revision':row['mark_revision']})
        else:
            names=('article_id','mark_id','mark_revision','title','page','start','end','quote','file_sha','text_hash')
            out.append({k:row[k] for k in names})
    if len(out)>200:raise ValueError('单实验可导出的固定文献批注超过200条')
    return out

def catalog(store,pid):
    with store.lock,store.connect() as c:
        p,rows=_catalog(c,pid)
        histories={r['id']:_analysis_history(c,r['id'],aa) for r,_,_,aa in rows}
        if sum(map(len,histories.values()))>4000:
            raise ValueError('项目分析版本超过导出清单上限')
        source_catalog={};count=0
        for r,_,_,_ in rows:
            source_catalog[r['id']]=_sources(c,r['id'],pid)
            count+=len(source_catalog[r['id']])
            if count>2000:raise ValueError('项目固定文献摘录超过导出清单上限')
        return {'project_id':p['id'],'name':p['title'],'records':[
            {'id':r['id'],'title':r.get('title',''),'date':r.get('date',''),'archived':bool(r.get('_wj_deleted')),
             'files':[{'id':f['file_id'],'title':f['title'],'size':f['size'],'role':roles.get(f['file_sha'],'other')} for f in fs],
             'analyses':histories[r['id']],'sources':source_catalog[r['id']]}
            for r,fs,roles,aa in rows]}

def _ids(v,limit):
    if not isinstance(v,list) or len(v)>limit or any(not isinstance(x,str) or not x for x in v) or len(set(v))!=len(v):
        raise ValueError('选择列表不合法')
    return set(v)

def _pairs(v, versions=False):
    if not isinstance(v,list) or len(v)>1000:raise ValueError('选择超过上限')
    if any(not isinstance(x,list) or len(x) not in ((2,3) if versions else (2,))
           or any(not isinstance(y,str) or not y for y in x[:2])
           or (len(x)==3 and (type(x[2]) is not int or not 1<=x[2]<=2**31-1)) for x in v):
        raise ValueError('选择对象不合法')
    pairs={tuple(x) for x in v}
    if len(pairs)!=len(v):raise ValueError('选择重复')
    return pairs

def _plan(c,req):
    required={'project_id','record_ids','fields','files','analyses'}
    if type(req) is not dict or not required<=set(req) or set(req)-required-{'sources'}:
        raise ValueError('导出选择字段不合法')
    if not isinstance(req['project_id'],str):raise ValueError('项目 ID 不合法')
    records=_ids(req['record_ids'],250);fields=_ids(req['fields'],len(FIELDS))
    files=_pairs(req['files']);analyses=_pairs(req['analyses'],versions=True)
    sources=_pairs(req.get('sources',[]))
    if len(sources)>500:raise ValueError('文献摘录选择超过500条')
    if not records or fields-set(FIELDS) or not (fields or files or analyses or sources):
        raise ValueError('请选择实验及导出内容')
    p,rows=_catalog(c,req['project_id'])
    if records-{r['id'] for r,*_ in rows}:raise ValueError('存在其他项目或不存在的实验')
    chosen=[]; assets={}; seen_files=set();seen_analyses=set();seen_sources=set()
    for r,fs,roles,aa in rows:
        rid=r['id']
        if rid not in records:continue
        record={'id':rid,'title':r.get('title',''),'date':r.get('date',''),'archived':bool(r.get('_wj_deleted')),
                'fields':{k:r.get(k,'') for k in FIELDS if k in fields and k!='sop'}}
        if 'sop' in fields:record['sop']=r.get('linkedSops',[])
        selected_sources=_sources(c,rid,p['id'],{oid for rec,oid in sources if rec==rid})
        if selected_sources:
            record['sources']=selected_sources
            seen_sources.update((rid,source['mark_id']) for source in selected_sources)
        record['analyses']=[]
        latest={a['item_id']:a for a in aa}
        selected_versions=set()
        for pick in sorted(x for x in analyses if x[0]==rid):
            aid=pick[1]
            if aid not in latest:continue
            a=latest[aid]
            if len(pick)==3 and a['revision']!=pick[2]:
                event=c.execute('SELECT payload FROM experiment_data_events WHERE record_id=? AND item_id=? AND revision=?',pick).fetchone()
                if event is None:continue
                a=json.loads(event[0])
                if a['kind']!='analysis' or (a['item_id'],a['revision'])!=(aid,pick[2]):continue
            identity=(aid,a['revision'])
            if identity in selected_versions:raise ValueError('分析版本重复选择')
            selected_versions.add(identity)
            seen_analyses.add(pick);record['analyses'].append(a)
        record['files']=[]
        for f in fs:
            fid=f['file_id']
            if (rid,fid) not in files:continue
            seen_files.add((rid,fid))
            db=c.execute('SELECT id,name,sha,size FROM files WHERE id=?',(fid,)).fetchone()
            if db is None or db['sha']!=f['file_sha'] or db['size']!=f['size']:
                raise ValueError('原件身份不一致')
            sha=db['sha']
            if not re.fullmatch('[0-9a-f]{64}',sha):raise ValueError('原件散列无效')
            suffix=Path(db['name']).suffix.lower()
            if not re.fullmatch(r'\.[a-z0-9]{1,10}',suffix):suffix='.bin'
            key=(sha,suffix)
            if key not in assets:
                stem=re.sub(r'[^\w. -]','_',Path(db['name']).stem,flags=re.UNICODE).strip(' .')[:80] or 'data'
                member='files/'+str(len(assets)+1).zfill(4)+'_'+stem+'_'+sha[:8]+suffix
                assets[key]={'file_id':fid,'name':db['name'],'sha256':sha,'size':db['size'],'member':member}
            member=assets[key]['member']
            record['files'].append({'file_id':fid,'title':f['title'],'role':roles.get(sha,'other'),'member':member,'sha256':sha})
        chosen.append(record)
    if sources!=seen_sources:raise ValueError('所选文献摘录不属于该实验与当前项目')
    if files!=seen_files or analyses!=seen_analyses:raise ValueError('附件或分析不属于所选实验')
    if sum(a['size'] for a in assets.values())>MAX_BYTES:raise ValueError('当前原件导出上限128 MiB，请分批')
    manifest={'format':1,'project':{'id':p['id'],'name':p['title']},'records':chosen,
              'assets':sorted(assets.values(),key=lambda a:a['member']),
              'notice':'分析输入输出为登记关系；未选择的原件仅有引用，不包含其文件。非科研结论核验。'}
    if len(_json(manifest))>16*1024*1024:raise ValueError('导出文本超过当前上限，请分批')
    return manifest

def markdown(m, *, for_word=False):
    escape=lambda value: value if for_word else html.escape(value,quote=False)
    lines=['# '+m['project']['name'],m['notice']]
    for r in m['records']:
        lines.extend(['## '+r['title'], '记录 ID：'+r['id']+' · '+r['date']])
        for k,v in r['fields'].items():lines.extend(['### '+LABELS[k],str(v)])
        for sop in r.get('sop',[]):lines.extend(['### SOP 快照 '+str(sop.get('title','')),str(sop.get('version','')),str(sop.get('text',''))])
        for source in r.get('sources',[]):
            lines.extend(['### 固定文献摘录：'+escape(source['title']),
                          '页码：'+str(source['page'])+'；批注版本：R'+str(source['mark_revision']),
                          '\n'.join(('' if for_word else '> ')+escape(line) for line in source['quote'].splitlines()),
                          '原件 SHA-256：'+source['file_sha']])
        for a in r['analyses']:
            lines.extend(['### 分析：'+a['title']+' · R'+str(a['revision']),'来源：'+a['origin']+'；待核验'])
            for k in ('method','software','parameters','result','conclusion'):lines.extend([k+':',a[k]])
            for k in ('inputs','outputs'):
                for f in a[k]:lines.append(k+'：'+f['title']+' · SHA-256 '+f['file_sha'])
        for f in r['files']:lines.append('附件：'+f['title']+' · '+f['member'])
    return '\n\n'.join(lines)+'\n'

def _word(m):
    return word_bytes({'title':m['project']['name'],'body':markdown(m,for_word=True).split('\n',1)[1]})

def _csv_cell(value):
    text=str(value)
    # Excel can evaluate formula cells even if their CSV fields are quoted.
    # Keep exact original values in the manifest and editable documents.
    return "'"+text if text.startswith(('\t','\r','\n')) or text.lstrip().startswith(('=','+','-','@')) else text

def records_csv(m):
    fields=[k for k in FIELDS if k!='sop' and any(k in r['fields'] for r in m['records'])]
    if not fields:
        raise ValueError('CSV 只导出所选实验正文，请勾选材料、方法、结果或备注')
    out=io.StringIO(newline='')
    writer=csv.writer(out,quoting=csv.QUOTE_ALL)
    writer.writerow(['记录ID','实验名称','日期',*(LABELS[k] for k in fields)])
    for r in m['records']:
        writer.writerow([_csv_cell(x) for x in (r['id'],r['title'],r['date'],*(r['fields'].get(k,'') for k in fields))])
    return out.getvalue().encode('utf-8-sig')

def preview(store,req):
    with store.lock,store.connect() as c:
        m=_plan(c,req)
    return {'digest':canonical_digest(m),'manifest':m,'markdown':markdown(m)}

def write_package(store,request,target):
    if type(request) is not dict or set(request)!={'selection','digest','confirmed','format'} or request['confirmed'] is not True:
        raise PermissionError('请预览并确认导出')
    fmt=request['format']
    if fmt not in ('markdown','word','zip','csv'):raise ValueError('导出格式不合法')
    with store.lock,store.connect() as c:
        m=_plan(c,request['selection'])
        if canonical_digest(m)!=request['digest']:raise ValueError('内容已改变，请重新预览')
        if fmt=='csv':
            if m['assets'] or any(r.get('sop') or r.get('sources') or r['analyses'] for r in m['records']):
                raise ValueError('CSV 不包含原件、SOP 快照、文献摘录或分析记录，请用 ZIP 或取消相应选择')
            target.write_bytes(records_csv(m))
            return
        if fmt in ('markdown','word'):
            if m['assets']:raise ValueError('单文档不包含原件，请选择 ZIP 或取消附件')
            text=markdown(m)
            target.write_bytes(text.encode('utf-8') if fmt=='markdown' else _word(m))
            return
        with zipfile.ZipFile(target,'w',compression=zipfile.ZIP_DEFLATED) as z:
            if any(r['fields'] or r.get('sop') or r.get('sources') or r['analyses'] for r in m['records']):
                text=markdown(m)
                z.writestr('paper_materials.md',text)
                z.writestr('paper_materials.docx',_word(m))
            if any(r['fields'] for r in m['records']):
                z.writestr('experiment_records.csv',records_csv(m))
            z.writestr('manifest.json',_json(m))
            sections=(('methods.md',{'materials','method'},True,False),('results.md',{'result'},False,False),('analyses.md',set(),False,True),('discussion.md',{'notes'},False,False),('sources.md',set(),False,False))
            for filename,keys,sops,analyses in sections:
                selected=[]
                for r in m['records']:
                    part={**r,'fields':{k:v for k,v in r['fields'].items() if k in keys},'sop':r.get('sop',[]) if sops else [],'analyses':r['analyses'] if analyses else [],'files':[],'sources':r.get('sources',[]) if filename=='sources.md' else []}
                    if part['fields'] or part['sop'] or part['analyses'] or part['sources']:selected.append(part)
                if selected:
                    text=markdown({**m,'records':selected})
                    z.writestr(filename,text)
                    z.writestr(filename.replace('.md','.docx'),_word({**m,'records':selected}))
            for a in m['assets']:
                path=asset_path(store.dir,a['sha256'],a['name'])
                if path.resolve()!=path or not path.is_file():raise ValueError('原件路径异常')
                h=hashlib.sha256();size=0
                with path.open('rb') as source,z.open(a['member'],'w') as dest:
                    for block in iter(lambda:source.read(1024*1024),b''):
                        size+=len(block)
                        if size>a['size']:raise ValueError('原件大小已改变')
                        h.update(block);dest.write(block)
                if size!=a['size'] or h.hexdigest()!=a['sha256']:raise ValueError('原件哈希校验失败')
