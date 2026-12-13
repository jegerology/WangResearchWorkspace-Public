"""Pure metric evidence selection; never searches or verifies a website itself."""
import re
from decimal import Decimal, InvalidOperation
from datetime import date

SYSTEMS = {"jcr-if", "jcr-quartile", "cas-zone", "cas-top", "xrs-zone"}
def issn(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{3}[0-9X]",value):
        raise ValueError("invalid ISSN")
    digits=value.replace("-","")
    if sum((10 if c=="X" else int(c))*(8-i) for i,c in enumerate(digits))%11:
        raise ValueError("invalid ISSN checksum")
    return value

def select(records, *, journal_issns, system, category, approved_evidence, year=None, today):
    """approved_evidence is a host-verified set of exact immutable evidence tuples.
    A model's candidate text or URL alone does not establish authority.
    """
    ids={issn(x) for x in journal_issns}
    if not ids or system not in SYSTEMS or not isinstance(category,str) or not category:
        raise ValueError("invalid metric request")
    if type(today) is not date or (year is not None and (type(year) is not int or not 1900<=year<=today.year)):
        raise ValueError("invalid requested year")
    rows=[]
    for r in records:
        if type(r) is not tuple or len(r)!=9:
            raise ValueError("invalid evidence row")
        # ISSN, system, category, year, edition, source ID, evidence hash, checked date, value
        i,s,c,y,edition,source,h,checked,value=r
        if (i not in ids or s!=system or c!=category or r not in approved_evidence or
            type(y) is not int or not 1900<=y<=today.year or
            not isinstance(edition,str) or not edition.strip() or
            not isinstance(source,str) or not source.strip() or
            not isinstance(h,str) or not re.fullmatch(r"[0-9a-f]{64}",h) or
            type(checked) is not date or checked>today or checked.year<y or
            not isinstance(value,str) or not value.strip()):
            continue
        if system=="jcr-if":
            try:
                n=Decimal(value)
                if not n.is_finite() or n<0: continue
                value=str(n.normalize())
            except InvalidOperation:
                continue
        elif system=="jcr-quartile" and value not in {"Q1","Q2","Q3","Q4"}: continue
        elif system in {"cas-zone","xrs-zone"} and value not in {"1","2","3","4"}: continue
        elif system=="cas-top" and value not in {"yes","no"}: continue
        if year is None or y==year:
            rows.append((r,value))
    if not rows:
        return {"state":"unverified","value":None,"year":year,"evidence":[]}
    latest=max(r[0][3] for r in rows)
    chosen=[(r,v) for r,v in rows if r[3]==latest]
    values={v for _,v in chosen}
    return {"state":"verified-evidence" if len(values)==1 else "conflict",
            "value":next(iter(values)) if len(values)==1 else None,"year":latest,
            "evidence":sorted({r for r,_ in chosen}),"latest_claim":"latest verified supplied evidence, not proof of latest publication"}
