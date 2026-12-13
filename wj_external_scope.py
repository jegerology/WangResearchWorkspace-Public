"""Lexical preflight for optional Windows external retrieval; never grants a file handle.

A host must separately verify opened-handle final paths, file identity, reparse
points, offline attributes, ACLs and current authorization before reading.
"""
from pathlib import PureWindowsPath
import re

_BLOCKED = frozenset({"windows", "program files", "program files (x86)",
    "programdata", "appdata", "$recycle.bin", "system volume information",
    ".git", ".ssh", ".aws", ".gnupg", ".venv", "node_modules",
    "credentials", "secrets", "browser profiles", "ollama"})
_EXTENSIONS = frozenset({".pdf", ".docx", ".xlsx", ".txt", ".md", ".csv",
    ".png", ".jpg", ".jpeg", ".webp", ".tsv"})
_DEVICE = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", re.I)

def _parts(path):
    if not isinstance(path, str) or not re.match(r"^[A-Za-z]:[\\/]", path):
        return None
    if any(ord(c) < 32 for c in path):
        return None
    raw = path[3:].replace("/", "\\").split("\\")
    if raw == [""]:
        raw = []
    if any(not p or p in {".", ".."} or p.rstrip(" .") != p
           or any(c in p for c in ':*?"<>|') or _DEVICE.match(p)
           for p in raw):
        return None
    parts = (path[:2].casefold(), *(p.casefold() for p in raw))
    if any(p in _BLOCKED or p.startswith(".env") for p in parts[1:]):
        return None
    return parts

def lexical_candidate(path, roots=(), *, enabled=False, allow_drive_root=False):
    """True only for supported lexical candidates; not sufficient for file access."""
    if enabled is not True:
        return False
    parts = _parts(path)
    if not parts or len(parts) < 2 or PureWindowsPath(path).suffix.casefold() not in _EXTENSIONS:
        return False
    if isinstance(roots, (str, bytes)):
        return False
    for root in roots:
        prefix = _parts(root)
        if not prefix or (len(prefix) == 1 and allow_drive_root is not True):
            continue
        if len(parts) > len(prefix) and parts[:len(prefix)] == prefix:
            return True
    return False
