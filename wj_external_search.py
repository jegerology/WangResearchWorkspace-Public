"""Bounded local lexical search of host-supplied authorized snapshots.

No disk traversal, persistent index, filesystem authorization or model call.
Host must supply fresh snapshots and revalidate grants/identity before display.
"""
import hashlib
import re
from wj_external_scope import lexical_candidate

MAX_SNAPSHOTS = 256
MAX_TEXT_BYTES = 65536

def search_snapshots(query, snapshots, *, roots, enabled=False, allow_drive_root=False, limit=8):
    if enabled is not True:
        return []
    if not isinstance(query, str) or not query.strip() or len(query.encode("utf-8")) > 256:
        raise ValueError("invalid query")
    if type(limit) is not int or not 1 <= limit <= 20 or not isinstance(snapshots, (list, tuple)) or len(snapshots) > MAX_SNAPSHOTS:
        raise ValueError("invalid search budget")
    terms = list(dict.fromkeys(re.findall(r"\w+", query.casefold())))
    if not terms or len(terms) > 12:
        raise ValueError("invalid query terms")
    hits = []
    for row in snapshots:
        if not isinstance(row, dict) or row.get("authorized") is not True:
            continue
        path, text, revision = (row.get(k) for k in ("path", "text", "revision"))
        if not lexical_candidate(path, roots, enabled=True, allow_drive_root=allow_drive_root):
            continue
        if not isinstance(text, str) or not isinstance(revision, str) or not revision or len(text.encode("utf-8")) > MAX_TEXT_BYTES:
            continue
        folded = text.casefold()
        score = sum(term in folded for term in terms)
        if score:
            # Return original lines, not casefolded offsets.
            line_no, quote = next(((i, line) for i, line in enumerate(text.splitlines(), 1)
                                   if any(term in line.casefold() for term in terms)), (0, ""))
            if not line_no:
                continue
            quote = quote[:500]
            hits.append({"path": path, "revision": revision, "line": line_no,
                         "quote": quote, "score": score,
                         "quote_sha256": hashlib.sha256(quote.encode("utf-8")).hexdigest(),
                         "requires_grant_recheck": True})
    return sorted(hits, key=lambda h: (-h["score"], h["path"].casefold(), h["line"]))[:limit]
