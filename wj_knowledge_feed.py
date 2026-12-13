"""Read-only private knowledge feed client. No credentials storage or catalog writes.
Contract v2 is source-bound to the stage-2 revision envelope, not the old v1 manifest.
"""
import http.client
import json
import re
import socket
from threading import Timer
from time import monotonic
from wj_knowledge_store import digest, revision_id, remote_envelope, metadata, token, sha, MAX_TEXT, MAX_ASSETS, Conflict

REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")
REF = "heads/published"
COMMIT = re.compile(r"[0-9a-f]{40}")
MAX_INDEX = 2_000_000

def _pairs(pairs):
    d={}
    for k,v in pairs:
        if k in d: raise ValueError("duplicate JSON field")
        d[k]=v
    return d

def _json(raw):
    return json.loads(raw.decode("utf-8"),object_pairs_hook=_pairs)

def parse_index(raw, *, source):
    if not token(source) or source == 'local':
        raise ValueError('explicit source identity required')
    if type(raw) is not bytes or len(raw)>MAX_INDEX:
        raise ValueError("invalid index size")
    d=_json(raw)
    if type(d) is not dict or set(d)!={"schema","source","items"} or d["schema"]!="wj.knowledge/2" or d["source"]!=source:
        raise ValueError("unsupported index or source")
    if type(d["items"]) is not list or len(d["items"])>5000:
        raise ValueError("invalid index count")
    result=[]; seen=set(); ids=set()
    fields={"slug","version","parent","body_sha","meta","deleted","revision"}
    for row in d["items"]:
        if type(row) is not dict or set(row)!=fields:
            raise ValueError("invalid entry fields")
        slug,v,parent=row["slug"],row["version"],row["parent"]
        if not token(slug) or type(v) is not int or not 1<=v<=2**31-1 or type(row["deleted"]) is not bool:
            raise ValueError("invalid entry identity")
        if (v==1 and (parent is not None or row["deleted"])) or (v>1 and not sha(parent)):
            raise ValueError("invalid parent/deletion")
        if not sha(row["body_sha"]) or not sha(row["revision"]):
            raise ValueError("invalid digest")
        e=dict(origin="remote",source=source,slug=slug,version=v,parent=parent,body_sha=row["body_sha"],
               meta=metadata(row["meta"]),deleted=row["deleted"])
        if revision_id(e)!=row["revision"] or (slug,v) in seen or row["revision"] in ids:
            raise ValueError("invalid or duplicated revision")
        seen.add((slug,v)); ids.add(row["revision"])
        result.append(dict(e,revision=row["revision"]))
    result.sort(key=lambda x:(x["slug"],x["version"]))
    return result

def _abort(sock):
    try: sock.shutdown(socket.SHUT_RDWR)
    except OSError: pass

class FeedClient:
    """Only the fixed private repository and fixed published ref. GET only.
    The caller supplies a read-only credential after explicit authorization.
    No redirects, proxy environment, logs, arbitrary hosts, or credential persistence.
    """
    def __init__(self,credential,*,repository=None,source=None,confirmed=False):
        if not isinstance(repository,str) or not REPOSITORY.fullmatch(repository) or repository.split("/")[1] in (".","..") or not token(source) or source=="local":
            raise ValueError("explicit private repository and source required")
        if confirmed is not True or not isinstance(credential,str) or not 1<=len(credential)<=4096 or not credential.isascii() or any(ord(c)<33 or ord(c)>126 for c in credential):
            raise ValueError("explicit authorization and valid credential required")
        self._credential=credential
        self._repo=repository
        self._source=source
        self._prefix="/repos/"+repository

    def _get(self,path,limit,*,raw=False):
        if not path.startswith(self._prefix) or "\r" in path or "\n" in path:
            raise ValueError("invalid feed request")
        conn=http.client.HTTPSConnection("api.github.com",443,timeout=5)
        timer=None
        deadline=monotonic()+20
        try:
            conn.connect()
            if monotonic()>=deadline: raise TimeoutError
            conn.sock.settimeout(max(.001,deadline-monotonic()))
            timer=Timer(max(.001,deadline-monotonic()),_abort,(conn.sock,))
            timer.daemon=True; timer.start()
            conn.request("GET",path,headers={"Authorization":"Bearer "+self._credential,
                "Accept":"application/vnd.github.raw+json" if raw else "application/vnd.github+json",
                "X-GitHub-Api-Version":"2022-11-28","User-Agent":"WJ-knowledge-readonly",
                "Accept-Encoding":"identity","Connection":"close"})
            with conn.getresponse() as response:
                if response.status!=200 or response.getheader("Content-Encoding","identity").lower()!="identity":
                    raise ValueError("feed unavailable or non-direct response")
                length=response.getheader("Content-Length")
                if length is not None and (not length.isascii() or not length.isdecimal() or int(length)>limit):
                    raise ValueError("feed response exceeds budget")
                data=response.read(limit+1)
            if len(data)>limit or monotonic()>=deadline:
                raise ValueError("feed response exceeds budget")
            return data
        except (OSError,http.client.HTTPException):
            raise ValueError("private feed unavailable") from None
        finally:
            if timer: timer.cancel()
            conn.close()

    def _pin(self):
        repo=_json(self._get(self._prefix,64_000))
        if type(repo) is not dict or repo.get("full_name")!=self._repo or repo.get("private") is not True:
            raise ValueError("approved private repository not verified")
        ref=_json(self._get(self._prefix+"/git/ref/"+REF,64_000))
        if type(ref) is not dict or ref.get("ref")!="refs/"+REF or type(ref.get("object")) is not dict:
            raise ValueError("published ref not verified")
        obj=ref["object"]; commit=obj.get("sha")
        if obj.get("type")!="commit" or not isinstance(commit,str) or not COMMIT.fullmatch(commit):
            raise ValueError("invalid pinned commit")
        return commit

    def check(self,known_commit=None):
        if known_commit is not None and (not isinstance(known_commit,str) or not COMMIT.fullmatch(known_commit)):
            raise ValueError("invalid previous commit")
        commit=self._pin()
        if known_commit==commit:
            return {"commit":commit,"unchanged":True,"items":[]}
        raw=self._get(self._prefix+"/contents/index.json?ref="+commit,MAX_INDEX,raw=True)
        return {"commit":commit,"unchanged":False,"items":parse_index(raw,source=self._source)}

    def _object(self,commit,h,limit):
        if not isinstance(commit,str) or not COMMIT.fullmatch(commit) or not sha(h):
            raise ValueError("invalid pinned object")
        data=self._get(self._prefix+"/contents/objects/"+h+".bin?ref="+commit,limit,raw=True)
        if digest(data)!=h:
            raise Conflict("downloaded object checksum mismatch")
        return data

    def download(self,commit,entry,*,include_attachments=False):
        """Fetch only selected revision. Return inert verified payloads, never apply.
        A text-only preview is not installable if referenced attachments are absent.
        """
        if type(include_attachments) is not bool or type(entry) is not dict:
            raise ValueError("invalid selection")
        if set(entry)!={"origin","source","slug","version","parent","body_sha","meta","deleted","revision"}:
            raise ValueError("invalid revision selection")
        if entry["origin"]!="remote" or entry["source"]!=self._source or not sha(entry["revision"]):
            raise ValueError("invalid revision source")
        body=self._object(commit,entry["body_sha"],MAX_TEXT)
        e=remote_envelope(self._source,entry["slug"],entry["version"],entry["parent"],body,entry["meta"],entry["deleted"])
        if revision_id(e)!=entry["revision"] or e!={k:v for k,v in entry.items() if k!="revision"}:
            raise Conflict("selected revision integrity mismatch")
        assets={}
        hashes=set(e["meta"]["attachments"].values())
        if include_attachments:
            total=0
            for h in sorted(hashes):
                data=body if h==e["body_sha"] else self._object(commit,h,MAX_ASSETS-total)
                total+=len(data)
                if total>MAX_ASSETS:
                    raise ValueError("attachment budget exceeded")
                assets[h]=data
        return {"commit":commit,"entry":entry,"body":body,"assets":assets,
                "complete":not hashes or include_attachments,"saved":False}
