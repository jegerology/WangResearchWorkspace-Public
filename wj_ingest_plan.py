"""Inert shared ingestion plan: no decoding, OCR, model calls, or writes."""
import hashlib

SURFACES = frozenset({"knowledge", "sop", "experiment", "literature", "personal", "project", "plugin"})
MAX_BYTES = 64 * 1024 * 1024
MAX_PAGES = 500

def plan(raw, *, surface, auto_ocr=True, auto_organize=True, page_states=None, force_ocr=False):
    if surface not in SURFACES or type(raw) is not bytes or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("invalid input or unsupported destination")
    if any(type(flag) is not bool for flag in (auto_ocr, auto_organize, force_ocr)):
        raise ValueError("invalid preferences")
    # Signature is a candidate, never proof of a valid/safe decoded document.
    if raw.startswith(b"%PDF-"):
        kind = "pdf"
    elif raw.startswith(b"\x89PNG\r\n\x1a\n") or raw.startswith(b"\xff\xd8\xff"):
        kind = "image"
    else:
        try:
            value = raw.decode("utf-8")
        except UnicodeError as exc:
            raise ValueError("unsupported content") from exc
        if "\0" in value or any(ord(c) < 32 and c not in "\t\r\n" for c in value):
            raise ValueError("unsupported control bytes")
        kind = "text"
    if page_states is not None:
        if kind != "pdf" or type(page_states) is not list or not 1 <= len(page_states) <= MAX_PAGES:
            raise ValueError("invalid page assessment")
        if any(type(s) is not str or s not in {"native", "scan", "suspect"} for s in page_states):
            raise ValueError("unknown page assessment")
    if kind == "pdf":
        tasks = [{"stage":"safe-pdf-probe"}] if page_states is None else [
            {"page": i, "stage": ("ocr" if (force_ocr or auto_ocr) else "await-ocr")
             if force_ocr or state != "native" else "native-text"}
            for i, state in enumerate(page_states, 1)]
    elif kind == "image":
        tasks = [{"stage":"safe-image-probe"}, {"stage":"ocr" if auto_ocr or force_ocr else "await-ocr"}]
    else:
        tasks = [{"stage":"native-text"}]
    return dict(surface=surface, candidate_kind=kind, source_sha256=hashlib.sha256(raw).hexdigest(),
                tasks=tasks, organize_after_extraction=auto_organize,
                requires_host_validation=True, requires_review=True,
                original_unchanged=True, network_allowed=False, executed=False)
