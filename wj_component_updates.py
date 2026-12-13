"""Versioned component update contract; pure review, never downloads or executes.

Only a trusted host may supply verified evidence. The result is not install
authorization. An AI or a UI is an interchangeable proposal client.
"""
from dataclasses import dataclass
import re

SCHEMA = "wj.component-update/1"
DIGEST = re.compile(r"[0-9a-f]{64}")
IDENT = re.compile(r"[a-z][a-z0-9_.-]{0,127}")
KINDS = {
    "core-release": ("full-release", "release", "native-regression", "workspace-restore"),
    "build-tool": ("build-only", "build-regression", "native-regression"),
    "worker": ("isolated", "worker-isolation", "protocol", "worker-regression", "fault-injection"),
    "plugin": ("isolated", "worker-isolation", "protocol", "plugin-regression", "fault-injection"),
    "model": ("isolated", "protocol", "model-regression", "resource-budget", "fault-injection"),
    "external-service": ("observe-only", "protocol", "fault-injection"),
    "system-runtime": ("observe-only", "native-regression"),
}
COMMON = frozenset(("origin", "artifact-integrity", "dependency-closure",
                    "advisory-review", "license-review", "compatibility", "upgrade-path", "rollback"))


@dataclass(frozen=True)
class Pin:
    component: str
    version: str
    sha256: str

    def valid(self):
        return (isinstance(self.component, str) and bool(IDENT.fullmatch(self.component))
                and isinstance(self.version, str) and 0 < len(self.version) <= 128
                and self.version.isprintable() and isinstance(self.sha256, str)
                and bool(DIGEST.fullmatch(self.sha256)))


@dataclass(frozen=True)
class Evidence:
    """Host-verified result references for exactly one candidate and baseline.

    passed is meaningful only when a separate host verification boundary has
    authenticated the report and its artifact/host/baseline binding. Never
    deserialize this object directly from an AI/plugin/UI request as trust.
    """
    current: Pin
    candidate: Pin
    host: Pin
    plan_generation: int
    report_sha256: str
    passed: frozenset


def review(current, candidate, *, kind, host, generation, evidence=None,
           permissions_before=(), permissions_after=(), isolation_ready=False):
    """Deterministic, fail-closed preview. No changes to active installations."""
    if not all(isinstance(p, Pin) and p.valid() for p in (current, candidate, host)):
        raise ValueError("invalid exact component pin")
    if current.component != candidate.component or host.component != "wj.core":
        raise ValueError("component identity or host mismatch")
    if type(generation) is not int or generation < 0 or kind not in KINDS:
        raise ValueError("invalid generation or component kind")
    # kind, host, permissions and isolation_ready must come from host policy,
    # never from an untrusted proposal. Core identity cannot be recast as plugin.
    if current.component == "wj.core" and (kind != "core-release" or current != host):
        raise ValueError("core update requires exact active host and full-release policy")
    if current.component.startswith("pypi.") and kind not in ("core-release", "build-tool"):
        raise ValueError("bundled Python dependency cannot be hot-updated")
    if type(isolation_ready) is not bool:
        raise ValueError("invalid isolation state")
    for perms in (permissions_before, permissions_after):
        if not isinstance(perms, (tuple, list, frozenset, set)) or any(
                not isinstance(x, str) or not IDENT.fullmatch(x) for x in perms):
            raise ValueError("invalid permissions")
    mode, *specific = KINDS[kind]
    required = COMMON | frozenset(specific)
    reasons = []
    if mode == "observe-only":
        reasons.append("external-managed-no-install")
    if kind == "core-release" and current.component != "wj.core":
        reasons.append("requires-whole-core-release")
    if mode == "isolated" and not isolation_ready:
        reasons.append("isolation-not-implemented-or-verified")
    if current == candidate:
        reasons.append("already-current")
    elif current.version == candidate.version:
        reasons.append("same-version-different-artifact")
    added = sorted(set(permissions_after) - set(permissions_before))
    if added:
        reasons.append("new-permissions-require-separate-approval")
    verified = (isinstance(evidence, Evidence)
                and evidence.current == current and evidence.candidate == candidate
                and evidence.host == host and type(evidence.plan_generation) is int
                and evidence.plan_generation == generation
                and isinstance(evidence.report_sha256, str)
                and bool(DIGEST.fullmatch(evidence.report_sha256))
                and isinstance(evidence.passed, frozenset)
                and all(isinstance(x, str) for x in evidence.passed))
    missing = sorted(required - evidence.passed) if verified else sorted(required)
    if missing:
        reasons.append("missing-verified-evidence")
    return {
        "schema": SCHEMA, "component": current.component, "kind": kind,
        "current_version": current.version, "current_sha256": current.sha256,
        "candidate_version": candidate.version, "candidate_sha256": candidate.sha256,
        "host_version": host.version, "host_sha256": host.sha256,
        "generation": generation, "mode": mode, "missing_evidence": missing,
        "new_permissions": added, "reasons": reasons,
        "state": "blocked" if reasons else "ready-for-confirmation",
        "activation_authorized": False, "changed": False,
    }
