"""Read-only knowledge conflict and exact-identity primitives (no LLM or IO)."""

from dataclasses import dataclass
from difflib import unified_diff
from hashlib import sha256
from typing import Literal
from uuid import UUID

Choice = Literal["keep_local", "take_remote", "merge_draft", "save_separate"]
MAX_TEXT_BYTES = 2_000_000
MAX_DIFF_LINES = 1000
CHOICES: tuple[Choice, ...] = ("keep_local", "take_remote", "merge_draft", "save_separate")


@dataclass(frozen=True)
class Key:
    uuid: UUID
    source_id: str

    def __post_init__(self):
        if (
            not isinstance(self.uuid, UUID) or self.uuid.int == 0
            or not isinstance(self.source_id, str) or not 1 <= len(self.source_id) <= 200
            or self.source_id != self.source_id.strip()
            or any(not c.isprintable() for c in self.source_id)
        ):
            raise ValueError("invalid knowledge identity")


@dataclass(frozen=True)
class Snapshot:
    key: Key
    body: bytes
    deleted: bool = False

    def __post_init__(self):
        if not isinstance(self.body, bytes) or len(self.body) > MAX_TEXT_BYTES:
            raise ValueError("body must be bounded immutable bytes")
        self.body.decode("utf-8")

    @property
    def digest(self) -> str:
        return sha256(self.body).hexdigest()


@dataclass(frozen=True)
class ThreeWay:
    state: str
    base: Snapshot
    local: Snapshot
    remote: Snapshot
    choices: tuple[Choice, ...] = ()

    def diffs(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Compare both edited texts against the base, never choosing a winner."""
        return (_diff(self.base, self.local, "local"), _diff(self.base, self.remote, "remote"))


def _diff(base: Snapshot, branch: Snapshot, label: str) -> tuple[str, ...]:
    # Preserve spacing, line endings and final newline in comparison.
    a = base.body.decode("utf-8").splitlines(keepends=True)
    b = branch.body.decode("utf-8").splitlines(keepends=True)
    if max(len(a), len(b)) > MAX_DIFF_LINES:
        raise ValueError("compare by section: document has too many lines")
    return tuple(unified_diff(a, b, fromfile="base", tofile=label))


def classify(base: Snapshot, local: Snapshot, remote: Snapshot) -> ThreeWay:
    """Identity and deletion are hard guards; this function never applies a change."""
    if not base.key == local.key == remote.key:
        raise ValueError("revisions must belong to the same source-bound UUID")
    if local.deleted:
        return ThreeWay("local_tombstone", base, local, remote)
    if base.deleted or remote.deleted:
        return ThreeWay("deletion_review", base, local, remote, ("keep_local", "save_separate"))
    if local.body == remote.body:
        return ThreeWay("same_body", base, local, remote)
    if remote.body == base.body:
        return ThreeWay("local_only", base, local, remote)
    if local.body == base.body:
        return ThreeWay("remote_only", base, local, remote, ("keep_local", "take_remote"))
    return ThreeWay("diverged", base, local, remote, CHOICES)


def exact_identity_candidates(items: tuple[Snapshot, ...]) -> tuple[tuple[Key, ...], ...]:
    """Exact bytes only; no normalization, record coalescing, or body rewriting."""
    by_digest: dict[str, dict[bytes, list[Key]]] = {}
    seen: set[Key] = set()
    for item in items:
        if item.key in seen:
            raise ValueError("supply at most one snapshot per identity")
        seen.add(item.key)
        if not item.deleted:
            by_digest.setdefault(item.digest, {}).setdefault(item.body, []).append(item.key)
    return tuple(
        tuple(keys) for bodies in by_digest.values() for keys in bodies.values() if len(keys) > 1
    )
