"""Data-free ELN/SOP/planning recovery from a user-selected local JSON archive."""
from datetime import date, datetime, timedelta
from hashlib import sha256
from html import escape
import json
import math
from uuid import uuid4

from wj_core import export_text
from wj_daily import PRINT_FIELDS, is_new_draft_entry
from wj_math import safe_named
from wj_quant import final_volume_dilution, rcf_forward, calculations as quant_calculations


FIELDS = {
    'records': ('title', 'date', 'number', 'operator', 'project', 'status', 'sample',
                'materials', 'method', 'result', 'notes', 'raw', 'start', 'end'),
    'methodEdits': ('title', 'source', 'version', 'text', 'notes'),
    'researchPlans': ('title', 'project', 'kind', 'priority', 'start', 'end', 'status',
                      'progress', 'hours', 'criteria', 'depends', 'risk', 'evidence'),
    'tasks': ('title', 'date', 'project', 'start', 'end', 'status', 'resource', 'note'),
    'projects': ('name','note'),
    'samples': ('code','name','type','date','location','project','parent','record','inventory_id','note'),
    'inventory': ('name','lot','quantity','location','expiry','note'),
    'researchTemplates': ('title','project','kind','duration','priority','criteria','depends','risk'),
}
LABELS = {
    'title':'标题','date':'日期','number':'记录编号','operator':'记录人','project':'项目',
    'status':'状态','sample':'样品','materials':'材料','method':'方法','result':'结果',
    'notes':'备注','raw':'原始资料关联','source':'方法来源','version':'版本','text':'SOP 正文',
    'kind':'工作类别','priority':'优先级','start':'开始','end':'结束','progress':'进度（%）',
    'hours':'预计工时','criteria':'验收条件','depends':'依赖','risk':'风险','evidence':'证据',
    'resource':'资源','note':'说明','name':'名称','code':'样品编号','type':'样品类型',
    'location':'存放位置','parent':'上游样品','record':'关联实验记录','inventory_id':'关联库存',
    'lot':'批号','quantity':'余量及单位','expiry':'有效期','duration':'预计历时（天）',
}
SEARCH_LABELS={'records':'实验记录','methodEdits':'SOP','researchPlans':'计划','tasks':'日历任务',
               'projects':'项目','samples':'样品档案','inventory':'库存','researchTemplates':'计划模板'}
NAMED_TABLES={'projects','samples','inventory'}
KNOWLEDGE_TARGETS={'records','methodEdits','researchPlans','samples','inventory','projects'}
STATE_JSON_LIMIT = 16 * 1024 * 1024


def blank():
    return dict(schema=8, records=[], tasks=[], methodEdits={}, researchPlans=[])


def canonical_digest(v):
    return sha256(json.dumps(v, sort_keys=True, allow_nan=False, ensure_ascii=True,
                             separators=(',', ':')).encode('ascii')).hexdigest()


def timestamp():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def project(v, kind):
    """Validated read projection. Never expose unrendered state keys in this API."""
    seq=v.get(kind, {} if kind=='methodEdits' else [])
    raw=seq.values() if kind=='methodEdits' else seq
    def row(r):
        result={k:r[k] for k in ('id', *FIELDS[kind], '_wj_deleted', 'updated')
                if k in r}
        if kind=='records':
            refs=r.get('methods',[])
            result['linkedSops']=[{k:m[k] for k in ('id','title','version','text') if k in m}
                                  for m in refs if isinstance(m,dict)] if isinstance(refs,list) else []
        if kind in NAMED_TABLES:
            result['title']=r.get('name','')
        if kind=='projects' and r.get('archived') is True:
            result['_wj_deleted']=True
        if kind in KNOWLEDGE_TARGETS:
            refs=r.get('_wj_knowledge',[])
            result['knowledge']=[{k:m[k] for k in ('id','title','version') if k in m}
                                 for m in refs if isinstance(m,dict)] if isinstance(refs,list) else []
        result['history']=[]
        for i,h in enumerate(r.get('history',[])):
            h=historical(h)
            if isinstance(h,dict):
                result['history'].append({'index':i, 'version':h.get('version',''),
                                          'updated':h.get('updated',h.get('savedAt',''))})
        return result
    return [row(r) for r in raw]


def historical(value):
    if not isinstance(value,dict):return None
    for key in ('snapshot','data','before'):
        if isinstance(value.get(key),dict):
            return value[key]
    return value


def check_state(v):
    if not isinstance(v,dict) or type(v.get('schema')) is not int or v['schema']!=8:
        raise ValueError('只支持 V8 工作状态')
    if len(json.dumps(v,allow_nan=False,ensure_ascii=False).encode('utf-8'))>STATE_JSON_LIMIT:
        raise ValueError('工作记录 JSON 大于 16 MiB；原件未改变')
    for kind in FIELDS:
        seq=v.get(kind, {} if kind=='methodEdits' else [])
        if kind in ('records','tasks') and kind not in v:
            raise ValueError('缺少必要表：'+SEARCH_LABELS[kind])
        if not isinstance(seq,dict if kind=='methodEdits' else list) or len(seq)>10000:
            raise ValueError('无效工作表：'+SEARCH_LABELS[kind])
        pairs=seq.items() if kind=='methodEdits' else ((None,r) for r in seq)
        ids=set()
        for name,r in pairs:
            if not isinstance(r,dict):raise ValueError('记录不是对象')
            i=r.get('id')
            if (not isinstance(i,str) or not i or len(i)>250 or i in ids or
                (name is not None and name!=i)):
                raise ValueError('有无效或重复的记录 ID')
            if 'history' in r and not isinstance(r['history'],list):
                raise ValueError('版本记录格式错误')
            ids.add(i)
    return v


def migrate(v):
    """Return a normalized copy without reading the old HTML or browser storage."""
    if not isinstance(v,dict) or type(v.get('schema')) is not int:
        raise ValueError('请选择 V7/V8 JSON 文件，不能导入 HTML')
    if v['schema']==8:
        return check_state(v)
    if v['schema']!=7 or not isinstance(v.get('records'),list):
        raise ValueError('不支持此旧版 JSON')
    current=blank()
    current['wj_private_v7_original']=v  # preserved in local SQLite/full backups only
    for k in FIELDS.keys()-{'records'}:
        if k in v:current[k]=v[k]
    for i,r in enumerate(v['records']):
        if not isinstance(r,dict):raise ValueError('旧记录不是对象')
        r=dict(r)
        if not r.get('id'):
            r['id']='V7-'+canonical_digest([i,r])[:24]
        if not r.get('title'):r['title']='旧记录'
        if not r.get('number'):
            r['number']='LEGACY-'+str(i+1).zfill(5) # do not invent dates
        current['records'].append(r)
    return check_state(current)


def safe_values(kind, values):
    if not isinstance(values,dict) or not set(values).issubset(FIELDS[kind]):
        raise ValueError('不支持的编辑字段')
    out={}
    for key,val in values.items():
        if not isinstance(val,str) or len(val)>100000:
            raise ValueError('只允许有限长度的文本字段')
        if key in ('title','name') and not val.strip():raise ValueError('标题不能为空')
        out[key]=val
    return out


def valid_date(s):
    try:return isinstance(s,str) and date.fromisoformat(s).isoformat()==s
    except ValueError:return False


def check_edited(kind, r):
    title=r.get('name' if kind in NAMED_TABLES else 'title')
    if not isinstance(title,str) or not title.strip():
        raise ValueError('标题不能为空')
    if kind in ('records','tasks') and not valid_date(r.get('date')):
        raise ValueError('需要明确有效的日期')
    if kind in ('records','tasks') and (r.get('start') or r.get('end')):
        from datetime import time
        a,b=r.get('start',''),r.get('end','')
        try:
            for value in (a,b):
                if value and (len(value)!=5 or time.fromisoformat(value).strftime('%H:%M')!=value):
                    raise ValueError
        except (TypeError,ValueError):
            raise ValueError('时间应为 HH:MM') from None
        if a and b and a>=b:raise ValueError('结束时间应晚于开始时间')
    if kind=='samples' and (not valid_date(r.get('date')) or not isinstance(r.get('code'),str) or not r['code'].strip()):
        raise ValueError('样品编号和有效日期必填')
    if kind=='inventory' and r.get('expiry') not in ('',None) and not valid_date(r['expiry']):
        raise ValueError('库存有效期日期无效')
    if kind=='researchTemplates':duration_days(r.get('duration'))
    if kind=='researchPlans':
        begin,end=r.get('start'),r.get('end')
        if not valid_date(begin) or not valid_date(end) or begin>end:
            raise ValueError('需要有效且不颠倒的起止日期')
        for k in ('hours','progress'):
            if r.get(k,'') not in ('',None):
                v=float(r[k])
                if not math.isfinite(v) or v<0 or (k=='progress' and v>100):
                    raise ValueError('进度应为 0–100，工时应非负')


def duration_days(value):
    if not isinstance(value,str) or not value.isdecimal() or len(value)>4 or not 1<=int(value)<=3650:
        raise ValueError('模板历时需为 1–3650 天的整数')
    return int(value)


def active_row(state,kind,ident):
    seq=state.get(kind,{} if kind=='methodEdits' else [])
    seq=seq.values() if isinstance(seq,dict) else seq
    return next((r for r in seq if r['id']==ident and not r.get('_wj_deleted') and
                 not (kind=='projects' and r.get('archived') is True)),None)


def validate_links(s,k,r,edited):
    if 'project' in FIELDS[k] and 'project' in edited and r.get('project') and not active_row(s,'projects',r['project']):
        raise ValueError('未找到此活动项目')
    if k!='samples':return
    sample_code=r['code'].strip().casefold()
    if any(x['id']!=r['id'] and isinstance(x.get('code'),str) and
           x['code'].strip().casefold()==sample_code and not x.get('_wj_deleted') for x in s.get(k,[])):
        raise ValueError('样品编号重复')
    for field,table in [('record','records'),('inventory_id','inventory')]:
        if field in edited and r.get(field) and not active_row(s,table,r[field]):
            raise ValueError('未找到此活动关联')
    if 'parent' in edited:
        refs={x['id']:x for x in s.get(k,[])}
        s_id=r.get('parent')
        if s_id and not active_row(s,k,s_id):raise ValueError('上游样品不存在或已归档')
        seen={r['id']}
        while isinstance(s_id,str) and s_id:
            if s_id in seen:raise ValueError('样品谱系不能成环')
            seen.add(s_id)
            s_id=refs.get(s_id,{}).get('parent')


def materialize_template(s, data):
    sid=data.get('id')
    begin=data.get('date')
    if not isinstance(sid,str) or not valid_date(begin) or data.get('confirm') is not True:
        raise ValueError('请确认模板和起始日期')
    template=active_row(s,'researchTemplates',sid)
    if not template:raise ValueError('模板不存在或已归档')
    duration=duration_days(template.get('duration'))
    try:end=(date.fromisoformat(begin)+timedelta(days=duration-1)).isoformat()
    except OverflowError:raise ValueError('计划日期超出范围') from None
    if template.get('project') and not active_row(s,'projects',template['project']):
        raise ValueError('模板原项目不可用，请先编辑模板')
    copy={k:v for k,v in template.items() if k in FIELDS['researchPlans']}
    row=dict(copy,id='WJ-'+uuid4().hex,start=begin,end=end,status='未开始',progress='0',
             _wj_template=sid,history=[],updated=timestamp())
    check_edited('researchPlans',row)
    s.setdefault('researchPlans',[]).append(row)


def scoped(state, selections):
    if not isinstance(selections,list) or not 0<len(selections)<=200:
        raise ValueError('请明确选择 1–200 条记录')
    chunks=[]
    found=set()
    table_index={}
    for v in selections:
        if not isinstance(v,dict) or set(v)!={'kind','id','fields'}:
            raise ValueError('选择格式无效')
        k,i,fields=v['kind'],v['id'],v['fields']
        if not isinstance(i,str) or not isinstance(k,str) or k not in FIELDS or (k,i) in found:
            raise ValueError('存在不支持或重复的选择')
        if (not isinstance(fields,list) or not fields or
            any(not isinstance(f,str) or f not in FIELDS[k] for f in fields)
            or len(fields)!=len(set(fields))):
            raise ValueError('逐条选择要分享的字段')
        if k not in table_index:
            items=state.get(k,{} if k=='methodEdits' else [])
            rows=items.values() if isinstance(items,dict) else items
            table_index[k]={r['id']:r for r in rows if not r.get('_wj_deleted')}
        r=table_index[k].get(i)
        if r is None:raise ValueError('所选记录不存在或已归档')
        found.add((k,i))
        chunks.append({'kind':SEARCH_LABELS[k], 'fields':[(LABELS[f],r.get(f,'')) for f in fields]})
    return chunks


def share_html(chunks):
    """Static output model: no markup passthrough, URLs, code, attachments or private metadata."""
    out=['<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8">',
         '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">',
         '<title>Wang · 选择性导出</title><style>',
         'body{max-width:54rem;margin:2rem auto;padding:0 1rem;font:1rem system-ui}',
         'article{border-top:1px solid #ddd;margin:1.5rem 0}dt{font-weight:bold}',
         'dd{margin:0 0 1rem;white-space:pre-wrap;overflow-wrap:anywhere}</style></head>',
         '<body><h1>Wang · 选择性导出</h1>']
    for chunk in chunks:
        out+=['<article><h2>'+escape(chunk['kind'])+'</h2><dl>']
        for label,value in chunk['fields']:
            if not isinstance(value,(str,int,float,bool)) and value is not None:
                raise ValueError('旧字段为复合对象；请编辑为可分享的文本版本')
            out+=['<dt>'+escape(label)+'</dt><dd>'+escape('' if value is None else str(value))+'</dd>']
        out+=['</dl></article>']
    return '\n'.join(out+['</body></html>'])


def public_read(state, rev):
    return dict(rev=rev, tables={k:project(state,k) for k in FIELDS},
                fields=FIELDS, labels=LABELS, collections=SEARCH_LABELS)


def perform(store, data, conflict):
    if not isinstance(data,dict):raise ValueError('请求格式错误')
    action=data.get('action')
    rev=data.get('rev')
    if type(rev) is not int:raise ValueError('需要工作区版本')
    with store.lock:
        cur=store.legacy()
        if rev!=cur['rev']:raise conflict('工作区版本已变化；请重新载入，未覆盖数据')
        s=check_state(blank() if cur['data'] is None else cur['data'])
        if action=='backup_json':
            return {'data':s}
        if action in ('import_preview','import_apply'):
            candidate=migrate(data.get('source'))
            fingerprint=canonical_digest(candidate)
            if action=='import_preview':
                return dict(digest=fingerprint, counts={k:len(project(candidate,k)) for k in FIELDS}, rev=rev)
            if data.get('digest')!=fingerprint or data.get('confirm') is not True:
                raise ValueError('导入尚未确认或与预览不同')
            path=store.dir/'backups'/('Before_import_'+uuid4().hex+'.zip')
            store.backup(path)
            value=store.write_legacy({'rev':rev,'data':candidate})
            return {**public_read(candidate,value['rev']), 'backup':'backups/'+path.name}
        if action in ('record_export_preview','record_export_txt'):
            fields=data.get('fields')
            if (not isinstance(fields,list) or not fields or
                any(not isinstance(f,str) or f not in PRINT_FIELDS for f in fields) or len(fields)!=len(set(fields))):
                raise ValueError('仅允许选择标题、日期、材料、方法、结果、备注')
            entry=data.get('id')
            if not isinstance(entry,str):raise ValueError('无效的实验记录 ID')
            chunks=scoped(s,[{'kind':'records','id':entry,'fields':fields}])
            rows=chunks[0]['fields']
            if any(not isinstance(v,str) and v is not None for _,v in rows):
                raise ValueError('请先将旧版内容整理为文本')
            digest=canonical_digest(chunks)
            text='\n\n'.join(label+'\n'+(value or '') for label,value in rows)+'\n'
            if action=='record_export_preview':
                return {'fields':rows,'digest':digest,'text':text}
            if data.get('digest')!=digest or data.get('confirm') is not True:
                raise ValueError('导出前请重新预览并确认')
            return {**export_text(store.dir,{'name':'实验记录_精选.txt','text':text}),'text':text}
        if action in ('export_preview','export_save'):
            chunks=scoped(s,data.get('selection'))
            digest=canonical_digest(chunks)
            html=share_html(chunks)
            if action=='export_preview':
                return dict(html=html,digest=digest)
            if digest!=data.get('digest') or data.get('confirm') is not True:
                raise ValueError('导出尚未确认或选择已变化')
            return export_text(store.dir,{'name':'selected.html','text':html})
        if action=='add_plan_calendar':
            ident=data.get('id')
            row=active_row(s,'researchPlans',ident) if isinstance(ident,str) else None
            if data.get('confirm') is not True or not row or not valid_date(row.get('start')):
                raise ValueError('需要有效计划与明确确认')
            validate_links(s,'tasks',row,{'project'})
            tasks=s.setdefault('tasks',[])
            if any(t.get('planId')==ident and not t.get('_wj_deleted') for t in tasks):
                raise ValueError('此计划已有日历任务')
            tasks.append(dict(id='WJ-'+uuid4().hex,title=row['title'],date=row['start'],
                              project=row.get('project',''),note='来自计划；不是实验记录',
                              planId=ident,history=[],updated=timestamp()))
            value=store.write_legacy({'rev':rev,'data':check_state(s)})
            return public_read(s,value['rev'])
        if action=='apply_template':
            materialize_template(s,data)
            value=store.write_legacy({'rev':rev,'data':check_state(s)})
            return public_read(s,value['rev'])
        if action not in ('save','archive','restore_version','unarchive'):
            raise ValueError('不支持的操作')
        k=data.get('kind');i=data.get('id')
        if not isinstance(k,str) or k not in FIELDS or not isinstance(i,str):
            raise ValueError('记录类型或 ID 无效')
        seq=s.setdefault(k,{} if k=='methodEdits' else [])
        rows=seq.values() if isinstance(seq,dict) else seq
        old=next((r for r in rows if r['id']==i),None)
        if old is None and (i or action!='save'):raise ValueError('未找到此记录')
        r=dict(old or {'id':'WJ-'+uuid4().hex})
        history=list(r.get('history',[]))
        if old is not None:
            history.append({key:val for key,val in r.items() if key!='history'})
        if action=='restore_version':
            pos=data.get('index')
            if type(pos) is not int or not 0<=pos<len(history)-1 or not isinstance(history[pos],dict):
                raise ValueError('版本不存在')
            h=historical(history[pos])
            restored={key:val for key,val in h.items() if key in FIELDS[k]}
            if not restored:raise ValueError('旧快照没有可恢复字段')
            r.update(restored)
        elif action in ('archive','unarchive'):
            r['_wj_deleted']=action=='archive'
            if k=='projects':r['archived']=r['_wj_deleted']
        else:
            edits=safe_values(k,data.get('values'))
            r.update(edits)
            check_edited(k,r)
            validate_links(s,k,r,{key for key,val in edits.items() if old is None or old.get(key)!=val})
            if k in KNOWLEDGE_TARGETS and 'knowledge_ids' in data:
                ids=data['knowledge_ids']
                if (not isinstance(ids,list) or len(ids)>30 or any(not isinstance(i,str) for i in ids)
                    or len(ids)!=len(set(ids))):
                    raise ValueError('知识条目关联格式无效')
                existing=r.get('_wj_knowledge',[])
                existing=existing if isinstance(existing,list) else []
                pins={x.get('id'):x for x in existing if isinstance(x,dict) and isinstance(x.get('id'),str)}
                for ident in ids:
                    if ident not in pins:
                        note=store.get_note(ident)
                        if not note:raise ValueError('未找到该本地知识条目')
                        pins[ident]={key:note[key] for key in ('id','title','version') if key in note}
                r['_wj_knowledge']=[pins[i] for i in ids]
            if k=='records':
                linked=data.get('linked_sops',[])
                if (not isinstance(linked,list) or len(linked)>30 or any(not isinstance(sid,str) for sid in linked)
                    or len(linked)!=len(set(linked))):
                    raise ValueError('SOP 关联格式错误')
                source=s.get('methodEdits',{})
                prior=r.get('methods',[])
                if linked and not isinstance(prior,list):raise ValueError('旧关联格式异常')
                if linked:
                    prior=list(prior)
                    for sid in linked:
                        m=source.get(sid)
                        if not m or m.get('_wj_deleted'):raise ValueError('SOP 不存在或已归档')
                        if not any(isinstance(x,dict) and x.get('id')==sid for x in prior):
                            prior.append({key:m[key] for key in ('id',*FIELDS['methodEdits']) if key in m})
                    r['methods']=prior
                if old is None and not r.get('number'):
                    r['number']='ELN-'+r['date'][:4]+'-'+r['id'][3:13].upper()
        r['history']=history
        r['updated']=timestamp()
        if isinstance(seq,dict):
            seq[r['id']]=r
        elif old is None:seq.append(r)
        else:seq[seq.index(old)]=r
        draft=data.get('authored_draft')
        if draft is not None:
            if action!='save' or not isinstance(draft,dict) or draft.get('kind')!=k:
                raise ValueError('正式保存与草稿目标不一致')
            entry=draft.get('entry')
            if i:
                matches=entry==i
            else:
                matches=is_new_draft_entry(entry) and not any(x['id']==entry for x in rows)
            if not matches:
                raise ValueError('正式保存与草稿目标不一致')
        value=store.write_legacy({'rev':rev,'data':check_state(s)},authored_draft=draft)
        return public_read(s,value['rev'])


def calculator(kind, values):
    """Named local formulas only; no eval, links, templates or network."""
    if not isinstance(kind,str) or not isinstance(values,dict):raise ValueError('参数格式错误')
    def number(k, positive=False, integer=False):
        value=values.get(k)
        if isinstance(value,bool) or not isinstance(value,(str,float,int)):
            raise ValueError('缺少或无法读取数值')
        try: n=float(value)
        except (OverflowError,ValueError):raise ValueError('输入超出范围或无效') from None
        if not math.isfinite(n) or (positive and n<=0) or (integer and not n.is_integer()):
            raise ValueError('输入范围不正确')
        return n
    if kind=='dilution':
        return final_volume_dilution(values.get('c1'), values.get('c2'), values.get('v2'))
    if kind=='rcf':
        return rcf_forward(values.get('rpm'), values.get('radius'))
    if kind=='memory':
        ram,cpus,percent=number('ram',True),number('cpus',True,True),number('percent',True)
        if percent>100:raise ValueError('百分比不能超过 100')
        v=ram*(percent/100)/cpus*1024
        if not math.isfinite(v):raise ValueError('结果超出表示范围')
        return {'每进程预算估计（MiB）':math.floor(v)}
    if kind=='energy':
        factors={'Hartree':1.,'eV':27.211386245988,'kJ/mol':2625.499638,'kcal/mol':627.509474}
        unit=values.get('unit')
        if not isinstance(unit,str) or unit not in factors:raise ValueError('未知能量单位')
        value=number('value')/factors[unit]
        out={k:value*x for k,x in factors.items()}
        if any(not math.isfinite(v) for v in out.values()):raise ValueError('结果超出表示范围')
        return out
    if kind=='xvg':
        raw=values.get('text')
        if not isinstance(raw,str) or len(raw)>4*1024*1024:raise ValueError('超出文本限额')
        rows=[]
        for i,line in enumerate(raw.splitlines(),1):
            line=line.strip()
            if not line or line[0] in '#@':continue
            parts=line.split()
            if len(parts)!=2:raise ValueError('第'+str(i)+'行要求有效两列；不支持多数据集')
            try:p=[float(x) for x in parts]
            except ValueError:raise ValueError('第'+str(i)+'行包含非数值') from None
            if not all(math.isfinite(x) for x in p):raise ValueError('无效非有限值')
            rows.append(p)
            if len(rows)>200000:raise ValueError('超出 20 万行')
        if len(rows)<2:raise ValueError('至少需要两行')
        if any(b[0]<=a[0] for a,b in zip(rows,rows[1:])):raise ValueError('X 列必须严格递增')
        ys=[r[1] for r in rows]
        return {'行数':len(rows),'X 起点':rows[0][0],'X 终点':rows[-1][0],'Y 最小值':min(ys),
                'Y 最大值':max(ys),'plot':rows}
    quant=quant_calculations(kind,values)
    if quant is not None:return quant
    out=safe_named(kind,values)
    if out is not None:
        if any(not math.isfinite(x) for x in out.values()):raise ValueError('结果超出可表示范围')
        return out
    raise ValueError('未知计算入口')
