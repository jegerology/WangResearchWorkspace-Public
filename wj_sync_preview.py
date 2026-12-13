"""Read-only sync admission policy; no transport or database mutation."""
import hashlib
import json
import re

HEX = re.compile(r"[0-9a-f]{64}")
IDENT = re.compile(r"[a-zA-Z0-9_-]{1,128}")
FIELDS = {"schema","workspace","device","event","object","parent","revision","deleted","assets"}
def match(p,v):
    return isinstance(v,str) and p.fullmatch(v) is not None

def fingerprint(event):
    return hashlib.sha256(json.dumps(event,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")).hexdigest()

def preview(event, *, workspace, approved_devices, verified_events, known_events,
            current_revisions, verified_revisions, verified_assets):
    """All trusted inputs are supplied by host. Does not authenticate devices,
    reserve events, persist conflicts, verify bytes, or apply changes."""
    if type(event) is not dict or set(event)!=FIELDS or type(event["schema"]) is not int or event["schema"]!=1:
        raise ValueError("unsupported event")
    if any(not match(IDENT,event[k]) for k in ("workspace","device","event","object")):
        raise ValueError("invalid identity")
    if (not match(HEX,event["revision"]) or
        (event["parent"] is not None and not match(HEX,event["parent"])) or
        event["revision"]==event["parent"] or type(event["deleted"]) is not bool or
        type(event["assets"]) is not list or len(event["assets"])>256 or
        any(not match(HEX,h) for h in event["assets"]) or len(set(event["assets"]))!=len(event["assets"])):
        raise ValueError("invalid revision or asset references")
    h=fingerprint(event)
    key=(event["device"],event["event"])
    base={"event":key,"fingerprint":h,"applied":False}
    if event["workspace"]!=workspace or event["device"] not in approved_devices or h not in verified_events:
        return dict(base,state="unauthorized")
    if key in known_events:
        return dict(base,state="duplicate" if known_events[key]==h else "event-id-conflict")
    # Verification sets must be derived from immutable host-validated object-bound revisions.
    oid=event["object"]
    if (oid,event["revision"]) not in verified_revisions or any(h not in verified_assets for h in event["assets"]):
        return dict(base,state="missing-content")
    if event["parent"] is not None and (oid,event["parent"]) not in verified_revisions:
        return dict(base,state="missing-parent")
    if current_revisions.get(oid)!=event["parent"]:
        return dict(base,state="revision-conflict")
    return dict(base,state="eligible-for-transaction",requires_host_cas=True)
