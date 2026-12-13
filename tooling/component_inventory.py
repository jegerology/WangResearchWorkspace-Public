"""Read-only component inventory; explicit network discovery is proposal-only."""
import argparse
import importlib.metadata as metadata
import json
import platform
import re
import sqlite3
import sys
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
LOCKS = ("requirements-build.txt", "tooling/requirements-windows-bootstrap.txt")
BUILD_ONLY = frozenset(("altgraph", "pefile", "pyinstaller", "pyinstaller-hooks-contrib",
                       "pywin32-ctypes", "setuptools", "wheel"))
EXTERNAL = (
    ("webview2", "system-runtime"), ("tesseract", "worker"),
    ("tesseract-language-packs", "worker"), ("ollama", "external-service"),
    ("local-models", "model"), ("zotero", "external-service"),
    ("zotero-bridge", "plugin"), ("einstein", "external-service"),
    ("remote-compute-adapters", "external-service"), ("wj-plugins", "plugin"),
)
PIN = re.compile(r"([A-Za-z0-9_.-]+)==([^ ]+) --hash=sha256:([0-9a-f]{64})")


def normalized(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def locked_components(root=ROOT):
    rows = []
    seen = set()
    for filename in LOCKS:
        for line in (root / filename).read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            m = PIN.fullmatch(line)
            if not m:
                raise ValueError("Invalid locked artifact")
            name, version, digest = m.groups()
            name = normalized(name)
            if name in seen:
                raise ValueError("Duplicate locked component")
            seen.add(name)
            rows.append({"id": "pypi." + name, "name": name, "locked_version": version,
                         "sha256": digest, "lock": filename,
                         "kind": "build-tool" if name in BUILD_ONLY else "core-release",
                         "independent_hot_update": False})
    return sorted(rows, key=lambda x: x["id"])


def inventory(root=ROOT, installed=None):
    rows = locked_components(root)
    if installed is None:
        installed = [(d.metadata.get("Name"), d.version) for d in metadata.distributions()]
    actual = {}
    for name, version in installed:
        if name:
            actual.setdefault(normalized(name), []).append(version)
    for row in rows:
        versions = sorted(actual.pop(row["name"], []))
        row["observed_versions"] = versions
        row["state"] = ("version-matches" if versions == [row["locked_version"]]
                        else "missing" if not versions else "version-mismatch-or-duplicate")
    return {
        "schema": "wj.component-inventory/1", "scope": "Windows source/build lock and current interpreter metadata",
        "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
        "components": rows,
        "unlocked_observed": [{"name": name, "versions": sorted(v)} for name, v in sorted(actual.items())],
        "external_components": [{"id": name, "kind": kind, "state": "not-probed",
                                 "independent_hot_update": False} for name, kind in EXTERNAL],
        "runtime_bundle_note": "Frozen modules/native libraries need separate COLLECT and SBOM inventory; metadata is not byte verification.",
        "changed": False, "activation_authorized": False,
    }


def discover(report, lookup=None):
    """Opt-in PyPI version hints, never a compatibility or upgrade verdict."""
    if lookup is None:
        def lookup(name):
            with urlopen("https://pypi.org/pypi/" + name + "/json", timeout=8) as response:
                return json.load(response)["info"]["version"]
    for row in report["components"]:
        try:
            latest = lookup(row["name"])
            if not isinstance(latest, str) or not latest or len(latest) > 128 or not latest.isprintable():
                raise ValueError("invalid version")
            row["upstream_version_hint"] = latest
            row["discovery_state"] = ("same-version-hint" if latest == row["locked_version"]
                                      else "different-version-unreviewed")
        except Exception:
            row["discovery_state"] = "unavailable"
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check-updates", action="store_true", help="explicit read-only PyPI metadata discovery")
    args = parser.parse_args()
    report = inventory()
    if args.check_updates:
        discover(report)
    raw = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        # Avoid accidental overwrite of an existing audit report.
        with args.output.open("x", encoding="utf-8") as f:
            f.write(raw)
    else:
        sys.stdout.write(raw)


if __name__ == "__main__":
    main()
