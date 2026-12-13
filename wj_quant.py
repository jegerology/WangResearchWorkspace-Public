"""Generic user-input-only quantities and descriptive fits. No scientific defaults."""
import csv
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import io
import math


def number(value):
    if type(value) not in (int, float, str) or (isinstance(value,str) and len(value)>256):
        raise ValueError('请输入有限数值')
    # Decimal strings retain user-entered digits; existing numeric JSON floats
    # retain the already-parsed binary value. Reject unrepresentable magnitudes.
    try:
        native=Decimal(value) if type(value) in (str,int) else value
        v=float(native)
    except (InvalidOperation, OverflowError, ValueError):
        raise ValueError('请输入有限数值') from None
    if not math.isfinite(v) or (v==0 and native!=0):
        raise ValueError('数值超出表示范围')
    return Fraction(native) if v else Fraction()


def positive(value, label, allow_zero=False):
    v=number(value)
    if v<0 or (v==0 and not allow_zero):raise ValueError(label+'超出范围')
    return v


def numeric(v):
    try:
        a=float(v)
    except OverflowError:
        raise ValueError('结果超出可表示范围') from None
    if not math.isfinite(a) or (a==0 and v):
        raise ValueError('结果超出可表示范围')
    return a


def fixed_volume_dilution(initial, stock, target, initial_volume):
    """Numeric mix for fixed initial volume and supplied concentrations in one unit."""
    c0=positive(initial,'初始浓度',True)
    cs=positive(stock,'母液浓度')
    ct=positive(target,'目标浓度',True)
    v0=positive(initial_volume,'已有体积')
    # This action adds a higher concentration stock, not a dilution solvent.
    if not c0<=ct<cs:raise ValueError('需满足初始浓度 ≤ 目标浓度 < 母液浓度')
    vs=v0*(ct-c0)/(cs-ct)
    return {'应加入母液体积（同输入单位）':numeric(vs),'混合总体积（同输入单位）':numeric(v0+vs)}


def final_volume_dilution(stock, target, volume):
    cs=positive(stock,'母液浓度')
    ct=positive(target,'目标浓度',True)
    v=positive(volume,'目标体积')
    if ct>cs:raise ValueError('目标浓度高于母液浓度')
    mixed=v*ct/cs
    return {'母液体积（与输入同单位）':numeric(mixed),'稀释液体积（与输入同单位）':numeric(v-mixed)}


def rcf_forward(rpm, radius):
    r=positive(rpm,'转速')
    cm=positive(radius,'半径')
    return {'近似相对离心力（×g）':numeric(Fraction(1118,100000000)*cm*r*r)}


def read_csv(txt, header, limit):
    if not isinstance(txt,str) or not txt.strip() or len(txt)>256000:
        raise ValueError('请选择有限长度的 CSV 数据（≤256000 字符）')
    try:
        it=csv.reader(io.StringIO(txt.removeprefix('\ufeff'),newline=''),strict=True)
        first=next(it,None)
        if first is None or tuple(x.strip() for x in first)!=header:
            raise ValueError('CSV 表头须为 '+','.join(header))
        rows=[]
        for row in it:
            if not row or all(not x.strip() for x in row):continue
            if len(row)!=len(header):
                raise ValueError('第 '+str(it.line_num)+' 行列数不符合表头')
            rows.append(tuple(x.strip() for x in row))
            if len(rows)>limit:raise ValueError('CSV 超过允许的行数')
    except csv.Error:
        raise ValueError('CSV 引号或字段格式错误') from None
    if not rows:raise ValueError('CSV 没有数据行')
    return rows


def recipe_batch(txt,count,excess):
    # L, mL, μL and nL expressed exactly in μL.
    units={'L':1000000,'mL':1000,'μL':1,'µL':1,'uL':1,'nL':Fraction(1,1000)}
    n=positive(count,'份数')
    pct=positive(excess,'附加比例',True)
    if n.denominator!=1 or n>10000000 or pct>100:
        raise ValueError('份数须为 1–10000000 的整数，附加比例须为 0–100%')
    factor=n*(1+pct/100)
    out={}
    seen=set()
    total=Fraction()
    for name,each,unit in read_csv(txt,('name','each','unit'),64):
        marker=name.casefold()
        if not name or len(name)>160 or marker in seen or any(ord(c)<32 for c in name):
            raise ValueError('组分名称为空、重复、过长或包含控制字符')
        if unit not in units:raise ValueError('单位必须为 L/mL/μL/uL/nL')
        a=positive(each,'单份量',True)*factor
        total+=a*units[unit]
        seen.add(marker)
        out['组分 '+name+'（'+unit+'）']=numeric(a)
    if total<=0:raise ValueError('总量须为正值')
    out['混合总量（μL）']=numeric(total)
    return out


def protein_mass(c,v):
    c=positive(c,'质量浓度',True)
    v=positive(v,'体积')
    return {'蛋白质量（μg）':numeric(c*v)}


def protein_load(c,mass):
    c=positive(c,'质量浓度')
    m=positive(mass,'目标质量',True)
    return {'所需样品体积（μL）':numeric(m/c)}


def concentration_ratio(value,src,dst):
    # Ratios relative to mg/mL; no conversion between mass and molarity here.
    units={'g/L':1,'mg/mL':1,'μg/μL':1,'mg/L':Fraction(1,1000),
           'μg/mL':Fraction(1,1000),'ng/μL':Fraction(1,1000),'ng/mL':Fraction(1,1000000)}
    if not isinstance(src,str) or not isinstance(dst,str) or src not in units or dst not in units:
        raise ValueError('不支持的质量浓度单位')
    return {'质量浓度（'+dst+'）':numeric(positive(value,'质量浓度',True)*units[src]/units[dst])}


def fit_curve(txt, response=None):
    """Unweighted OLS y = slope*x + intercept; no outlier removal, no extrapolation."""
    xy=[(number(x),number(y)) for x,y in read_csv(txt,('x','y'),512)]
    n=len(xy)
    if n<3:raise ValueError('标准曲线需要至少 3 行数据')
    x0=sum(x for x,_ in xy)/n
    y0=sum(y for _,y in xy)/n
    xx=sum((x-x0)**2 for x,_ in xy)
    yy=sum((y-y0)**2 for _,y in xy)
    if xx==0:raise ValueError('自变量不变，不能拟合')
    if yy==0:raise ValueError('响应不变，不能拟合')
    cross=sum((x-x0)*(y-y0) for x,y in xy)
    if cross==0:raise ValueError('拟合斜率为零，不能反算')
    slope=cross/xx
    intercept=y0-slope*x0
    lo=min(x for x,_ in xy)
    hi=max(x for x,_ in xy)
    out={'拟合点数':n,'斜率 a':numeric(slope),'截距 b':numeric(intercept),
         '决定系数 R²（描述性）':numeric(cross**2/(xx*yy)),
         '校准 X 最小值':numeric(lo),'校准 X 最大值':numeric(hi)}
    if response not in (None,''):
        x=(number(response)-intercept)/slope
        if not lo<=x<=hi:raise ValueError('反算超出校准 X 范围；不作外推')
        out['由 y = ax + b 反算的 x']=numeric(x)
    return out


def calculations(kind, values):
    if kind=='fixed_mix':
        return fixed_volume_dilution(values.get('initial'),values.get('stock'),
                                     values.get('target'),values.get('volume'))
    if kind=='recipe_batch':
        return recipe_batch(values.get('text'),values.get('count'),values.get('excess'))
    if kind=='protein_mass':
        return protein_mass(values.get('concentration'),values.get('volume'))
    if kind=='protein_load':
        return protein_load(values.get('concentration'),values.get('mass'))
    if kind=='concentration_ratio':
        return concentration_ratio(values.get('amount'),values.get('source_unit'),values.get('target_unit'))
    if kind=='fit_curve':
        return fit_curve(values.get('text'),values.get('response'))
    return None
