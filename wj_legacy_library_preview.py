"""Offline read-only preflight for a legacy Library folder, no import or writes."""
import hashlib
import json
import re
from pathlib import Path
from tooling.windows_member import ordinary_stat, validate_name, key, MemberIndex

MAX_MANIFEST = 16 * 1024 * 1024
MAX_FILES = 10000
MAX_TOTAL = 16 * 1024**3
SHA = re.compile(r"[0-9a-f]{64}")


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate manifest field")
        result[key] = value
    return result


def _regular(path, directory=False):
    if not ordinary_stat(path.lstat()) or (not path.is_dir() if directory else not path.is_file()):
        raise ValueError("Unsafe legacy input")


def _manifest(path):
    _regular(path)
    with path.open("rb") as f:
        raw = f.read(MAX_MANIFEST + 1)
    if len(raw) > MAX_MANIFEST:
        raise ValueError("Manifest exceeds review budget")
    rows = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_pairs)
    if not isinstance(rows, list) or len(rows) > MAX_FILES:
        raise ValueError("Unsupported legacy manifest")
    return rows, hashlib.sha256(raw).hexdigest()


def preview(folder):
    """Return private metadata only. Caller must not upload or log this report."""
    root = Path(folder).absolute()
    for p in (*reversed(root.parents), root):
        _regular(p, directory=True)
    files, files_hash = _manifest(root / "files.json")
    notes, notes_hash = _manifest(root / "notes.json")
    originals = root / "files"
    _regular(originals, directory=True)
    # Inspect actual directory entries before resolving any manifest filename.
    # On Windows, lookup alone can silently select a differently cased member.
    actual, actual_index = {}, MemberIndex()
    for p in originals.iterdir():
        if len(actual) >= MAX_FILES:
            raise ValueError("Legacy directory exceeds review budget")
        actual_index.add(p.name)
        _regular(p)
        actual[p.name] = p
    seen, declared, hashes, total, result = set(), set(), set(), 0, []
    for row in files:
        if not isinstance(row, dict):
            raise ValueError("Invalid file record")
        name, sha, size = (row.get(k) for k in ("name", "sha", "size"))
        if not isinstance(name, str) or len(validate_name(name)) != 1 or key(name) in seen:
            raise ValueError("Unsafe or duplicate filename")
        if not isinstance(sha, str) or not SHA.fullmatch(sha) or type(size) is not int or size < 0:
            raise ValueError("Invalid file identity")
        total += size
        if total > MAX_TOTAL:
            raise ValueError("Legacy review budget exceeded")
        seen.add(key(name))
        declared.add(name)
        hashes.add(sha)
        if name not in actual:
            raise ValueError('Legacy original missing or filename spelling differs')
        p = actual[name]
        _regular(p)
        h, n = hashlib.sha256(), 0
        with p.open("rb") as f:
            for block in iter(lambda: f.read(1024*1024), b""):
                n += len(block)
                if n > size:
                    raise ValueError("Legacy file size mismatch")
                h.update(block)
        if n != size or h.hexdigest() != sha:
            raise ValueError("Legacy original integrity mismatch")
        result.append({"name":name,"sha256":sha,"size":size})
    extra = sorted(set(actual) - declared)
    ids, unresolved = set(), []
    for row in notes:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"] or row["id"] in ids:
            raise ValueError("Invalid or duplicate note identity")
        ids.add(row["id"])
        refs = row.get("attachments", [])
        if not isinstance(refs, list) or any(not isinstance(x,str) for x in refs):
            raise ValueError("Unsupported note attachment format")
        primary = row.get("file_id")
        if primary is not None and not isinstance(primary, str):
            raise ValueError("Unsupported primary attachment reference")
        if primary:
            refs = [*refs, primary]
        if any(not isinstance(x,str) or x not in hashes for x in refs):
            unresolved.append(row["id"])
    return {"schema":"wj.legacy-library-preview/1","files_manifest_sha256":files_hash,
            "notes_manifest_sha256":notes_hash,"files":result,"note_count":len(notes),
            "extra_originals":extra,"unresolved_notes":unresolved,
            "state":"requires-review" if extra or unresolved else "integrity-preview-only",
            "imported":False,"changed":False,"activation_authorized":False}
