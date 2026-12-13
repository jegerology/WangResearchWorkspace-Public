"""Shared host-side AI admission plan; estimates only, never executes a model."""
from dataclasses import dataclass
import re

DIGEST = re.compile(r"[0-9a-f]{64}")
TASKS = {
    "title": ("generate", ("tiny", "standard")),
    "tags": ("generate", ("tiny", "standard")),
    "classify": ("generate", ("tiny", "standard")),
    "translate": ("generate", ("standard",)),
    "summarize": ("generate", ("standard",)),
    "organize": ("generate", ("standard",)),
    "task-draft": ("generate", ("standard",)),
    "embed": ("embed", ("embedding",)),
    "ocr": ("ocr", ("ocr",)),
    "calculate": ("deterministic", ()),
}
PROFILES = {
    "light": (2, 4096, False, 0),
    "balanced": (4, 8192, True, 60),
    "performance": (8, 16384, True, 300),
}

@dataclass(frozen=True)
class Engine:
    identity: str
    digest: str
    capability: str
    tier: str
    ram_mib: int
    vram_mib: int
    max_context: int
    gpu_supported: bool = False

def _positive(value):
    return type(value) is int and value > 0

def plan(task, *, engines, trusted, installed, enabled, profile="light",
         ram_mib, vram_mib=0, cpu_threads=2, context=4096, gpu_allowed=False,
         busy=False):
    """Only host-supplied trusted catalogs and available budgets may reach this boundary.
    RAM estimates must conservatively include host overhead for CPU/GPU modes.
    No actual memory measurement, reservation, permission grant, or scheduling occurs.
    """
    if (task not in TASKS or profile not in PROFILES or
        not all(_positive(x) for x in (ram_mib, cpu_threads, context)) or
        type(vram_mib) is not int or vram_mib < 0 or
        any(type(x) is not bool for x in (enabled, gpu_allowed, busy))):
        raise ValueError("invalid task or resource settings")
    capability, tiers = TASKS[task]
    base = dict(task=task, capability=capability, executed=False,
                network_allowed=False, auto_download=False, saved=False)
    if capability == "deterministic":
        return dict(base, state="deterministic-tool-required")
    if not enabled:
        return dict(base, state="disabled")
    if busy:
        return dict(base, state="queued")
    threads, cap, gpu_profile, keep = PROFILES[profile]
    if capability in ("generate", "embed") and context > cap:
        return dict(base, state="context-budget-exceeded")
    seen = set()
    candidates = []
    for e in engines:
        if (not isinstance(e, Engine) or not isinstance(e.identity, str) or
            not e.identity.strip() or not isinstance(e.digest, str) or
            not DIGEST.fullmatch(e.digest) or not _positive(e.ram_mib) or
            not _positive(e.max_context) or type(e.vram_mib) is not int or
            e.vram_mib < 0 or type(e.gpu_supported) is not bool):
            raise ValueError("invalid engine record")
        key = (e.identity, e.digest)
        if key in seen:
            raise ValueError("duplicate engine")
        seen.add(key)
        if (e.capability != capability or e.tier not in tiers or
            key not in trusted or key not in installed or e.ram_mib > ram_mib or
            (capability in ("generate", "embed") and context > e.max_context)):
            continue
        candidates.append(e)
    if not candidates:
        return dict(base, state="no-approved-engine")
    e = min(candidates, key=lambda x: (tiers.index(x.tier), x.ram_mib, x.identity, x.digest))
    gpu = gpu_allowed and gpu_profile and e.gpu_supported and 0 < e.vram_mib <= vram_mib
    return dict(base, state="eligible", engine=e.identity, digest=e.digest,
                device="gpu-eligible" if gpu else "cpu-only",
                cpu_threads=min(cpu_threads, threads), context=context if capability in ("generate","embed") else None,
                keep_alive_seconds=keep, estimated_ram_mib=e.ram_mib,
                estimated_vram_mib=e.vram_mib if gpu else 0, concurrency=1,
                requires_runtime_verification=True, requires_review=True)
