"""Pure host-side catalog projection; no installation, routing or execution."""
from wj_plugin_api import API, parse, preflight
import hashlib


def catalog(manifests, *, approved_index, selected, grants, host_api=API):
    """selected maps plugin ID to (version, manifest SHA); grants keyed by exact pin.
    Recompute on each call so removal of permission or trust hides contributions.
    No persistent state, code loading, or implied permission to invoke a handler.
    """
    inventory = {}
    for raw in manifests:
        m = parse(raw)
        pin = (m["id"], m["version"], hashlib.sha256(raw).hexdigest())
        if pin in inventory:
            raise ValueError("duplicate manifest pin")
        inventory[pin] = raw
    rows = []
    contributions = []
    for plugin_id in sorted(selected):
        version, digest = selected[plugin_id]
        pin = (plugin_id, version, digest)
        raw = inventory.get(pin)
        if raw is None:
            rows.append({"id": plugin_id, "version": version, "state": "missing"})
            continue
        check = preflight(raw, approved_index=approved_index,
                          granted=grants.get(pin, ()), host_api=host_api)
        rows.append({"id": plugin_id, "version": version,
                     "state": check["state"], "manifest_sha256": digest})
        if check["state"] == "eligible":
            for item in check["contributions"]:
                contributions.append({"plugin_id": plugin_id,
                                      "version": version,
                                      "manifest_sha256": digest,
                                      **item})
    return {"plugins": rows, "contributions": contributions,
            "execution_enabled": False}
