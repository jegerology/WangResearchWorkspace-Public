"""Pure calculations derived from generic original categories; no recipes or defaults."""
import math


def finite(value):
    if type(value) not in (int,float,str):
        raise ValueError('请输入数值')
    try:n=float(value)
    except (ValueError,OverflowError):raise ValueError('输入不是有限数值') from None
    if not math.isfinite(n):raise ValueError('输入不是有限数值')
    return n


def safe_named(kind, v):
    def read(key,*,positive=False,nonnegative=False):
        x=finite(v.get(key))
        if (positive and x<=0) or (nonnegative and x<0):
            raise ValueError('数值不在允许范围')
        return x

    if kind=='mw_mass':
        # (mol/L) * (L) * (g/mol) = g; names make units explicit.
        c=read('molar',nonnegative=True);ml=read('ml',positive=True);mw=read('mw',positive=True)
        return {'溶质质量（g）':c*(ml/1000)*mw}
    if kind=='mass_fraction':
        mg=read('mg',nonnegative=True);ml=read('ml',positive=True)
        return {'浓度（mg/mL）':mg/ml,'质量体积百分数（g/100 mL）':mg/ml/10}
    if kind=='weighted_mean':
        values=[]
        for i in (1,2):
            x=read('x'+str(i),nonnegative=True)
            volume=read('v'+str(i),nonnegative=True)
            values.append((x,volume))
        total=sum(y for _,y in values)
        if total<=0 or not math.isfinite(total):raise ValueError('总体积必须为有限正值')
        return {'加权平均值（与输入同单位）':sum(x*(y/total) for x,y in values),
                '总体积（与输入同单位）':total}
    if kind=='rate':
        y0,y1,t0,t1=(read(k) for k in ('y0','y1','t0','t1'))
        if t1<=t0:raise ValueError('终点时间必须晚于起点')
        diff=t1-t0
        if not math.isfinite(diff):raise ValueError('时间间隔超出表示范围')
        return {'平均变化速率（量/时间）':(y1-y0)/diff}
    if kind=='carrier_volume':
        f=read('flow',nonnegative=True);t=read('min',positive=True)
        return {'累计体积（mL）':f*t}
    if kind=='linear':
        a=read('slope');b=read('intercept');y=read('response')
        if a==0:raise ValueError('斜率必须非零')
        return {'由 y = ax + b 反算的 x':(y-b)/a}
    if kind=='rpm':
        g=read('g',positive=True);radius=read('radius',positive=True)
        return {'估计转速（rpm）':math.sqrt(g)/math.sqrt(radius)/math.sqrt(1.118e-5)}
    if kind=='relative_expression':
        a,b,c,d=(read(k,nonnegative=True) for k in ('target','reference','control','control_ref'))
        dd=(a-b)-(c-d)
        try:fold=math.pow(2,-dd)
        except OverflowError:raise ValueError('倍数超出表示范围') from None
        if fold==0:raise ValueError('倍数小于表示范围')
        return {'ΔΔCt':dd,'2^(-ΔΔCt)（等效率假设）':fold,
                'ΔCt（样品）':a-b,'ΔCt（对照）':c-d}
    if kind=='curve_efficiency':
        slope=read('slope')
        if slope>=0:raise ValueError('标准曲线斜率需要为负')
        try:out=math.expm1(-math.log(10)/slope)*100
        except OverflowError:raise ValueError('效率超出表示范围') from None
        return {'标准曲线推算效率（%）':out}
    if kind=='signal_fractions':
        one=read('first',nonnegative=True);two=read('second',nonnegative=True)
        denom=one+two
        if denom<=0 or not math.isfinite(denom):raise ValueError('总量必须为有限正值')
        return {'第一项占比（%）':100*(one/denom),'第二项占比（%）':100*(two/denom)}
    if kind=='replicate_scale':
        n=read('count',positive=True);one=read('per',positive=True);extra=read('extra',nonnegative=True)
        if not n.is_integer() or n>10000000 or extra>100:
            raise ValueError('份数需为 1–10000000 整数，附加比例为 0–100%')
        return {'所需总量（与单份同单位）':n*one*(1+extra/100)}
    return None
