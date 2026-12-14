"""Create and independently verify the Windows candidate ZIP."""
import argparse
import hashlib
import json
import re
import stat
from pathlib import Path, PurePosixPath
from zipfile import ZipFile, ZIP_DEFLATED
from wj_upgrade import APP_VERSION, compatibility_manifest
from tooling.windows_member import MemberIndex, ordinary_stat, regular_zip_member, validate_name

APP_FILES = {"Wang.exe", "README.md", "THIRD_PARTY_NOTICES.txt", "选择工作目录.bat"}
ASSETS = {"app.js", "index.html", "style.css", "recovery.html", "recovery.js", "recovery.css",
          "literature.html", "literature.js", "literature.css", "context-assistant.js", "context-assistant.css",
          "ui-preferences.js", "ui-preferences.css", "zotero-local.js",
          "wj-attachment-input.js", "wj-attachment-input.css"}
REQUIRED = {*(f"Wang/{x}" for x in APP_FILES), *(f"Wang/_internal/assets/{x}" for x in ASSETS)}
# PyInstaller frozen runtime has variable dependency filenames: accept only its
# independently inventoried build output, never arbitrary additions to _internal.
# This manifest is generated before any staging-tree exposure and later compared
# byte-for-byte to ZIP members. Unexpected personal files must not be admitted.

FORBIDDEN_DIRS = {"library", "database", "workspace", "workspaces", "backups", "logs", ".git"}
FORBIDDEN_SUFFIXES = {".db", ".sqlite", ".sqlite3", ".db-wal", ".db-shm", ".pdf", ".gguf", ".onnx",
                      ".safetensors", ".key", ".pem", ".pfx"}


def sha256(contents):
    h = hashlib.sha256()
    for block in iter(lambda: contents.read(1024 * 1024), b""):
        h.update(block)
    return h.hexdigest()


def approved(name, internal_allowlist=None):
    validate_name(name)
    path = PurePosixPath(name)
    parts = path.parts
    if (len(parts) < 2 or parts[0] != "Wang" or path.as_posix() != name or "\\" in name
            or any(x in {"..", "."} or ":" in x for x in parts)):
        raise ValueError(f"Invalid member: {name}")
    folded = tuple(x.casefold() for x in parts)
    if (any(x in FORBIDDEN_DIRS or x.startswith(".env") for x in folded)
            or path.suffix.casefold() in FORBIDDEN_SUFFIXES):
        raise ValueError(f"Excluded member: {name}")
    if len(parts) == 2:
        if parts[1] not in APP_FILES:
            raise ValueError(f"Non-allowlisted app file: {name}")
    elif parts[1] != "_internal" or len(parts) < 3:
        raise ValueError(f"Non-allowlisted app resource: {name}")
    elif parts[2] == "assets":
        if len(parts) != 4 or parts[3] not in ASSETS:
            raise ValueError(f"Non-allowlisted app resource: {name}")
    elif internal_allowlist is None or name not in internal_allowlist:
        raise ValueError(f"Unregistered internal member: {name}")
    return name


def staged(root, internal_allowlist=None):
    if root.name != 'Wang' or not root.is_dir() or not ordinary_stat(root.lstat()):
        raise ValueError("Expected ordinary staging root named Wang")
    result = {}
    unique = MemberIndex()
    stack = list(root.iterdir())
    while stack:
        p = stack.pop()
        status = p.lstat()
        if not ordinary_stat(status):
            raise ValueError("Non-ordinary file or reparse point in staging tree")
        name = p.relative_to(root.parent).as_posix()
        validate_name(name)
        if stat.S_ISDIR(status.st_mode):
            stack.extend(p.iterdir())
            continue
        name = approved(name, internal_allowlist)
        unique.add(name)
        result[name] = p
    if not REQUIRED <= result.keys():
        raise ValueError("Required candidate files missing")
    return result


def build(root, target, provenance):
    source_commit=provenance.get("source_commit")
    if not isinstance(source_commit,str) or not re.fullmatch("[0-9a-f]{40}",source_commit):
        raise ValueError("A full checkout commit SHA is required")
    internal_allowlist = provenance.get("internal_allowlist")
    if internal_allowlist is not None:
        if not isinstance(internal_allowlist, list) or any(not isinstance(x, str) for x in internal_allowlist) or len(internal_allowlist) != len(set(internal_allowlist)):
            raise ValueError("Invalid internal allowlist")
        internal_allowlist = set(internal_allowlist)
    files = staged(root, internal_allowlist)
    if internal_allowlist is not None and internal_allowlist != {n for n in files if n.startswith("Wang/_internal/") and not n.startswith("Wang/_internal/assets/")}:
        raise ValueError("Internal dependency inventory is not exact")
    expected = {}
    for name, source in files.items():
        with source.open("rb") as contents:
            expected[name] = sha256(contents)
    if provenance.get("diagnostic_only") is True:
        internal_hashes = provenance.get("internal_hashes")
        if not isinstance(internal_hashes, dict) or internal_hashes != {n: expected[n] for n in (internal_allowlist or set())}:
            raise ValueError("COLLECT inventory byte hashes differ from staging")
        if provenance.get("collect_hashes") != expected:
            raise ValueError("Full COLLECT inventory differs from staging")
    with ZipFile(target, "w", ZIP_DEFLATED, compresslevel=6) as z:
        for name in sorted(files):
            z.write(files[name], name)
    actual = zip_inventory(target, internal_allowlist)
    if actual != expected:
        raise ValueError("ZIP payload is not the staged payload")
    with target.open("rb") as contents:
        digest = sha256(contents)
    target.with_suffix(".zip.sha256").write_text(f"{digest}  {target.name}\n", encoding="ascii")
    target.with_suffix(".manifest.json").write_text(
        json.dumps({"manifest_version": 2, "application_version": APP_VERSION, "source_sha": source_commit,
                    "file": target.name, "sha256": digest, "zip_sha256": digest,
                    "workspace_compatibility": compatibility_manifest(),
                    "files": actual, "provenance": provenance},
                   ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def zip_inventory(target, internal_allowlist=None):
    actual = {}
    unique = MemberIndex()
    with ZipFile(target) as z:
        for info in z.infolist():
            name = approved(regular_zip_member(info), internal_allowlist)
            unique.add(name)
            with z.open(info) as contents:
                actual[name] = sha256(contents)
    if not REQUIRED <= actual.keys():
        raise ValueError("Required ZIP files missing")
    return actual


def verify_extraction(root, target):
    manifest=json.loads(target.with_suffix(".manifest.json").read_text(encoding="utf-8"))
    internal_allowlist = manifest.get("provenance", {}).get("internal_allowlist")
    if internal_allowlist is not None:
        if not isinstance(internal_allowlist, list) or any(not isinstance(x, str) for x in internal_allowlist) or len(internal_allowlist) != len(set(internal_allowlist)):
            raise ValueError("Invalid internal allowlist")
        internal_allowlist = set(internal_allowlist)
    actual = {}
    for name, path in staged(root, internal_allowlist).items():
        with path.open("rb") as contents:
            actual[name] = sha256(contents)
    members=zip_inventory(target, internal_allowlist)
    if internal_allowlist is not None and internal_allowlist != {n for n in members if n.startswith("Wang/_internal/") and not n.startswith("Wang/_internal/assets/")}:
        raise ValueError("Internal dependency inventory is not exact")
    if actual != members:
        raise ValueError("Extracted candidate differs from ZIP")
    provenance = manifest.get("provenance", {})
    if provenance.get("diagnostic_only") is True:
        if provenance.get("internal_hashes") != {n: members[n] for n in (internal_allowlist or set())} or provenance.get("collect_hashes") != members:
            raise ValueError("COLLECT inventory byte hashes differ from ZIP")
    with target.open("rb") as archive:
        archive_digest=sha256(archive)
    checksum = target.with_suffix(".zip.sha256").read_text(encoding="ascii")
    if checksum != f"{archive_digest}  {target.name}\n":
        raise ValueError("Checksum sidecar differs from the candidate")
    if (manifest.get("manifest_version")!=2 or manifest.get("application_version")!=APP_VERSION
            or manifest.get("workspace_compatibility")!=compatibility_manifest()
            or manifest.get("file")!=target.name or manifest.get("zip_sha256")!=archive_digest
            or manifest.get("sha256")!=archive_digest or manifest.get("files")!=members
            or not re.fullmatch("[0-9a-f]{40}",str(manifest.get("source_sha","")))
            or manifest["source_sha"]!=manifest.get("provenance",{}).get("source_commit")):
        raise ValueError("Manifest metadata, schema or ZIP hash differs from the candidate")
    print(f"Verified {len(actual)} extracted files, including Wang.exe and app resources.")


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument("operation", choices=("build", "verify-extraction"))
    p.add_argument("root", type=Path)
    p.add_argument("zip", type=Path)
    p.add_argument("--provenance", type=Path)
    a = p.parse_args()
    if a.operation == "build":
        if a.provenance is None:
            p.error("build requires --provenance")
        provenance = json.loads(a.provenance.read_text(encoding="utf-8-sig"))
        if provenance.get("diagnostic_only") is not True:
            p.error("Only diagnostic builds are authorized until independent release approval")
        build(a.root, a.zip, provenance)
    else:
        verify_extraction(a.root, a.zip)
