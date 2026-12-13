"""Unified assistant routing and Zotero metadata projection; no network or writes."""
import hashlib
import json
import re


def route(question, *, snapshot, scope, online=False, public_query=None, prepare=None):
    if type(online) is not bool:
        raise ValueError('explicit online preference required')
    if prepare is None:
        from wj_global_qa import prepare
    if online:
        return prepare(question,mode='technical',network_allowed=True,public_query=public_query)
    result=prepare(question,mode='knowledge',snapshot=snapshot,scope=scope)
    if result['state']=='no-matching-evidence':
        result=prepare(question,mode='general')
        result['notice']='未检索到匹配的知识证据；以下为一般性模型回答，不代表知识库内容。'
    return result


def zotero_metadata_sources(rows, *, library_id, selected_keys, confirmed=False):
    """Stable library ID must come from the host's verified connection, not a title.
    Only selected rows; metadata is not full-text evidence. No automatic grants.
    """
    if confirmed is not True:
        raise PermissionError('Zotero read scope not approved')
    if not isinstance(library_id,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',library_id):
        raise ValueError('invalid library ID')
    if len(rows)>1000: raise ValueError('page exceeds budget')
    result=[]; seen=set()
    for row in rows:
        key=row['key']
        if key not in selected_keys: continue
        if not isinstance(key,str) or not re.fullmatch(r'[A-Z0-9]{8}',key) or key in seen:
            raise ValueError('invalid or duplicate Zotero key')
        seen.add(key)
        data=row['data']
        if data.get('itemType') in ('attachment','note','annotation'): continue
        title=data.get('title')
        if not isinstance(title,str) or not title.strip() or len(title)>280 or '\0' in title: continue
        fields=('title','creators','publicationTitle','date','DOI','ISSN')
        meta={k:data[k] for k in fields if k in data}
        body=json.dumps(meta,sort_keys=True,ensure_ascii=False,allow_nan=False)
        if len(body.encode())>8000: raise ValueError('metadata exceeds budget')
        result.append({'id':'zotero:'+library_id+':'+key,'revision':hashlib.sha256(body.encode()).hexdigest(),
                       'title':'[Zotero 元数据] '+title,'body':'仅元数据，非全文。\n'+body})
    return result
