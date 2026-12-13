"""Explicit read-only access to the desktop Zotero personal library."""
from wj_zotero_local import LocalZotero

def read_page(request, *, client_factory=LocalZotero):
    if type(request) is not dict or request.get('confirmed') is not True:
        raise PermissionError('请确认本次读取本机 Zotero 文献元数据')
    mode=request.get('mode')
    required={'confirmed','mode','start'}
    if mode=='items':required.update(('collection','server_id'))
    if mode not in ('collections','items') or set(request)!=required:
        raise ValueError('Zotero 读取范围不合法')
    start=request['start']
    if type(start) is not int or not 0<=start<=100000:
        raise ValueError('Zotero 页码不合法')
    if mode=='items':
        from wj_zotero_local import key
        key(request['collection'])
        server_id=request['server_id']
        if server_id is not None and (type(server_id) is not str or not 1<=len(server_id)<=200):
            raise ValueError('Zotero 实例标识不合法')
    try:
        client=client_factory(confirmed=True)
        if mode=='collections':return client.collections(start=start)
        if client.server_id!=server_id:
            raise ValueError('Zotero 实例已改变，请重新读取收藏夹')
        return client.items(collection=request['collection'],start=start)
    except (OSError,TimeoutError) as exc:
        raise ValueError('无法读取本机 Zotero。请先打开 Zotero 并启用本地 API。') from exc
