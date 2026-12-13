"""Use the Windows 10+ x64 system UCRT; do not broaden COLLECT admission."""
import argparse
import json
import sys
import sysconfig
from pathlib import Path, PureWindowsPath

# Exact names observed in WJ Windows diagnostic run 49072872662.
# https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment
SYSTEM_DLLS = frozenset({
    "api-ms-win-core-console-l1-1-0.dll",
    "api-ms-win-core-datetime-l1-1-0.dll",
    "api-ms-win-core-debug-l1-1-0.dll",
    "api-ms-win-core-errorhandling-l1-1-0.dll",
    "api-ms-win-core-fibers-l1-1-0.dll",
    "api-ms-win-core-fibers-l1-1-1.dll",
    "api-ms-win-core-file-l1-1-0.dll",
    "api-ms-win-core-file-l1-2-0.dll",
    "api-ms-win-core-file-l2-1-0.dll",
    "api-ms-win-core-handle-l1-1-0.dll",
    "api-ms-win-core-heap-l1-1-0.dll",
    "api-ms-win-core-interlocked-l1-1-0.dll",
    "api-ms-win-core-kernel32-legacy-l1-1-1.dll",
    "api-ms-win-core-libraryloader-l1-1-0.dll",
    "api-ms-win-core-localization-l1-2-0.dll",
    "api-ms-win-core-memory-l1-1-0.dll",
    "api-ms-win-core-namedpipe-l1-1-0.dll",
    "api-ms-win-core-processenvironment-l1-1-0.dll",
    "api-ms-win-core-processthreads-l1-1-0.dll",
    "api-ms-win-core-processthreads-l1-1-1.dll",
    "api-ms-win-core-profile-l1-1-0.dll",
    "api-ms-win-core-rtlsupport-l1-1-0.dll",
    "api-ms-win-core-string-l1-1-0.dll",
    "api-ms-win-core-synch-l1-1-0.dll",
    "api-ms-win-core-synch-l1-2-0.dll",
    "api-ms-win-core-sysinfo-l1-1-0.dll",
    "api-ms-win-core-sysinfo-l1-2-0.dll",
    "api-ms-win-core-timezone-l1-1-0.dll",
    "api-ms-win-core-util-l1-1-0.dll",
    "api-ms-win-crt-conio-l1-1-0.dll",
    "api-ms-win-crt-convert-l1-1-0.dll",
    "api-ms-win-crt-environment-l1-1-0.dll",
    "api-ms-win-crt-filesystem-l1-1-0.dll",
    "api-ms-win-crt-heap-l1-1-0.dll",
    "api-ms-win-crt-locale-l1-1-0.dll",
    "api-ms-win-crt-math-l1-1-0.dll",
    "api-ms-win-crt-process-l1-1-0.dll",
    "api-ms-win-crt-runtime-l1-1-0.dll",
    "api-ms-win-crt-stdio-l1-1-0.dll",
    "api-ms-win-crt-string-l1-1-0.dll",
    "api-ms-win-crt-time-l1-1-0.dll",
    "api-ms-win-crt-utility-l1-1-0.dll",
    "ucrtbase.dll",
})

SPEC_MARKER = "pyz = PYZ(a.pure)"
SPEC_HOOK = """import runpy as _wj_runpy
from pathlib import Path as _WJPath
_wj_crt = _wj_runpy.run_path(str(_WJPath(SPECPATH) / 'tooling/windows_system_crt.py'))
_wj_crt['require_build_platform']()
a.binaries = _wj_crt['without_system_crt'](a.binaries)
"""


def require_build_platform():
    if (sys.platform != "win32" or sysconfig.get_platform() != "win-amd64"
            or sys.getwindowsversion().major < 10):
        raise RuntimeError("Windows 10 or later x64 is required to build with the system UCRT")


def without_system_crt(binaries):
    """Remove only flat matching BINARY rows, before PYZ/EXE/COLLECT."""
    keep = []
    for dest, source, kind in binaries:
        source_path = PureWindowsPath(source)
        if (kind == "BINARY" and dest.lower() in SYSTEM_DLLS
                and source_path.is_absolute() and source_path.name.lower() == dest.lower()):
            continue
        keep.append((dest, source, kind))
    return keep


def configure_spec(spec):
    path = Path(spec)
    code = path.read_text(encoding="utf-8")
    if code.count("\n" + SPEC_MARKER + "\n") != 1 or "_wj_crt" in code:
        raise ValueError("Unexpected PyInstaller spec layout; refusing to patch")
    configured = code.replace("\n" + SPEC_MARKER + "\n", "\n" + SPEC_HOOK + "\n" + SPEC_MARKER + "\n")
    compile(configured, str(path), "exec")
    path.write_text(configured, encoding="utf-8")


def verify_inventory(inventory):
    """Do not accept known OS shims anywhere in the admitted staged files."""
    payload = json.loads(Path(inventory).read_text(encoding="utf-8"))
    members = payload["files"]
    if not isinstance(members, dict) or "Wang/Wang.exe" not in members:
        raise ValueError("Expected verified COLLECT file inventory")
    if any(PureWindowsPath(name).name.lower() in SYSTEM_DLLS for name in members):
        raise ValueError("System UCRT member unexpectedly reached COLLECT output")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("path")
    args = parser.parse_args()
    (verify_inventory if args.verify else configure_spec)(args.path)
