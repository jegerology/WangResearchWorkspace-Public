"""Bounded, offline, derived text index. Originals and note history are immutable here."""
from pathlib import Path
from wj_core import asset_path
from wj_original_read import verified_open, identity
import os

TEXT = {".txt", ".md", ".csv", ".tsv", ".json", ".py", ".sh", ".r",
        ".inp", ".mdp", ".pml", ".xvg", ".fasta", ".faa", ".fa"}
PDF_MAX = 20 * 1024 * 1024
TEXT_MAX = 10 * 1024 * 1024
RUN_MAX = 128 * 1024 * 1024
ITEM_MAX = 100
PAGE_MAX = 100
CHAR_MAX = 3000000


def coverage(store):
    with store.connect() as c:
        total, indexed = c.execute("SELECT count(*),coalesce(sum(length(coalesce(text_content,''))>0),0) FROM files").fetchone()
        notes = c.execute("SELECT count(*) FROM notes").fetchone()[0]
        categories = c.execute("SELECT count(DISTINCT category) FROM notes").fetchone()[0]
    return {"files": total, "with_extracted_text": indexed, "without_extracted_text": total-indexed,
            "notes": notes, "note_categories": categories, "semantic_index": False, "ocr": False}


def _extract(stream, suffix):
    if suffix in TEXT:
        data = stream.read(TEXT_MAX + 1)
        if len(data) > TEXT_MAX:
            return None
        try:
            value = data.decode("utf-8-sig")
        except UnicodeError:
            return None
        return value if len(value) <= CHAR_MAX and "\0" not in value and value.strip() else None
    # Local parser only. Scanned/encrypted/unsupported PDFs remain original-only.
    # Size/page caps are not a security sandbox or a decompression memory bound.
    try:
        from pypdf import PdfReader
        reader = PdfReader(stream, strict=True)
        if reader.is_encrypted or len(reader.pages) > PAGE_MAX:
            return None
        chunks, count = [], 0
        for page in reader.pages:
            text = page.extract_text() or ""
            count += len(text) + 1
            if count > CHAR_MAX:
                return None
            chunks.append(text)
        value = "\n".join(chunks)
        return value if value.strip() and "\0" not in value else None
    except (ImportError, ValueError, OSError, RuntimeError, KeyError, TypeError, OverflowError):
        return None
    except Exception:
        # Parser exceptions differ by supported dependency version.
        # Never mark a failed extraction as indexed.
        return None


ATTEMPTS = "wj_index_attempts_v1"
DDL = """CREATE TABLE IF NOT EXISTS wj_index_attempts_v1 (
    file_id TEXT PRIMARY KEY, sha TEXT NOT NULL, name TEXT NOT NULL,
    size INTEGER NOT NULL, status TEXT NOT NULL
        CHECK(status IN ('unsupported-type','size-limit','no-extracted-text'))
)"""
PENDING = """FROM files f WHERE coalesce(f.text_content,'')=''
    AND NOT EXISTS (SELECT 1 FROM wj_index_attempts_v1 a
        WHERE a.file_id=f.id AND a.sha=f.sha AND a.name=f.name AND a.size=f.size)"""


def _status(c):
    pending = c.execute("SELECT count(*) "+PENDING).fetchone()[0]
    counts = dict(c.execute("""SELECT a.status,count(*) FROM wj_index_attempts_v1 a
        JOIN files f ON f.id=a.file_id AND f.sha=a.sha AND f.name=a.name AND f.size=a.size
        WHERE coalesce(f.text_content,'')='' GROUP BY a.status"""))
    return {"pending": pending, "original_only": sum(counts.values()), "reasons": counts}


def index_status(store):
    """Read-only coverage; absent attempt table means no batches have run."""
    with store.connect() as c:
        c.execute("BEGIN")
        exists = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (ATTEMPTS,)).fetchone()
        if exists:
            result = _status(c)
        else:
            result = {"pending": c.execute("SELECT count(*) FROM files WHERE coalesce(text_content,'')=''").fetchone()[0],
                      "original_only": 0, "reasons": {}}
        total, indexed = c.execute("SELECT count(*),coalesce(sum(length(coalesce(text_content,''))>0),0) FROM files").fetchone()
        note_count, categories = c.execute("SELECT count(*),count(DISTINCT category) FROM notes").fetchone()
    return {**result, "files": total, "with_extracted_text": indexed,
            "without_extracted_text": total-indexed, "notes": note_count,
            "note_categories": categories, "semantic_index": False, "ocr": False}


def rebuild_missing(store, *, confirmed=False, retry=False):
    """One atomic batch. Persist terminal non-extractions to avoid starvation.

    Retry explicitly clears non-extraction records; existing text never overwritten.
    Integrity failure on a file opened for extraction aborts the batch.
    Unsupported and oversized files are not opened. Counts describe extraction
    only. Use backup verification to check all registered originals.
    """
    if confirmed is not True:
        raise PermissionError("Explicit local indexing confirmation required")
    if type(retry) is not bool:
        raise ValueError("Invalid retry request")
    scanned = indexed = unavailable = used = 0
    budget_limited = False
    with store.lock, store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute(DDL)
        if retry:
            c.execute("DELETE FROM wj_index_attempts_v1")
        # Delete stale derived attempts, not original catalog entries.
        c.execute("""DELETE FROM wj_index_attempts_v1 WHERE NOT EXISTS
            (SELECT 1 FROM files f WHERE f.id=wj_index_attempts_v1.file_id AND f.sha=wj_index_attempts_v1.sha
             AND f.name=wj_index_attempts_v1.name AND f.size=wj_index_attempts_v1.size
             AND coalesce(f.text_content,'')='')""")
        rows = c.execute("SELECT f.id,f.name,f.sha,f.size "+PENDING+" ORDER BY f.id LIMIT ?",
                         (ITEM_MAX+1,)).fetchall()
        if len(rows) > ITEM_MAX:
            budget_limited = True

        def mark(row, status):
            c.execute("""INSERT INTO wj_index_attempts_v1 VALUES(?,?,?,?,?)
                ON CONFLICT(file_id) DO UPDATE SET sha=excluded.sha,
                name=excluded.name,size=excluded.size,status=excluded.status""", (row[0], row[2], row[1], row[3], status))

        for row in rows[:ITEM_MAX]:
            fid, name, sha, size = tuple(row)
            suffix = Path(name).suffix.lower()
            if suffix not in TEXT and suffix != ".pdf":
                mark(row, "unsupported-type")
                unavailable += 1
                continue
            cap = PDF_MAX if suffix == ".pdf" else TEXT_MAX
            if type(size) is not int or size <= 0 or size > cap:
                mark(row, "size-limit")
                unavailable += 1
                continue
            if used + size > RUN_MAX:
                budget_limited = True
                break  # pending row stays pending; next batch can process it
            path = asset_path(store.dir, sha, name)
            with verified_open(path, sha, size) as raw:
                before = identity(os.fstat(raw.fileno()))
                value = _extract(raw, suffix)
                if (identity(os.fstat(raw.fileno())) != before or
                        identity(path.lstat()) != before):
                    raise ValueError("Original changed during local indexing")
            used += size
            scanned += 1
            if not value:
                mark(row, "no-extracted-text")
                unavailable += 1
                continue
            n = c.execute("UPDATE files SET text_content=? WHERE id=? AND sha=? AND coalesce(text_content,'')=''",
                          (value, fid, sha)).rowcount
            if n != 1:
                raise ValueError("Index source changed")
            indexed += 1
    return {**index_status(store), "newly_indexed": indexed, "attempted": scanned,
            "unavailable_in_batch": unavailable, "budget_limited": budget_limited}
