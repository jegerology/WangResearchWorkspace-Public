"""Workspace-local presentation preferences, independent of records and permissions."""
import json
import re

SCOPES = ('desk', 'research', 'home')
BASE_VIEWS = {'all', 'research', 'schedule', 'personal'}
CARDS = {'project', 'agenda', 'recent', 'today', 'tools', 'topics', 'ai', 'personalNote'}


def key(scope):
    if type(scope) is not str or scope not in SCOPES:
        raise ValueError('布局范围无效')
    return 'wj_workbench_layout_v1:' + scope


def validate(scope, values):
    key(scope)
    if scope != 'home':
        if (type(values) is not dict or set(values) != {'left', 'right', 'leftWidth', 'rightWidth'} or
                any(type(values[k]) is not bool for k in ('left', 'right')) or
                any(type(values[k]) is not int or not 160 <= values[k] <= 420 for k in ('leftWidth', 'rightWidth'))):
            raise ValueError('侧栏布局无效')
        return values
    if type(values) is not dict or set(values) != {'views', 'active'}:
        raise ValueError('首页布局字段无效')
    rows = values['views']
    if type(rows) is not list or not 4 <= len(rows) <= 12:
        raise ValueError('首页视图数量无效')
    ids = set()
    visible = set()
    for row in rows:
        if type(row) is not dict or set(row) != {'id', 'title', 'cards', 'hidden'}:
            raise ValueError('首页视图字段无效')
        ident, title, cards = row['id'], row['title'], row['cards']
        if (type(ident) is not str or ident in ids or
                (ident not in BASE_VIEWS and not re.fullmatch(r'v-[0-9a-f]{32}', ident))):
            raise ValueError('首页视图标识无效')
        if (type(title) is not str or not title.strip() or len(title.encode('utf-16-le')) > 48 or
                any(ord(c) < 32 for c in title)):
            raise ValueError('首页视图名称无效')
        if (type(cards) is not list or len(cards) > len(CARDS) or
                any(type(c) is not str or c not in CARDS for c in cards) or len(set(cards)) != len(cards) or
                type(row['hidden']) is not bool):
            raise ValueError('首页卡片或状态无效')
        ids.add(ident)
        if not row['hidden']:
            visible.add(ident)
    if not BASE_VIEWS <= ids or type(values['active']) is not str or values['active'] not in visible:
        raise ValueError('须保留四个内置视图且当前视图可见')
    return values


def load(c, scope):
    row = c.execute('SELECT value FROM meta WHERE key=?', (key(scope),)).fetchone()
    if row is None:
        return {'revision': 0, 'values': None}
    try:
        state = json.loads(row[0])
        if type(state) is not dict or set(state) != {'revision', 'values'} or type(state['revision']) is not int or state['revision'] < 1:
            raise ValueError('布局版本无效')
        validate(scope, state['values'])
        return state
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError('布局配置损坏；未覆盖原配置') from exc


def read(store, scope):
    with store.connect() as c:
        return load(c, scope)


def save(store, request, conflict):
    if (type(request) is not dict or set(request) != {'scope', 'expected_revision', 'values'} or
            type(request['expected_revision']) is not int or request['expected_revision'] < 0):
        raise ValueError('布局保存请求无效')
    scope = request['scope']
    values = validate(scope, request['values'])
    with store.lock, store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        old = load(c, scope)
        if request['expected_revision'] != old['revision']:
            raise conflict('布局已在其他窗口修改；请刷新后重试')
        if old['values'] == values:
            return old
        state = {'revision': old['revision'] + 1, 'values': values}
        c.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                  (key(scope), json.dumps(state, ensure_ascii=False, sort_keys=True)))
        return state
