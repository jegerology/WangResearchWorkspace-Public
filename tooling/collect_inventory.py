"""Diagnostic inventory from PyInstaller's pinned COLLECT table, not a directory scan."""
import argparse
import ast
import json
import hashlib
import re
import os
import sys
from pathlib import Path

from tooling.portable_package import REQUIRED, approved, sha256, staged
from tooling.windows_member import MemberIndex, ordinary_stat


def digest(path):
    if not ordinary_stat(path.lstat()) or not path.is_file():
        raise ValueError("Non-regular collected input")
    with path.open("rb") as f:
        return sha256(f)


def inventory(toc, root, source_root, trusted_roots):
    """Reject unknown sources, extra/missing paths and changed copied resources."""
    value = ast.literal_eval(toc.read_text(encoding="utf-8"))
    if not isinstance(value, tuple) or len(value) != 1 or not isinstance(value[0], list):
        raise ValueError("Unexpected COLLECT table format")
    names = MemberIndex()
    expected = {}
    inputs = {}
    # Preserve useful failure evidence without publishing absolute host paths.
    if os.environ.get("GITHUB_ACTIONS") == "true":
        for dest, raw, kind in value[0]:
            path = Path(raw).resolve(strict=True)
            if kind == "EXECUTABLE" and dest == "Wang.exe" and path == (source_root / "build/Wang/Wang.exe").resolve():
                print("Staged EXE SHA256:", digest(path), flush=True)
            if kind == "EXECUTABLE" or dest.replace(chr(92), "/").startswith("assets/"):
                continue
            if not any(path.is_relative_to(p) for p in trusted_roots):
                leaf = path.name if re.fullmatch(r"[A-Za-z0-9_.-]{1,100}\.(?:dll|pyd|zip)", path.name, re.I) else "redacted"
                token = hashlib.sha256(dest.encode()).hexdigest()
                print("Untrusted COLLECT member:", leaf, "destination SHA256:", token,
                      "in checkout:", path.is_relative_to(source_root), flush=True)
    for row in value[0]:
        if not isinstance(row, tuple) or len(row) != 3 or not all(isinstance(x, str) for x in row):
            raise ValueError("Invalid COLLECT row")
        dest, raw_source, kind = row
        dest = dest.replace("\\", "/")
        if kind not in {"EXECUTABLE", "DATA", "BINARY", "EXTENSION", "PYMODULE", "PYMODULE-1", "PYMODULE-2"}:
            raise ValueError("Unsupported COLLECT member type")
        name = "Wang/" + dest if kind == "EXECUTABLE" else "Wang/_internal/" + dest
        approved(name, {name})
        names.add(name)
        source = Path(raw_source)
        if not source.is_absolute():
            raise ValueError("COLLECT source must be absolute")
        resolved = source.resolve(strict=True)
        if name.startswith("Wang/_internal/assets/"):
            if resolved != (source_root / "assets" / Path(dest).name).resolve(strict=True):
                raise ValueError("Resource is not the declared source asset")
        elif kind == "EXECUTABLE":
            if name != "Wang/Wang.exe" or not resolved.is_relative_to((source_root / "build" / "Wang").resolve()):
                raise ValueError("Unexpected generated executable")
        elif not any(resolved.is_relative_to(p) for p in trusted_roots):
            raise ValueError("COLLECT source outside trusted build roots")
        source_hash = digest(source)
        output = root.parent / name
        output_hash = digest(output)
        if source_hash != output_hash:
            # --noupx and no strip: all admitted COLLECT members must be exact copies.
            # A future legitimate transformation requires its own verified output contract.
            raise ValueError("Collected bytes differ from declared source: " + kind)
        expected[name] = output_hash
        # Preserve hashes and type without exposing absolute machine paths.
        inputs[name] = {"kind": kind, "source_sha256": source_hash, "output_sha256": output_hash}
    for filename in ("README.md", "选择工作目录.bat"):
        name = "Wang/" + filename
        source_hash = digest(source_root / filename)
        if digest(root / filename) != source_hash:
            raise ValueError("Copied root resource bytes differ from source")
        expected[name] = source_hash
        inputs[name] = {"kind": "SOURCE", "source_sha256": source_hash, "output_sha256": source_hash}
    internal = {n: h for n, h in expected.items() if n.startswith("Wang/_internal/") and not n.startswith("Wang/_internal/assets/")}
    if set(staged(root, set(internal))) != set(expected) or not REQUIRED <= expected.keys():
        raise ValueError("COLLECT inventory and staged tree differ")
    return {"diagnostic_only": True, "internal_hashes": internal, "files": inputs}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("toc", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("report", type=Path)
    a = p.parse_args()
    source = Path(__file__).resolve().parents[1]
    roots = [Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve(), (source / "build" / "Wang").resolve()]
    if os.name == "nt":
        roots.append((Path(os.environ["SystemRoot"]) / "System32").resolve())
    result = inventory(a.toc.resolve(), a.root.resolve(), source, roots)
    a.report.write_text(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
