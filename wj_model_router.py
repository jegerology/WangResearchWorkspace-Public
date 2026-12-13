"""Pure routing over host-approved model records, not an inference adapter."""
import re

_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_TASK = {"label": ("generate", 1), "answer": ("generate", 2),
         "vision": ("vision", 2), "embedding": ("embedding", 1),
         "plan": ("tools", 3)}

def choose_model(task, approved, installed, *, ram_mib, vram_mib, gpu_allowed=False):
    """Budget values are measured host admission estimates, not guarantees."""
    if task not in _TASK or any(type(n) is not int or n < 0 for n in (ram_mib, vram_mib)):
        raise ValueError("invalid task or budget")
    capability, preferred = _TASK[task]
    candidates = []
    for model in approved:
        name, digest = model["name"], model["digest"]
        if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
            continue
        matches = [x for x in installed if x.get("name") == name]
        if len(matches) != 1:
            continue
        actual = matches[0]
        if actual.get("digest") != digest or actual.get("local") is not True:
            continue
        if capability not in model["capabilities"] or model.get("validated") is not True:
            continue
        tier, ram, gpu = (model[k] for k in ("tier", "ram_mib", "vram_mib"))
        if any(type(x) is not int or x < 0 for x in (tier, ram, gpu)) or tier not in (1, 2, 3):
            continue
        if ram > ram_mib or gpu > vram_mib or (gpu and gpu_allowed is not True):
            continue
        candidates.append((abs(tier-preferred), -tier, name, digest, ram, gpu))
    if not candidates:
        return None
    _, _, name, digest, ram, gpu = min(candidates)
    return {"name": name, "digest": digest, "ram_mib": ram, "vram_mib": gpu,
            "task": task, "inferred": False}
