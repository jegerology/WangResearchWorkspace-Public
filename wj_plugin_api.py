"""WJ official declarative plugin API v1 preflight; never loads executable code."""
import hashlib
import json
import re

API = 1
FIELDS = {"schema", "id", "version", "api_min", "api_max", "permissions", "contributions"}
PERMISSIONS = frozenset({"knowledge.read", "project.read", "calculation.propose",
                         "document.propose", "export.propose", "network.request"})
SLOTS = {"calculator": "calculation.propose", "exporter": "export.propose",
         "knowledge-tool": "document.propose", "reader": "knowledge.read"}
IDENT = re.compile(r"wj[.][a-z][a-z0-9-]{0,31}(?:[.][a-z][a-z0-9-]{0,31}){1,3}")
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:[.](?:0|[1-9][0-9]{0,5})){2}")
HASH = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"[a-z][a-z0-9-]{0,63}")


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _pairs(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate manifest field")
        out[k] = v
    return out


def parse(raw):
    if type(raw) is not bytes or len(raw) > 65536:
        raise ValueError("invalid manifest size")
    try:
        m = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
    except (UnicodeError, RecursionError, ValueError) as exc:
        raise ValueError("invalid manifest JSON") from exc
    if type(m) is not dict or set(m) != FIELDS or m["schema"] != "wj.plugin/1":
        raise ValueError("unsupported declarative manifest")
    if not _matches(IDENT, m["id"]) or not _matches(VERSION, m["version"]):
        raise ValueError("invalid identity or version")
    lo, hi = m["api_min"], m["api_max"]
    if type(lo) is not int or type(hi) is not int or not 1 <= lo <= hi <= 65535:
        raise ValueError("invalid API range")
    perms = m["permissions"]
    if type(perms) is not list or any(not isinstance(x, str) or x not in PERMISSIONS for x in perms) or len(set(perms)) != len(perms):
        raise ValueError("unknown or duplicate capability")
    contributions = m["contributions"]
    if type(contributions) is not list or not 1 <= len(contributions) <= 32:
        raise ValueError("invalid contributions")
    names = set()
    for item in contributions:
        if type(item) is not dict or set(item) != {"id", "slot", "label"}:
            raise ValueError("invalid contribution")
        name, slot, label = item["id"], item["slot"], item["label"]
        if not _matches(NAME, name) or name in names or not isinstance(slot, str) or slot not in SLOTS:
            raise ValueError("invalid contribution identity")
        if SLOTS[slot] not in perms:
            raise ValueError("missing contribution capability")
        if not isinstance(label, str) or not label.strip() or len(label) > 100 or not label.isprintable():
            raise ValueError("invalid label")
        names.add(name)
    return m


def preflight(raw, *, approved_index, granted=(), occupied=(), host_api=API):
    """The host supplies an authenticated index and explicit per-version grants.
    A matching digest does not itself authenticate the index. No file or package
    install is performed. Returned contributions are inert UI descriptions.
    """
    m = parse(raw)
    if type(host_api) is not int or host_api < 1:
        raise ValueError("invalid host API")
    key = (m["id"], m["version"])
    fingerprint = hashlib.sha256(raw).hexdigest()
    expected = approved_index.get(key)
    if not _matches(HASH, expected) or expected != fingerprint:
        state = "untrusted"
    elif not m["api_min"] <= host_api <= m["api_max"]:
        state = "incompatible"
    elif not set(m["permissions"]) <= set(granted):
        state = "permission-required"
    elif any((m["id"], item["id"]) in occupied for item in m["contributions"]):
        state = "contribution-conflict"
    else:
        state = "eligible"
    return {"id": m["id"], "version": m["version"], "manifest_sha256": fingerprint,
            "state": state, "contributions": m["contributions"] if state == "eligible" else [],
            "activated": False}
