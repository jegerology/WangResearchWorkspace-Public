"""Versioned, workspace-local UI preferences; never changes scientific records or permissions."""
import json

KEY='wj_ui_preferences_v1'
DEFAULTS={'text_size':'standard','reading_width':'standard','density':'comfortable','reduce_motion':False,'theme':'system','zoom':'100','surface_opacity':'100','font_family':'system','line_spacing':'standard','font_px':'auto','line_height_pct':'auto','reading_width_px':'auto','control_padding_pct':'100'}
LEGACY_FIELDS={'text_size','reading_width','density','reduce_motion'}
PREVIOUS_FIELDS=LEGACY_FIELDS|{'theme','zoom','surface_opacity'}
TYPOGRAPHY_FIELDS=PREVIOUS_FIELDS|{'font_family','line_spacing'}
CHOICES={'text_size':('small','standard','large','extra_large','huge'),'reading_width':('narrow','standard','wide'),
         'density':('comfortable','compact'),'theme':('system','light','dark'),
         'font_family':('system','sans','serif','mono'),'line_spacing':('compact','standard','relaxed')}


RANGES={'zoom':(50,200),'surface_opacity':(60,100),'font_px':(10,32),
        'line_height_pct':(110,240),'reading_width_px':(480,2400),'control_padding_pct':(60,160)}
AUTO_FIELDS={'font_px','line_height_pct','reading_width_px'}

def _validate(values):
    if type(values) is not dict or set(values)!=set(DEFAULTS):
        raise ValueError('显示设置字段不合法')
    if any(type(values[k]) is not str or values[k] not in choices for k,choices in CHOICES.items()):
        raise ValueError('显示设置选项不合法')
    for key,(low,high) in RANGES.items():
        value=values[key]
        if key in AUTO_FIELDS and value=='auto':continue
        if (type(value) is not str or not 1<=len(value)<=4 or not value.isascii()
                or not value.isdecimal() or str(int(value))!=value or not low<=int(value)<=high):
            raise ValueError('显示数值超出范围')
    if type(values['reduce_motion']) is not bool:
        raise ValueError('动画设置不合法')
    return dict(values)


def _load(c):
    row=c.execute('SELECT value FROM meta WHERE key=?',(KEY,)).fetchone()
    if row is None:return {'revision':0,'values':dict(DEFAULTS)}
    try:
        value=json.loads(row[0])
        if type(value) is not dict or set(value)!={'revision','values'} or type(value['revision']) is not int or value['revision']<1:
            raise ValueError('无效设置版本')
        if type(value['values']) is dict and set(value['values']) in (LEGACY_FIELDS,PREVIOUS_FIELDS,TYPOGRAPHY_FIELDS):
            value['values']={**DEFAULTS,**value['values']}
        _validate(value['values'])
        return value
    except (ValueError,TypeError,KeyError) as e:
        raise ValueError('显示设置无法读取；未覆盖原有设置') from e


def read(store):
    with store.connect() as c:return _load(c)


def save(store,request):
    if type(request) is not dict or set(request)!={'expected_revision','values'} or type(request['expected_revision']) is not int or request['expected_revision']<0:
        raise ValueError('显示设置请求不合法')
    values=_validate(request['values'])
    with store.lock,store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        old=_load(c)
        if old['revision']!=request['expected_revision']:
            raise ValueError('设置已在其他窗口修改；请重新打开设置')
        if old['values']==values:return old
        result={'revision':old['revision']+1,'values':values}
        c.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                  (KEY,json.dumps(result,ensure_ascii=False,sort_keys=True)))
        return result


# Independent revision prevents a display dialog from overwriting reader layout.
READER_KEY='wj_reader_layout_v1'
READER_DEFAULTS={'left':260,'right':300,'leftOpen':True,'rightOpen':True,
                 'mode':'text','quality':'1600','zoom':100}

def validate_reader(values):
    if type(values) is not dict or set(values)!=set(READER_DEFAULTS):
        raise ValueError('阅读布局字段不合法')
    for k,lo,hi in [('left',180,600),('right',180,600),('zoom',50,200)]:
        if type(values[k]) is not int or not lo<=values[k]<=hi:
            raise ValueError('阅读布局数值超出范围')
    if any(type(values[k]) is not bool for k in ('leftOpen','rightOpen')):
        raise ValueError('侧栏状态不合法')
    if values['mode'] not in ('text','single','double','auto') or values['quality'] not in ('1000','1600','2400'):
        raise ValueError('阅读模式不合法')
    return dict(values)

def _reader_load(c):
    row=c.execute('SELECT value FROM meta WHERE key=?',(READER_KEY,)).fetchone()
    if row is None:return {'revision':0,'values':dict(READER_DEFAULTS)}
    try:
        state=json.loads(row[0])
        if type(state) is not dict or set(state)!={'revision','values'} or type(state['revision']) is not int or state['revision']<1:
            raise ValueError('阅读布局版本不合法')
        validate_reader(state['values'])
        return state
    except (ValueError,TypeError,KeyError) as e:
        raise ValueError('阅读布局无法读取；未覆盖原配置') from e

def read_reader(store):
    with store.connect() as c:return _reader_load(c)

def save_reader(store,request):
    if type(request) is not dict or set(request)!={'expected_revision','values'} or type(request['expected_revision']) is not int or request['expected_revision']<0:
        raise ValueError('阅读布局请求不合法')
    values=validate_reader(request['values'])
    with store.lock,store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        old=_reader_load(c)
        if old['revision']!=request['expected_revision']:
            raise ValueError('阅读布局已在另一窗口修改；请重新打开后调整')
        if old['values']==values:return old
        result={'revision':old['revision']+1,'values':values}
        c.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                  (READER_KEY,json.dumps(result,ensure_ascii=False,sort_keys=True)))
        return result
