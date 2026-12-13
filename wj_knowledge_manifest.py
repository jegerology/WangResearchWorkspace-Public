"""Offline validation and preview for versioned, inert WJ knowledge updates."""

import hashlib
import json
import re
from dataclasses import dataclass

TOKEN = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
HASH = re.compile(r"[0-9a-f]{64}")
KINDS = frozenset(("knowledge", "sop"))
REV_FIELDS = frozenset(("id", "category", "kind", "version", "sha256", "parent", "review"))
REVIEWS = frozenset(("pending", "verified"))


class KnowledgeManifestError(ValueError):
    """Invalid or unsupported knowledge release."""


def _pairs(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise KnowledgeManifestError("duplicate JSON field")
        values[key] = value
    return values


def _token(value, pattern=TOKEN):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


@dataclass(frozen=True)
class Revision:
    id: str
    category: str
    kind: str
    version: int
    sha256: str
    parent: str | None
    review: str


@dataclass(frozen=True)
class LocalRevision:
    accepted: Revision
    working_sha256: str


@dataclass(frozen=True)
class Decision:
    revision: Revision
    state: str


def parse_manifest(raw: bytes) -> tuple[Revision, ...]:
    """Parse a bounded v1 subset. Entry bytes are inert UTF-8, not script packages."""
    if len(raw) > 2_000_000:
        raise KnowledgeManifestError("manifest too large")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
    except (ValueError, RecursionError) as exc:
        raise KnowledgeManifestError("invalid manifest JSON") from exc
    if not isinstance(data, dict) or set(data) != {"schema", "items"}:
        raise KnowledgeManifestError("unexpected manifest fields")
    if data["schema"] != "wj.knowledge/1" or not isinstance(data["items"], list):
        raise KnowledgeManifestError("unsupported manifest")
    if len(data["items"]) > 10_000:
        raise KnowledgeManifestError("too many entries")
    seen = set()
    entries = []
    for item in data["items"]:
        if not isinstance(item, dict) or set(item) != REV_FIELDS:
            raise KnowledgeManifestError("unexpected revision fields")
        if not all(_token(item[key]) for key in ("id", "category", "kind", "review")):
            raise KnowledgeManifestError("invalid revision identifier")
        if item["kind"] not in KINDS or item["review"] not in REVIEWS:
            raise KnowledgeManifestError("unsupported kind or review state")
        version, parent = item["version"], item["parent"]
        if (
            type(version) is not int or not 1 <= version <= 2**31 - 1
            or not _token(item["sha256"], HASH)
            or (version == 1 and parent is not None)
            or (version > 1 and not _token(parent, HASH))
            or item["id"] in seen
        ):
            raise KnowledgeManifestError("invalid revision identity")
        seen.add(item["id"])
        entries.append(Revision(**item))
    return tuple(entries)


def preview(entries, local, *, paused=frozenset()) -> tuple[Decision, ...]:
    """No effects: never writes, deletes, executes, fetches, or migrates anything."""
    result = []
    for rev in entries:
        installed = local.get(rev.id)
        if rev.category in paused:
            state = "paused"
        elif installed is None and rev.version != 1:
            state = "history_required"
        elif installed is not None:
            old = installed.accepted
            if rev.kind != old.kind:
                state = "conflict"
            elif rev.version < old.version:
                state = "stale"
            elif rev.version == old.version:
                state = "unchanged" if rev == old else "conflict"
            elif installed.working_sha256 != old.sha256:
                state = "local_edit"
            elif rev.version != old.version + 1 or rev.parent != old.sha256:
                state = "history_required"
            else:
                state = _pending_state(rev)
        else:
            state = _pending_state(rev)
        result.append(Decision(rev, state))
    return tuple(result)


def _pending_state(rev):
    return "review_required" if rev.kind == "sop" or rev.review != "verified" else "eligible"


def verify_text(revision: Revision, payload: bytes) -> str:
    """Check payload bytes before use; rendering and authentication are separate."""
    if len(payload) > 2_000_000 or hashlib.sha256(payload).hexdigest() != revision.sha256:
        raise KnowledgeManifestError("wrong payload size or SHA-256")
    try:
        value = payload.decode("utf-8")
    except UnicodeError as exc:
        raise KnowledgeManifestError("payload is not UTF-8") from exc
    if "\0" in value:
        raise KnowledgeManifestError("NUL in text")
    return value
