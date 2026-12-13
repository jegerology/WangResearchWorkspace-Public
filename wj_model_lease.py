"""Host-local single-flight resource lease; no model loading or unloading."""
from contextlib import contextmanager
from threading import Lock

class ResourceBusy(RuntimeError):
    pass

class ModelLease:
    def __init__(self):
        self._lock = Lock()

    @contextmanager
    def acquire(self, admission, *, ram_mib, vram_mib, gpu_allowed=False):
        if not isinstance(admission, dict) or admission.get("inferred") is not False:
            raise ValueError("invalid admission")
        required = (admission.get("ram_mib"), admission.get("vram_mib"))
        available = (ram_mib, vram_mib)
        if any(type(v) is not int or v < 0 for v in required + available):
            raise ValueError("invalid budget")
        if any(r > a for r,a in zip(required, available)) or (required[1] and gpu_allowed is not True):
            raise ResourceBusy("current resource budget insufficient")
        if not self._lock.acquire(blocking=False):
            raise ResourceBusy("another local model task is active")
        try:
            yield dict(admission)
        finally:
            self._lock.release()
