"""Export an explicitly approved source snapshot to a new PRIVATE staging folder.

No Git history, publication, upload, network, or private data copying by default.
The approval manifest must be created by independent per-file content reviewers.
"""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path, PurePosixPath
from tooling.public_source_guard import allowed

SHA = re.compile(r"[0-9a-f]{40}")
HASH = re.compile(r"[0-9a-f]{64}")
EXCLUDE = {"docs/ASSETS.md", "docs/UPSTREAM_TEST_REPORT.txt"}
MANDATORY = {"app.py", "README.md", "VERSION", "requirements-build.txt",
             "tooling/requirements-windows-bootstrap.txt",
             ".github/workflows/windows-portable.yml",
             ".github/workflows/source-browser.yml"}


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args])


def export(repo, manifest, destination):
    repo = Path(repo).resolve(strict=True)
    dest = Path(destination).resolve()
    if dest.exists() or dest.is_relative_to(repo) or repo.is_relative_to(dest):
        raise ValueError("Use a fresh private staging directory outside repository")
    if not isinstance(manifest, dict) or set(manifest) != {"schema", "commit", "files"} or manifest["schema"] != "wj.reviewed-source/1":
        raise ValueError("Invalid review manifest")
    commit, files = manifest["commit"], manifest["files"]
    if not isinstance(commit, str) or not SHA.fullmatch(commit) or not isinstance(files, dict) or not MANDATORY <= files.keys():
        raise ValueError("Exact reviewed commit and file hashes required")
    if git(repo, "rev-parse", commit+"^{commit}").decode().strip() != commit:
        raise ValueError("Commit mismatch")
    entries = {}
    for entry in git(repo, "ls-tree", "-r", "-z", commit).split(b"\0"):
        if not entry:
            continue
        header, name = entry.split(b"\t", 1)
        mode, kind, oid = header.decode("ascii").split()
        entries[name.decode("utf-8")] = (mode, kind, oid)
    content = {}
    for name, digest in files.items():
        if not isinstance(name, str) or name not in entries or name.startswith("audit/") or name in EXCLUDE:
            raise ValueError("Unapproved source category")
        mode, kind, oid = entries[name]
        if kind != "blob" or not allowed(name, mode) or not isinstance(digest, str) or not HASH.fullmatch(digest):
            raise ValueError("Unsafe source entry")
        raw = git(repo, "cat-file", "blob", oid)
        raw.decode("utf-8")
        if b"\0" in raw or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("Reviewed byte hash mismatch")
        content[name] = raw
    # Reviewer decides inclusion/exclusion. No path discovery from the working tree.
    # A second audit of the complete staging tree and full tests are mandatory.
    dest.mkdir(mode=0o700)
    for name, raw in sorted(content.items()):
        p = dest.joinpath(*PurePosixPath(name).parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("xb") as f:
            f.write(raw)
    return len(content)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--destination", type=Path, required=True)
    a = p.parse_args()
    manifest = json.loads(a.manifest.read_text(encoding="utf-8"))
    count = export(a.repo, manifest, a.destination)
    print(f"Prepared {count} reviewed files in private staging; publication NOT authorized.")


if __name__ == "__main__":
    main()
