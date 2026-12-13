"""Local, opt-in migration of a supported flat historical Library snapshot.

No network, no automatic association, no writes to the input or existing workspace.
Unsupported shapes fail closed; keep original assets and use native backup for history.
"""
import argparse
from contextlib import closing
import base64
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

from wj_legacy_library_preview import preview, _manifest, _regular, MAX_MANIFEST
from wj_core import (asset_path, file_sha, workspace_restore, DB_MEMBER,
                     META_MEMBER, RESTORE_PENDING, _database_assets)
from wj_backup_guard import inventory

META_KEY = "wj_legacy_library_import_v1"
REQUIRED = {"id", "title", "category", "kind", "body", "updated", "version"}
TEXT = {"id", "title", "category", "kind", "body", "updated", "status", "source",
        "code", "ext", "file", "file_id", "editor", "change"}
OPTIONAL = TEXT | {"version", "page", "attachments"}


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _read_manifest(root, name, expected):
    path = root / name
    rows, digest = _manifest(path)
    with path.open("rb") as f:
        raw = f.read(MAX_MANIFEST + 1)
    if len(raw) > MAX_MANIFEST or hashlib.sha256(raw).hexdigest() != digest or digest != expected:
        raise ValueError("Manifest changed during review")
    return rows, raw


def _review(source):
    from app import MAX_FILE, TYPES, safe_name
    root = Path(source).expanduser().absolute()
    report = preview(root)
    # No hidden root files or unhandled history documents are discarded.
    if {p.name for p in root.iterdir()} != {"files", "files.json", "notes.json"}:
        raise ValueError("Unsupported Library layout; keep all originals")
    if report["state"] != "integrity-preview-only":
        raise ValueError("Unlisted originals or unresolved references")
    files, files_raw = _read_manifest(root, "files.json", report["files_manifest_sha256"])
    notes, notes_raw = _read_manifest(root, "notes.json", report["notes_manifest_sha256"])
    catalog = {}
    for item in report["files"]:
        name, sha, size = item["name"], item["sha256"], item["size"]
        # Historical references are SHA IDs. Multiple names with a shared
        # SHA are ambiguous in this format, not permission to discard an alias.
        if sha in catalog or safe_name(name) != name or Path(name).suffix.lower() not in TYPES or not 0 < size <= MAX_FILE:
            raise ValueError("Unsupported or ambiguous original identity")
        catalog[sha] = item
    for note in notes:
        if not REQUIRED <= note.keys() or not note.keys() <= OPTIONAL:
            raise ValueError("Unsupported note fields; no migration")
        if any(type(note[k]) is not str for k in TEXT & note.keys()):
            raise ValueError("Unsupported note text field")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", note["id"]):
            raise ValueError("Unsupported historical note identity")
        if note.get("ext") and not re.fullmatch(r"[A-Za-z0-9]{1,10}", note["ext"]):
            raise ValueError("Unsupported code extension")
        if not note["title"].strip() or not note["updated"].strip():
            raise ValueError("Missing note title or update identity")
        if type(note["version"]) is not int or note["version"] != 1:
            raise ValueError("Historical revisions not represented; use a verified native backup")
        if "page" in note and (type(note["page"]) is not int or note["page"] < 0):
            raise ValueError("Invalid note page")
        refs = note.get("attachments", [])
        if len(refs) > 100 or len(set(refs)) != len(refs):
            raise ValueError("Unsupported attachment list")
        if note.get("file") and (not note.get("file_id") or
                catalog[note["file_id"]]["name"] != note["file"]):
            raise ValueError("Unmapped historical filename")
    return root, report, notes, files_raw, notes_raw


def plan(source):
    _, report, notes, _, _ = _review(source)
    return {"schema": "wj.legacy-library-migration-plan/1",
            "plan_sha256": _digest(report), "files": len(report["files"]),
            "notes": len(notes), "bytes": sum(r["size"] for r in report["files"]),
            "state": "ready-for-explicit-confirmation",
            "source_changed": False, "activated": False}


def _verify_copy(root, report, notes, files_raw, notes_raw, target, expected, *, pending=False):
    """Read-only check of a closed, fresh migration, not a live edited workspace."""
    target = Path(target).expanduser().absolute()
    for p in (*reversed(target.parents), target):
        _regular(p, directory=True)
    if (target.resolve().is_relative_to(root.resolve()) or
            root.resolve().is_relative_to(target.resolve())):
        raise ValueError("Workspace must be independent of source")
    if pending:
        _regular(target / RESTORE_PENDING)
    elif (target / RESTORE_PENDING).exists() or (target / RESTORE_PENDING).is_symlink():
        raise ValueError("Restore incomplete")
    db, meta = target / DB_MEMBER, target / META_MEMBER
    for p in (db.parent, meta.parent):
        _regular(p, directory=True)
    for p in (db, meta):
        _regular(p)
    # immutable=1 is safe only for a closed snapshot with no pending journal.
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(db) + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise ValueError("Close workspace before verification; journal present")
    before = inventory(target)
    db_hash = file_sha(db)
    workspace_meta = json.loads(meta.read_text(encoding="utf-8"))
    wid = workspace_meta.get("id")
    if workspace_meta.get("format") != 13 or not isinstance(wid, str) or not wid:
        raise ValueError("Invalid workspace identity")
    expected_files = {row["sha256"]: (row["name"], row["sha256"], row["size"])
                      for row in report["files"]}
    expected_notes = {row["id"]: row for row in notes}
    _database_assets(db)
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True)) as c:
        c.execute("PRAGMA trusted_schema=OFF")
        indexed = c.execute("SELECT count(*) FROM files WHERE length(coalesce(text_content,''))>0").fetchone()[0]
        actual_files = {row[0]: tuple(row[1:]) for row in
                        c.execute("SELECT id,name,sha,size FROM files")}
        if actual_files != expected_files:
            raise ValueError("Migrated catalog differs")
        actual_notes = {}
        for nid, payload, title, category, kind, body, version, updated in c.execute(
                "SELECT id,payload,title,category,kind,body,version,updated FROM notes"):
            n = json.loads(payload)
            if (nid != n["id"] or (title, category, kind, body, version, updated) !=
                    (n["title"], n["category"], n["kind"], n["body"]+"\n"+n.get("code","")+"\n"+n.get("source",""), n["version"], n["updated"])):
                raise ValueError("Migrated note index differs")
            actual_notes[nid] = n
        if actual_notes != expected_notes or c.execute("SELECT count(*) FROM revisions").fetchone()[0]:
            raise ValueError("Migrated note or history differs")
        row = c.execute("SELECT value FROM meta WHERE key=?", (META_KEY,)).fetchone()
        if row is None:
            raise ValueError("Missing migration receipt")
        receipt = json.loads(row[0])
        expected_receipt = {"schema": META_KEY, "plan_sha256": expected,
                            "file_ids": {sha: sha for sha in expected_files},
                            "files_manifest": base64.b64encode(files_raw).decode("ascii"),
                            "notes_manifest": base64.b64encode(notes_raw).decode("ascii")}
        if receipt != expected_receipt:
            raise ValueError("Migration receipt differs")
    actual_assets = set()
    for sha, (name, _, size) in expected_files.items():
        p = asset_path(target, sha, name)
        _regular(p)
        if p.stat().st_size != size or file_sha(p) != sha:
            raise ValueError("Migrated original bytes differ")
        actual_assets.add(p.relative_to(target).as_posix())
    library_files = {name for name, value in before.items()
                     if name.startswith("library/") and value is not None and not value[0]}
    if library_files != actual_assets:
        raise ValueError("Unexpected migrated originals")
    if inventory(target) != before or file_sha(db) != db_hash:
        raise ValueError("Workspace changed during verification")
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(db) + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise ValueError("Workspace opened during verification")
    return {"state": "verified-unassociated", "workspace_id": wid,
            "plan_sha256": expected, "files": len(expected_files),
            "notes": len(expected_notes), "with_extracted_text": indexed,
            "without_extracted_text": len(expected_files)-indexed, "activated": False}


def verify(source, destination, *, expected):
    """Verify exact initial migration against the original confirmed source."""
    root, report, notes, files_raw, notes_raw = _review(source)
    if expected != _digest(report):
        raise ValueError("Source differs from confirmed plan")
    result = _verify_copy(root, report, notes, files_raw, notes_raw, destination, expected)
    if _digest(_review(root)[1]) != expected:
        raise ValueError("Source changed during verification")
    return result


def migrate(source, destination, *, expected, confirmed=False):
    if confirmed is not True:
        raise PermissionError("Explicit migration confirmation required")
    from app import Store, APP_HOME
    root, report, notes, files_raw, notes_raw = _review(source)
    if expected != _digest(report):
        raise ValueError("Source differs from confirmed plan")
    target = Path(destination).expanduser().absolute()
    if target.exists() or target.is_symlink():
        raise FileExistsError("Select a new destination; existing workspace untouched")
    if target.name in (".", "..") or not target.parent.is_dir():
        raise ValueError("Select a new directory under an existing parent")
    for p in (*reversed(target.parent.parents), target.parent):
        _regular(p, directory=True)
    target = target.parent.resolve() / target.name
    if (target.is_relative_to(root.resolve()) or target.is_relative_to(APP_HOME.resolve())
            or root.resolve().is_relative_to(target)):
        raise ValueError("Destination must be independent of source and program")

    # All mutation is on an owned staging workspace. The existing verified
    # backup/restore path publishes the final independent copy with a pending marker.
    with tempfile.TemporaryDirectory(prefix=".wj-legacy-copy-", dir=target.parent) as tmp:
        area = Path(tmp)
        store = Store(area / "workspace")
        mapping = {}
        for row in report["files"]:
            original = root / "files" / row["name"]
            _regular(original)
            with original.open("rb") as stream:
                item = store.import_file(row["name"], stream, row["size"], index_text=False)
            actual = store.file_row(item["id"])
            if (actual is None or actual["sha"] != row["sha256"] or
                    actual["size"] != row["size"] or actual["name"] != row["name"]):
                raise ValueError("Staged original identity differs")
            # Preserve original SHA file IDs, rather than rewriting note references.
            with store.connect() as c:
                changed = c.execute("UPDATE files SET id=? WHERE id=?",
                    (row["sha256"], item["id"])).rowcount
                if changed != 1:
                    raise ValueError("Staged file mapping failed")
            mapping[row["sha256"]] = row["sha256"]
            if file_sha(asset_path(store.dir, row["sha256"], row["name"])) != row["sha256"]:
                raise ValueError("Staged original bytes differ")
        with store.lock, store.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            for note in notes:
                if c.execute("SELECT 1 FROM notes WHERE id=?", (note["id"],)).fetchone():
                    raise ValueError("Unexpected note collision")
                store._put(c, note)
            # Preserve original manifest bytes including BOM/formatting and all
            # file metadata, inside the private workspace database, never logs.
            evidence = {"schema": META_KEY, "plan_sha256": expected, "file_ids": mapping,
                "files_manifest": base64.b64encode(files_raw).decode("ascii"),
                "notes_manifest": base64.b64encode(notes_raw).decode("ascii")}
            c.execute("INSERT INTO meta(key,value) VALUES(?,?)",
                      (META_KEY, json.dumps(evidence, ensure_ascii=False)))
        for note in notes:
            if store.get_note(note["id"]) != note or store.history(note["id"]):
                raise ValueError("Staged note differs")
        if _digest(_review(root)[1]) != expected:
            raise ValueError("Source changed during migration; no destination published")
        # Indexing is derived, local and bounded; keep unsupported originals.
        from wj_local_index import rebuild_missing
        rebuild_missing(store, confirmed=True)
        backup = area / "verified.zip"
        store.backup(backup)
        result = None
        def validate_pending(directory):
            nonlocal result
            result = _verify_copy(root, report, notes, files_raw, notes_raw,
                                  directory, expected, pending=True)
            if _digest(_review(root)[1]) != expected:
                raise ValueError("Source changed during restore")
        workspace_restore(backup, target, before_publish=validate_pending)
    return {**result, "state": "migrated-unassociated", "verified": True,
            "source_changed": False}


def main():
    p = argparse.ArgumentParser(description="Offline supported Library snapshot migration")
    p.add_argument("source")
    destination = p.add_mutually_exclusive_group()
    destination.add_argument("--destination")
    destination.add_argument("--verify-destination")
    p.add_argument("--expected")
    p.add_argument("--confirm", action="store_true")
    a = p.parse_args()
    try:
        if a.destination:
            result = migrate(a.source, a.destination, expected=a.expected, confirmed=a.confirm)
        elif a.verify_destination:
            if a.confirm or not a.expected:
                p.error("Verification requires --expected without --confirm")
            result = verify(a.source, a.verify_destination, expected=a.expected)
        elif a.confirm or a.expected:
            p.error("Confirmation is only for an explicit new destination")
        else:
            result = plan(a.source)
    except (ValueError, OSError, sqlite3.Error):
        # Do not print paths, filenames, note text or raw exception details.
        print("Migration or verification blocked. Keep originals and any recovered copy; do not associate it.", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
