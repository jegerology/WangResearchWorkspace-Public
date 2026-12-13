"""Read-only, bounded calendar context; existing tasks remain the single source."""
from datetime import date
from wj_recovery import blank, check_state, project, canonical_digest

MAX_ROWS=200

def snapshot(store, start, end, scope, project_id=''):
    try:
        a,b=date.fromisoformat(start),date.fromisoformat(end)
        if a.isoformat()!=start or b.isoformat()!=end or not 0<=(b-a).days<=30:raise ValueError
    except (ValueError,TypeError):
        raise ValueError('日期范围须为有效的连续1至31天') from None
    if scope not in ('all','project','unassigned') or not isinstance(project_id,str):
        raise ValueError('无效日程范围')
    if (scope=='project')!=bool(project_id):
        raise ValueError('请明确选择项目范围')
    with store.lock:
        cur=store.legacy()
        state=check_state(cur['data'] if cur['data'] is not None else blank())
        projects={p['id']:p['title'] for p in project(state,'projects') if not p.get('_wj_deleted')}
        if project_id and project_id not in projects:raise ValueError('项目不存在或已归档')
        rows=[]
        for task in project(state,'tasks'):
            if task.get('_wj_deleted'):continue
            day=task.get('date','')
            if not isinstance(day,str) or not start<=day<=end:continue
            p=task.get('project') or ''
            if scope=='project' and p!=project_id or scope=='unassigned' and p:continue
            row={k:task.get(k,'') for k in ('id','title','date','start','end','status')}
            if any(not isinstance(v,str) for v in row.values()):raise ValueError('请先整理旧版日程字段')
            row.update(project_id=p,project_name=projects.get(p,'旧项目' if p else '未分配项目'))
            rows.append(row)
            if len(rows)>MAX_ROWS:raise ValueError('日程超过200条，请缩小日期范围')
        rows.sort(key=lambda t:(t['date'],t['start'] or '99:99',t['title'],t['id']))
        result={'start':start,'end':end,'scope':scope,'project_id':project_id,'items':rows,'rev':cur['rev']}
        return {**result,'digest':canonical_digest(result)}


def history(store, *, scope='all', project_id='', query='', start='', end='', offset=0):
    """Search saved task snapshots, including completed and archived entries.

    Scope is evaluated separately for every revision, not the current project.
    Historical rows are read-only. Dates are scheduled dates, not completion times.
    """
    from wj_recovery import historical, valid_date, FIELDS
    if scope not in ('all','project','unassigned') or not isinstance(project_id,str) or (scope=='project')!=bool(project_id):
        raise ValueError('无效历史范围')
    if not isinstance(query,str) or len(query)>200 or '\0' in query:
        raise ValueError('搜索词无效')
    if any(x and not valid_date(x) for x in (start,end)) or (start and end and start>end):
        raise ValueError('历史日期范围无效')
    if type(offset) is not int or offset<0:
        raise ValueError('分页无效')
    needle=query.strip().casefold()
    with store.lock:
        cur=store.legacy()
        state=check_state(cur['data'] if cur['data'] is not None else blank())
        projects={p['id']:p['title'] for p in project(state,'projects')}
        if project_id and project_id not in projects:
            raise ValueError('项目不存在')
        matches=[]
        for task in state['tasks']:
            snapshots=[(i,historical(h)) for i,h in enumerate(task.get('history',[]))]
            snapshots.append((None,task))
            for index,value in snapshots:
                if not isinstance(value,dict):continue
                p=value.get('project') or ''
                if scope=='project' and p!=project_id or scope=='unassigned' and p:continue
                day=value.get('date','')
                if not isinstance(day,str) or (start and day<start) or (end and day>end):continue
                fields={k:value.get(k,'') for k in FIELDS['tasks']}
                if any(not isinstance(v,str) for v in fields.values()):
                    raise ValueError('旧版历史字段需整理；原数据未改动')
                if needle and not any(needle in v.casefold() for v in fields.values()):continue
                matches.append({'id':task['id'],'revision_index':index,'current':index is None,
                    'archived':bool(value.get('_wj_deleted')),'saved_at':str(value.get('updated',value.get('savedAt',''))),
                    'project_name':projects.get(p,'旧项目' if p else '未分配项目'),**fields})
        matches.sort(key=lambda t:(t['date'],t['saved_at'],t['id'],t['revision_index'] is None,t['revision_index'] or 0),reverse=True)
        return {'items':matches[offset:offset+40],'total':len(matches),'offset':offset,'rev':cur['rev']}
