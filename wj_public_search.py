"""Combine public metadata providers without private context or fabricated links."""
from wj_context_assistant import public_search
from wj_pubmed_search import search_pubmed

def search(request, *, crossref=public_search, pubmed=search_pubmed):
    if type(request) is not dict or set(request) != {"public_query", "confirmed", "provider"} or request["confirmed"] is not True:
        raise PermissionError("请确认公开检索词")
    provider = request["provider"]
    if provider not in ("both", "crossref", "pubmed"):
        raise ValueError("无效的检索来源")
    q = request["public_query"]
    if not isinstance(q, str) or not q.strip() or len(q.encode("utf-8")) > 300 or any(ord(c) < 32 for c in q):
        raise ValueError("无效的公开检索词")
    selected = [(name, fn) for name, fn in (("crossref", crossref), ("pubmed", pubmed)) if provider in ("both", name)]
    results, status, rows = [], {}, []
    by_doi = {}
    for name, fn in selected:
        try:
            response = fn({"public_query": q, "confirmed": True})
            if response.get("state") != "metadata" or not isinstance(response.get("items"), list):
                raise ValueError("invalid provider response")
            status[name] = "ok"
        except (OSError, ValueError, TimeoutError):
            status[name] = "unavailable"
            continue
        results.append({"provider": name, "response_sha256": response.get("response_sha256")})
        for raw in response["items"]:
            row = dict(raw)
            doi = row.get("doi")
            key = doi.lower() if isinstance(doi, str) and doi else None
            if key and key in by_doi:
                existing = by_doi[key]
                existing["records"].append({"provider": name, "metadata": row})
            else:
                existing = {"title": row["title"], "doi": doi, "records": [{"provider": name, "metadata": row}]}
                rows.append(existing)
                if key:
                    by_doi[key] = existing
    return {"state": "metadata" if results else "unavailable", "providers": status,
            "provenance": results, "items": rows, "full_text_verified": False, "saved": False}
