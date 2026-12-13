"""Bounded deterministic SOP calculation and append-only local audit."""
from decimal import Decimal, localcontext, ROUND_HALF_EVEN
from fractions import Fraction
import json
import re
from uuid import uuid4

from wj_quant import positive
from wj_recovery import active_row, blank, canonical_digest, check_state, historical, timestamp, valid_date, FIELDS


DDL = """
CREATE TABLE IF NOT EXISTS wj6_bindings(token TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS wj6_runs(record_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS wj6_events(record_id TEXT NOT NULL, revision INTEGER NOT NULL, payload TEXT NOT NULL,
                                     PRIMARY KEY(record_id,revision));
""" + "\n".join(
    f"CREATE TRIGGER IF NOT EXISTS {table}_no_{op.lower()} BEFORE {op} ON {table} "
    "BEGIN SELECT RAISE(ABORT, 'immutable SOP evidence'); END;"
    for table in ("wj6_bindings","wj6_runs","wj6_events") for op in ("UPDATE","DELETE")
)
UNITS = {
    "stock": {"mol/L": Fraction(1), "mmol/L": Fraction(1,1000), "µmol/L": Fraction(1,1000000)},
    "target": {"mol/L": Fraction(1), "mmol/L": Fraction(1,1000), "µmol/L": Fraction(1,1000000)},
    "final": {"L": Fraction(1000), "mL": Fraction(1), "µL": Fraction(1,1000)},
}
SCHEMA = {
    "calculator":"ideal-final-dilution", "formula_version":"1.0.0", "schema_version":1,
    "slot":"actual-method.dilution-v1", "display_significant_digits":6, "rounding":"half-even",
    "assumption":"理想稀释：按终体积配制；不假设体积可加，不计算补液差值。",
    "normalized_nonzero_bounds":["1e-18","1e18"],
    "inputs":{k:{"label":label,"units":list(UNITS[k]),"required":True,"default":None,
                 "default_source":"none","zero_allowed":k=="target"}
              for k,label in [("stock","储液浓度"),("target","目标浓度"),("final","目标终体积")]},
    "outputs":{"stock_mL":{"label":"储液体积","unit":"mL"},"final_mL":{"label":"补液至终体积","unit":"mL"}},
}
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]{1,3})?")
START="\n\n配液计算\n"
END="\n配液计算结束"


def serialize(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",",":"))


def calculate(inputs):
    if not isinstance(inputs,dict) or inputs.keys()!=UNITS.keys():
        raise ValueError("无默认值：三项明确输入均必填")
    vals={}
    for key,field in inputs.items():
        if not isinstance(field,dict) or field.keys()!={"value","unit"}:
            raise ValueError("每项必须填写明确数值和单位")
        val,unit=field["value"],field["unit"]
        if not isinstance(unit,str) or unit not in UNITS[key]:
            raise ValueError("单位不兼容；请检查量纲")
        if not isinstance(val,str) or len(val)>48 or not NUMBER.fullmatch(val):
            raise ValueError("请输入有限十进制数值")
        v=positive(val,SCHEMA["inputs"][key]["label"],key=="target")*UNITS[key][unit]
        if v and not Fraction(1,10**18)<=v<=10**18:
            raise ValueError("超出软件输入范围；不是科研阈值")
        vals[key]=v
    if vals["target"]>vals["stock"]:
        raise ValueError("目标浓度不能高于储液浓度")
    result={}
    for key,v in [("stock_mL",vals["final"]*vals["target"]/vals["stock"]),("final_mL",vals["final"])]:
        with localcontext() as ctx:
            ctx.prec,ctx.rounding=6,ROUND_HALF_EVEN
            display=format(Decimal(v.numerator)/Decimal(v.denominator),".6g")
        result[key]={"exact":[str(v.numerator),str(v.denominator)],"display":display,"unit":"mL"}
    return result


def snapshots(sop):
    revisions=[historical(h) for h in sop.get("history",[])]+[sop]
    for ordinal,row in enumerate(revisions,1):
        if not isinstance(row,dict) or not isinstance(row.get("text"),str) or not row["text"].strip():
            continue
        fields={k:row[k] for k in FIELDS["methodEdits"] if isinstance(row.get(k),str)}
        yield {"sop_id":sop["id"],"ordinal":ordinal,"token":canonical_digest([sop["id"],ordinal,fields]),**fields}


def data_from(c,table,key):
    select={
        "bindings":"SELECT payload FROM wj6_bindings WHERE token=?",
        "runs":"SELECT payload FROM wj6_runs WHERE record_id=?",
        "events":"SELECT payload FROM wj6_events WHERE record_id=? ORDER BY revision",
    }
    rows=[json.loads(row[0]) for row in c.execute(select[table],(key,))]
    return rows if table=="events" else next(iter(rows),None)


def active(state, table, ident):
    if not isinstance(ident,str) or not (row:=active_row(state,table,ident)):
        raise ValueError("活动记录或项目不存在")
    return row


def method_location(text):
    first,last=text.find(START),text.find(END)
    if text.count(START)==text.count(END)==1 and 0<=first<last:
        return first,last+len(END)
    if START in text or END in text:
        raise ValueError("回填标题不成对或有重复；请先恢复唯一段落")
    return None


def write_state(c,state,rev):
    check_state(state)
    c.execute("UPDATE legacy SET rev=?,payload=? WHERE id=1",(rev+1,serialize(state)))
    return {"rev":rev+1}


def execute(store, request, conflict):
    if not isinstance(request,dict) or type(request.get("rev")) is not int:
        raise ValueError("缺少工作区修订")
    action,ident=request.get("action"),request.get("id")
    with store.lock, store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        rev,raw=c.execute("SELECT rev,payload FROM legacy WHERE id=1").fetchone()
        if rev!=request["rev"]:
            raise conflict("工作区有新保存；请重载并重新预览")
        state=check_state(json.loads(raw) if raw else blank())
        if action in ("versions","bind","create"):
            sop=active(state,"methodEdits",ident)
            versions=list(snapshots(sop))
            if action=="versions":
                keys=("sop_id","ordinal","token","title","version")
                return {"versions":[{**{k:v.get(k,"") for k in keys},
                                     "bound":bool(data_from(c,"bindings",v["token"]))}
                                    for v in versions],"schema":SCHEMA}
            source=next((v for v in versions if v["token"]==request.get("token")),None)
            if not source or request.get("confirm") is not True:
                raise ValueError("请选择准确 SOP 版本并明确确认")
            binding=data_from(c,"bindings",source["token"])
            if action=="bind":
                if binding:
                    return {"rev":rev}
                c.execute("INSERT INTO wj6_bindings VALUES (?,?)",(source["token"],
                         serialize({"source":source,"schema":SCHEMA,"created":timestamp()})))
                return write_state(c,state,rev)
            if not binding:
                raise ValueError("SOP 版本尚未绑定已登记公式")
            project=active(state,"projects",request.get("project"))
            title,day=request.get("title"),request.get("date")
            if not isinstance(title,str) or not title.strip() or len(title)>500 or not valid_date(day):
                raise ValueError("需填写有效的标题与日期")
            rid,anchor="WJ-"+uuid4().hex,uuid4().hex
            record={"id":rid,"_wj6_anchor":anchor,"title":title.strip(),"date":day,"project":project["id"],
                    "method":source["text"],"number":"ELN-"+day[:4]+"-"+rid[3:13].upper(),
                    "methods":[{"id":ident,**{k:source[k] for k in FIELDS["methodEdits"] if k in source}}],
                    "history":[],"updated":timestamp()}
            state["records"].append(record)
            snap={**binding,"record_id":rid,"project_id":project["id"],"anchor":anchor,"created":timestamp()}
            c.execute("INSERT INTO wj6_runs VALUES (?,?)",(rid,serialize(snap)))
            return {**write_state(c,state,rev),"id":rid}
        record=active(state,"records",ident)
        snap=data_from(c,"runs",ident)
        if not snap or snap["anchor"]!=record.get("_wj6_anchor"):
            if action=="status":
                return {"bound":False}
            raise ValueError("此实验未锁定历史 SOP 与计算器")
        events=data_from(c,"events",ident)
        if action=="status":
            return {"bound":True,"snapshot":{k:v for k,v in snap.items() if k!="anchor"},"events":events}
        if record.get("project")!=snap["project_id"]:
            raise conflict("实验项目与原快照不同，不得应用")
        active(state,"projects",snap["project_id"])
        method=record.get("method","")
        if not isinstance(method,str) or len(method)>100000:
            raise ValueError("方法正文不适用")
        pos=method_location(method)
        before=method[slice(*pos)] if pos else None
        last=events[-1] if events else None
        if action in ("preview","apply"):
            if snap["schema"]!=SCHEMA:
                raise ValueError("此公式版本不可执行；历史仍保留")
            if last and last["after_block"] and not pos:
                raise ValueError("回填段边界被删除；请先恢复其唯一标题")
            inputs=request.get("inputs")
            results=calculate(inputs)
            after=START+"\n".join(SCHEMA["outputs"][k]["label"]+"："+x["display"]+" "+x["unit"]
                                  for k,x in results.items())+END
            changed=before!=(last["after_block"] if last else None)
            key=canonical_digest([snap["source"]["token"],SCHEMA["slot"],inputs])
            token=canonical_digest([ident,len(events),method,key])
            noop=bool(last and last["kind"]=="apply" and last["key"]==key and before==after)
            if action=="preview":
                return {"preview":token,"results":results,"before_block":before,"after_block":after,
                        "conflict":changed,"no_change":noop}
            if request.get("confirm") is not True or request.get("preview")!=token:
                raise conflict("未确认或预览已过期")
            if noop:
                return {"rev":rev,"no_change":True}
            if changed and request.get("confirm_conflict") is not True:
                raise conflict("部分内容经人工编辑；请核查并单独确认")
            event={"kind":"apply","inputs":inputs,"results":results,"key":key}
        elif action in ("undo_preview","undo"):
            if not last or last["kind"]!="apply":
                raise ValueError("无可撤销的末次应用")
            if before is None or before!=last["after_block"]:
                raise conflict("应用后已另行编辑；不覆盖人工内容")
            after=last["before_block"]
            token=canonical_digest([ident,len(events),method,"undo"])
            if action=="undo_preview":
                return {"preview":token,"before_block":before,"after_block":after}
            if request.get("confirm") is not True or request.get("preview")!=token:
                raise conflict("需预览并确认撤销")
            event={"kind":"undo","undo_revision":last["revision"]}
        else:
            raise ValueError("不支持的 SOP 计算操作")
        actual=method[:pos[0]]+(after or "")+method[pos[1]:] if pos else method+(after or "")
        why=request.get("reason")
        if not isinstance(why,str) or not why.strip() or len(why)>500 or len(actual)>100000:
            raise ValueError("需提供修订理由；回填后方法正文不得超过 100000 字")
        record.setdefault("history",[]).append({k:v for k,v in record.items() if k!="history"})
        record.update(method=actual,updated=timestamp())
        event.update(revision=len(events)+1,reason=why.strip(),time=record["updated"],
                     before_block=before,after_block=after,experiment_id=ident,project_id=snap["project_id"],
                     sop_id=snap["source"]["sop_id"],sop_version_token=snap["source"]["token"],
                     default_sources={k:"none" for k in UNITS},
                     **{k:SCHEMA[k] for k in ("slot","calculator","schema_version","formula_version","display_significant_digits")})
        c.execute("INSERT INTO wj6_events VALUES (?,?,?)",(ident,event["revision"],serialize(event)))
        return {**write_state(c,state,rev),"event":event}
