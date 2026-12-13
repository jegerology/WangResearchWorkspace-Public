"""Check pinned artifacts and public PyPI advisories; preserve review evidence."""
import importlib.metadata as metadata
import json
import re
import sys
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
LOCKS = ("requirements-build.txt", "tooling/requirements-windows-bootstrap.txt")


def audit(report):
    records = []
    failed = False
    for lock in LOCKS:
        for line in (ROOT / lock).read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            m = re.fullmatch(r"([A-Za-z0-9_.-]+)==([^ ]+) --hash=sha256:([0-9a-f]{64})", line)
            if not m:
                raise ValueError("Invalid locked dependency")
            name, version, digest = m.groups()
            row = {"name": name, "version": version, "locked_sha256": digest, "lock": lock}
            try:
                with urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=15) as response:
                    info = json.load(response)
                matches = [f["filename"] for f in info["urls"] if f["digests"]["sha256"] == digest and not f.get("yanked")]
                row["matching_non_yanked_artifacts"] = matches
                row["advisories"] = sorted(v["id"] for v in info["vulnerabilities"] if not v.get("withdrawn"))
                row["declared_license"] = info["info"].get("license_expression") or info["info"].get("license") or ""
                dist = metadata.distribution(name)
                row["installed_version"] = dist.version
                row["license_files"] = sorted(str(f) for f in (dist.files or []) if any(t in f.name.casefold() for t in ("license", "notice", "copyright", "copying")))
                row["pass"] = bool(matches) and not row["advisories"] and dist.version == version
            except Exception as exc:
                row["pass"] = False
                row["error_type"] = type(exc).__name__
            records.append(row)
            failed |= not row["pass"]
    report.write_text(json.dumps({"records": records, "pass": not failed,
                                  "license_review_required": True,
                                  "scope": "PyPI version metadata, not a complete native-library security or license audit"},
                                 ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(audit(Path(sys.argv[1])))
