"""Probe the extracted Windows executable with synthetic, independent workspaces."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

import app
from tooling.portable_package import ASSETS
from wj_core import asset_path, file_sha


def check_bundle(root):
    internal = root / "_internal"
    for name in ASSETS:
        if file_sha(internal / "assets" / name) != file_sha(Path(app.BASE) / "assets" / name):
            raise ValueError(f"Frozen resource differs from source: {name}")
    for name in ("python311.dll", "pythonnet/runtime/Python.Runtime.dll", "pypdfium2_raw/pdfium.dll", "webview/lib/Microsoft.Web.WebView2.Core.dll",
                 "webview/lib/Microsoft.Web.WebView2.WinForms.dll",
                 "webview/lib/runtimes/win-x64/native/WebView2Loader.dll"):
        if not (internal / name).is_file():
            raise ValueError(f"Missing bundled dependency: {name}")


def desktop_fixture(output):
    """Build a synthetic backup for portable launch on an offline Windows VM."""
    with tempfile.TemporaryDirectory() as td, patch.object(app, "LIBRARY", Path(td) / "no-seed"):
        source = app.Store(Path(td) / "synthetic")
        raw = b"WJ offline synthetic original"
        asset = source.import_file("中文 原件.txt", io.BytesIO(raw), len(raw))
        source.save_note({"title": "Synthetic Windows GUI fixture", "kind": "专业知识",
                          "category": "科研计算", "body": "Native initial synthetic body",
                          "attachments": [asset["id"]]})
        source.backup(output)


def exercise(launch, fixture, report):
    """Only the child launches use the isolated environment. Python drives verification."""
    empty = fixture / "empty-path"
    empty.mkdir()
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(("PYTHON", "CONDA", "VIRTUAL_ENV", "PYENV"))}
    env.update(PATH=str(empty), HOME=str(fixture), USERPROFILE=str(fixture), LOCALAPPDATA=str(fixture / "local"), APPDATA=str(fixture / "roaming"),
               TMP=str(fixture), TEMP=str(fixture))

    def run(stage, *args):
        report["stage"] = stage
        start = time.monotonic()
        subprocess.run([*launch, *args], env=env, cwd=fixture, timeout=120, check=True)
        report[stage + "_seconds"] = round(time.monotonic() - start, 3)

    run("self_test", "--self-test")
    saved = fixture / "保存 备份.zip"
    target = fixture / "独立 恢复"
    payload = "测试附件".encode()
    digest = hashlib.sha256(payload).hexdigest()
    name = "原件 文本.txt"
    with patch.object(app, "LIBRARY", fixture / "no-seed-library"):
        source = app.Store(fixture / "独立 来源")
        item = source.import_file(name, io.BytesIO(payload), len(payload))
        note = source.save_note({"title": "合成记录", "kind": "专业知识", "category": "科研计算",
                                 "body": "初稿", "attachments": [item["id"]]})
        current = source.save_note(dict(note, body="二稿"))
        source.backup(saved)
        archive_hash = file_sha(saved)
        run("restore", "--restore", saved, "--data-dir", target)
        report["stage"] = "verify_restore"
        if not (target / "database" / "workspace.db").is_file() or file_sha(saved) != archive_hash:
            raise ValueError("Missing restored DB or modified backup")
        restored = app.Store(target)
        if (restored.workspace["id"] != source.workspace["id"]
                or restored.get_note(note["id"]) != current
                or restored.history(note["id"]) != [note]
                or restored.file_row(item["id"])["sha"] != digest):
            raise ValueError("Restored workspace identity, note history or file reference differs")
        restored_asset = asset_path(target, digest, name)
        original_asset = asset_path(source.dir, digest, name)
        if (restored_asset.samefile(original_asset) or file_sha(restored_asset) != digest
                or file_sha(original_asset) != digest):
            raise ValueError("Original and restored assets must be intact and independent")
        restored.save_note(dict(current, body="只修改恢复副本"))
        if source.get_note(note["id"]) != current:
            raise ValueError("Source changed after editing restored note")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--desktop-fixture", type=Path)
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("requires an extracted candidate on Windows")
    root = args.root.resolve()
    report = {"result": "failed", "stage": "bundle", "child_path": "empty directory",
              "clean_machine_without_python": "not verified"}
    try:
        check_bundle(root)
        report["exe_sha256"] = file_sha(root / "Wang.exe")
        if args.desktop_fixture:
            desktop_fixture(args.desktop_fixture)
            report["desktop_fixture_sha256"] = file_sha(args.desktop_fixture)
        with tempfile.TemporaryDirectory(prefix="WJ 冻结恢复 ") as directory:
            exercise([root / "Wang.exe"], Path(directory), report)
        report.update(stage="complete", result="frozen_headless_pass")
    finally:
        args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report))


if __name__ == "__main__":
    main()
