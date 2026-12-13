"""Read-only catalog search and duplicate nominations. No automatic merge or writes."""
import re
import sqlite3
import unicodedata
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from wj_knowledge_store import canonical, digest, revision_id, metadata, text, Conflict

MAX_ITEMS = 1000
MAX_BYTES = 16_000_000
MAX_QUERY = 200

def normalized(s):
    # Normalization is ONLY for search. It never changes saved bytes or identity.
    return unicodedata.normalize("NFKC", s).casefold()

def tokens(s):
    words = re.findall(r"[\w]+", normalized(s), re.UNICODE)
    out = set()
    for word in words:
        # Character bigrams support Chinese substrings without external models.
        out.add(word)
        out.update(word[i:i+2] for i in range(len(word)-1))
    return out

def catalog(db):
    import json
    path = Path(db).resolve()
    if not path.is_file():
        raise ValueError("catalog does not exist")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=5)) as c:
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        rows = c.execute("""SELECT o.id,o.source,o.slug,o.working,o.generation,r.envelope,r.body_sha,
            length(b.content) AS size FROM kc_objects o
            LEFT JOIN kc_revisions r ON r.id=o.working AND r.object_id=o.id
            LEFT JOIN kc_blobs b ON b.sha=r.body_sha
            WHERE o.working IS NOT NULL ORDER BY o.id LIMIT ?""", (MAX_ITEMS+1,)).fetchall()
        if len(rows)>MAX_ITEMS:
            raise ValueError("catalog exceeds prototype item budget; partition required")
        total = 0
        items = []
        for r in rows:
            if r["size"] is None or r["envelope"] is None:
                raise Conflict("missing catalog revision")
            e = json.loads(r["envelope"])
            if revision_id(e)!=r["working"] or e["body_sha"]!=r["body_sha"] or type(e["deleted"]) is not bool:
                raise Conflict("invalid catalog revision")
            if e["deleted"]:
                continue
            total += r["size"]
            if total>MAX_BYTES:
                raise ValueError("catalog exceeds prototype text budget; partition required")
            b = c.execute("SELECT content FROM kc_blobs WHERE sha=?", (r["body_sha"],)).fetchone()[0]
            if digest(text(b))!=r["body_sha"]:
                raise Conflict("damaged catalog body")
            m = metadata(e["meta"])
            items.append(dict(id=r["id"], source=r["source"], slug=r["slug"], revision=r["working"],
                              generation=r["generation"], body=b, sha=r["body_sha"], **m))
        return items

def search(db, query, *, category=None, limit=20):
    if not isinstance(query,str) or not query.strip() or len(query)>MAX_QUERY or "\0" in query:
        raise ValueError("invalid query")
    if type(limit) is not int or not 1<=limit<=100:
        raise ValueError("invalid result limit")
    q = normalized(query.strip())
    items = [i for i in catalog(db) if category is None or i["category"]==category]
    # In-memory derived index only. FTS5 is optional in some SQLite distributions.
    scores = {}
    engine = "literal"
    if len(q)>=3:
        with closing(sqlite3.connect(":memory:")) as c:
            try:
                c.execute("CREATE VIRTUAL TABLE docs USING fts5(id UNINDEXED,title,body,tokenize='trigram')")
            except sqlite3.OperationalError:
                pass
            else:
                c.executemany("INSERT INTO docs VALUES(?,?,?)",
                              [(i["id"],normalized(i["title"]),normalized(i["body"].decode())) for i in items])
                # Quote the whole input: no FTS operators supplied by the user.
                expr = '"' + q.replace('"','""') + '"'
                for oid,rank in c.execute("SELECT id,bm25(docs,0,4,1) FROM docs WHERE docs MATCH ?", (expr,)):
                    scores[oid] = -rank
                engine = "fts5-trigram+literal"
    results = []
    for i in items:
        body = i["body"].decode()
        title = normalized(i["title"])
        value = normalized(body)
        if q not in title and q not in value and i["id"] not in scores:
            continue
        # Snippet is original text, not the normalized index.
        pos = body.casefold().find(query.strip().casefold())
        start = max(0,pos-80) if pos>=0 else 0
        results.append(dict(id=i["id"],revision=i["revision"],title=i["title"],category=i["category"],
                            source=i["source"],snippet=body[start:start+300],score=4*(q in title)+(q in value)+scores.get(i["id"],0)))
    results.sort(key=lambda x:(-x["score"],x["id"]))
    return {"engine":engine,"items":results[:limit],"total":len(results)}

def duplicate_candidates(db, *, threshold=.75, max_pairs=100):
    if type(threshold) not in (float,int) or not .5<=threshold<=1 or type(max_pairs) is not int or not 1<=max_pairs<=1000:
        raise ValueError("invalid candidate limits")
    items = catalog(db)
    groups = defaultdict(list)
    for i in items:
        groups[(i["sha"],i["body"])].append((i["id"],i["revision"]))
    exact = [v for v in groups.values() if len(v)>1]
    # Bounded lexical similarity, NOT semantic embedding or scientific equivalence.
    # Restrict each candidate comparison to a bounded text prefix, disclose it.
    features = [tokens(i["title"]+" "+i["body"].decode()[:4000]) for i in items]
    near = []
    for a in range(len(items)):
        for b in range(a+1,len(items)):
            if items[a]["body"]==items[b]["body"]:
                continue
            union = features[a]|features[b]
            score = len(features[a]&features[b])/len(union) if union else 0
            if score>=threshold:
                near.append((score,items[a]["id"],items[b]["id"],items[a]["revision"],items[b]["revision"]))
    near.sort(key=lambda x:(-x[0],x[1],x[2]))
    return {"exact":exact,"lexical_candidates":near[:max_pairs],"total_lexical":len(near),
            "method":"Jaccard of normalized word/character bigrams, first 4000 characters; suggestions only"}
