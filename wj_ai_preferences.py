"""Workspace-local public search preference; does not authorize private data transfer."""

KEY = 'wj_ai_public_search_enabled'


def get(store):
    with store.connect() as db:
        row = db.execute('SELECT value FROM meta WHERE key=?', (KEY,)).fetchone()
    # Missing consent is not permission; explicit stored choices are unchanged.
    return {'public_search_enabled': row is not None and row[0] == '1'}


def set_preferences(store, data):
    if type(data) is not dict or set(data) != {'public_search_enabled'} or type(data['public_search_enabled']) is not bool:
        raise ValueError('无效的 AI 设置')
    with store.lock, store.connect() as db:
        db.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                   (KEY, '1' if data['public_search_enabled'] else '0'))
    return get(store)


def require_public_search(store):
    if not get(store)['public_search_enabled']:
        raise PermissionError('公开联网检索已关闭')
