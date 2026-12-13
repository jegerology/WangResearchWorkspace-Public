"""Fail closed on unexpected tracked paths/modes before a public synthetic CI build.

This checks the index, not contents or history. Passing does not authorize publication.
All personal material (including plain text) must be kept outside the source repository.
"""
import argparse
import re
import subprocess
from pathlib import PurePosixPath

ROOT_FILES = {".gitignore", "README.md", "CHANGELOG.md", "THIRD_PARTY_NOTICES.txt", "VERSION", "app.py",
              "build_windows.ps1", "requirements-build.txt", "start.sh",
              "启动开发预览.bat", "选择工作目录.bat"}
SOURCE_ROOTS = {
    "assets": {".js", ".css", ".html"},
    "docs": {".md", ".txt"},
    "tests": {".py", ".mjs", ".cjs"},
    "tooling": {".py", ".mjs", ".html", ".ps1", ".txt"},
    ".github": {".yml", ".yaml"},
    "audit": {".md", ".txt", ".py", ".sh", ".ps1"},
}
PRIVATE_DIRS = {"library", "workspace", "workspaces", "database", "backups",
                "exports", "logs", "settings", "privateknowledge", "privatedata",
                "knowledgebase", "attachments", "originals", ".git"}
ROOT_PY = re.compile(r"wj_[a-z0-9_]+\.py")


def allowed(path, mode):
    if mode not in {"100644", "100755"}:
        return False
    if not isinstance(path, str) or not path or "\\" in path or "\0" in path:
        return False
    parts = path.split("/")
    if any(not p or p in (".", "..") or p.casefold().startswith(".env") or
           p.casefold() in PRIVATE_DIRS for p in parts):
        return False
    if len(parts) == 1:
        return path in ROOT_FILES or bool(ROOT_PY.fullmatch(path))
    return PurePosixPath(path).suffix in SOURCE_ROOTS.get(parts[0], set())


def check(entries):
    return [path for mode, path in entries if not allowed(path, mode)]


def tracked():
    raw = subprocess.check_output(["git", "ls-files", "--stage", "-z"])
    entries = []
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        header, path = entry.split(b"\t", 1)
        mode, _, stage = header.decode("ascii").split()
        if stage != "0":
            raise ValueError("Unmerged index")
        entries.append((mode, path.decode("utf-8")))
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    entries = tracked()
    failures = check(entries)
    if failures:
        # Avoid emitting potentially identifying paths into CI logs.
        print(f"BLOCKED: {len(failures)} unexpected tracked paths or modes; inspect locally.")
        return 1
    print(f"Tracked source path policy passed ({len(entries)} entries). Content and history review still required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
