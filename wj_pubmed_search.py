"""Public-only PubMed metadata lookup; no private context or full text."""
import hashlib
import http.client
import json
import re
from urllib.parse import urlencode
from threading import Lock
from time import monotonic

MAX_BYTES = 512 * 1024
PMID = re.compile(r"[1-9][0-9]{0,11}\Z")
DOI = re.compile(r"10\.[0-9]{4,9}/[^\s\x00-\x1f\x7f]{1,250}\Z")
_LOCK = Lock()
_last_request = float("-inf")

def _fetch(path):
    global _last_request
    with _LOCK:
        now = monotonic()
        if now - _last_request < 0.4:
            from time import sleep
            sleep(0.4 - (now - _last_request))
        _last_request = monotonic()
        conn = http.client.HTTPSConnection("eutils.ncbi.nlm.nih.gov", 443, timeout=8)
        try:
            conn.request("GET", path, headers={"Accept": "application/json", "Accept-Encoding": "identity", "Connection": "close"})
            with conn.getresponse() as response:
                if response.status != 200 or response.getheader("Content-Encoding", "identity") != "identity" or response.getheader("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                    raise ValueError("PubMed unavailable")
                raw = response.read(MAX_BYTES + 1)
        finally:
            conn.close()
    return raw

def _get(method, params, transport):
    raw = transport("/entrez/eutils/" + method + ".fcgi?" + urlencode(params))
    if type(raw) is not bytes or len(raw) > MAX_BYTES:
        raise ValueError("response limit")
    obj = json.loads(raw)
    if type(obj) is not dict:
        raise ValueError("invalid PubMed response")
    return obj, hashlib.sha256(raw).hexdigest()

def search_pubmed(request, *, transport=_fetch):
    if type(request) is not dict or set(request) != {"public_query", "confirmed"} or request["confirmed"] is not True:
        raise PermissionError("explicit public query required")
    q = request["public_query"]
    if not isinstance(q, str) or not q.strip() or len(q.encode("utf-8")) > 300 or any(ord(c) < 32 for c in q):
        raise ValueError("invalid query")
    obj, first = _get("esearch", {"db":"pubmed", "term":q.strip(), "retmax":5, "retmode":"json"}, transport)
    result = obj.get("esearchresult")
    ids = result.get("idlist") if isinstance(result, dict) else None
    if not isinstance(ids, list) or len(ids) > 5 or any(not isinstance(i, str) or not PMID.fullmatch(i) for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("invalid PMID list")
    rows, hashes = [], [first]
    if ids:
        obj, second = _get("esummary", {"db":"pubmed", "id":",".join(ids), "retmode":"json"}, transport)
        hashes.append(second)
        result = obj.get("result")
        if not isinstance(result, dict):
            raise ValueError("invalid metadata")
        for uid in ids:
            item = result.get(uid)
            if not isinstance(item, dict) or item.get("uid") != uid:
                continue
            title = item.get("title")
            if not isinstance(title, str) or not title.strip() or len(title) > 2000:
                continue
            identifiers = item.get("articleids")
            doi = None
            if isinstance(identifiers, list):
                for ident in identifiers:
                    if isinstance(ident, dict) and ident.get("idtype") == "doi":
                        val = ident.get("value")
                        if isinstance(val, str) and DOI.fullmatch(val):
                            doi = val.lower()
                            break
            rows.append({"pmid":uid, "doi":doi, "title":title,
                         "journal":str(item.get("fulljournalname") or "")[:300],
                         "published":str(item.get("pubdate") or "")[:100],
                         "url":"https://pubmed.ncbi.nlm.nih.gov/" + uid + "/"})
    return {"state":"metadata", "source":"PubMed", "items":rows,
            "response_sha256":hashes, "full_text_verified":False, "saved":False}
