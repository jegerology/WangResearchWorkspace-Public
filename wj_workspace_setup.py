"""First-run workspace selection. All operations are local and explicit."""
from pathlib import Path
import json
from contextlib import closing
import sqlite3
import tempfile

from wj_core import DB_MEMBER, META_MEMBER, RESTORE_PENDING, workspace_restore
from wj_legacy_library_preview import _regular
from tooling.windows_member import validate_name


def checked_path(path, program, *, fresh=False):
    p = Path(path).expanduser().absolute()
    if fresh:
        if p.exists() or p.is_symlink():
            raise FileExistsError("请选择尚不存在的新目录")
        if len(validate_name(p.name)) != 1:
            raise ValueError("目录名无效")
        parents = (*reversed(p.parent.parents), p.parent)
    else:
        parents = (*reversed(p.parents), p)
    for parent in parents:
        _regular(parent, directory=True)
    p = p.parent.resolve() / p.name
    program = Path(program).resolve()
    if p.is_relative_to(program) or program.is_relative_to(p):
        raise ValueError("工作区与程序目录必须独立")
    return p


def existing_identity(path, program):
    p = checked_path(path, program)
    if (p / RESTORE_PENDING).exists() or (p / RESTORE_PENDING).is_symlink():
        raise ValueError("恢复尚未完成")
    db, meta = p / DB_MEMBER, p / META_MEMBER
    for item in (db.parent, meta.parent):
        _regular(item, directory=True)
    for item in (db, meta):
        _regular(item)
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(db) + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise ValueError("请先关闭其他工作台窗口，再选择工作区")
    data = json.loads(meta.read_text(encoding="utf-8"))
    wid = data.get("id")
    if data.get("format") != 13 or type(wid) is not str or not wid:
        raise ValueError("工作区身份无效")
    from wj_upgrade import schema
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro&immutable=1", uri=True)) as c:
        c.execute("PRAGMA trusted_schema=OFF")
        schema(c)
        if c.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("数据库校验失败")
        required = {"meta", "notes", "files", "revisions", "legacy"}
        tables = {x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not required <= tables:
            raise ValueError("不是可识别的工作区")
    return {"path": p, "id": wid}


def prepare_workspace(mode, destination, *, program, confirmed=False, source=None, expected=None):
    """Return a verified candidate; never write location.json or start a service."""
    if confirmed is not True:
        raise PermissionError("需要明确确认")
    if mode == "existing":
        return existing_identity(destination, program)
    if mode not in ("create", "restore", "migrate"):
        raise ValueError("未知操作")
    p = checked_path(destination, program, fresh=True)
    if mode == "migrate":
        from wj_legacy_library_migrate import migrate
        result = migrate(source, p, expected=expected, confirmed=True)
        selected = existing_identity(p, program)
        if selected["id"] != result["workspace_id"]:
            raise ValueError("迁移工作区身份不一致")
        return selected
    if mode == "restore":
        archive = Path(source).expanduser().absolute()
        _regular(archive)
        workspace_restore(archive, p)
    else:
        from app import Store
        # Publish an initialized empty workspace through the same no-replace
        # restore mechanism rather than creating a workspace over arbitrary data.
        with tempfile.TemporaryDirectory(prefix=".wj-new-", dir=p.parent) as td:
            area = Path(td)
            store = Store(area / "blank")
            archive = area / "blank.zip"
            store.backup(archive)
            workspace_restore(archive, p)
    return existing_identity(p, program)


def wizard(program, *, initial=None):
    """Native local wizard. Slow operations run in an owned worker thread."""
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog, ttk
    import queue
    import threading

    window = tk.Tk()
    window.title("WJ 工作区设置")
    window.geometry("620x430")
    window.minsize(560, 390)
    panel = ttk.Frame(window, padding=22)
    panel.pack(fill="both", expand=True)
    ttk.Label(panel, text="选择你的私人工作区", font=("TkDefaultFont", 16, "bold")).pack(anchor="w")
    ttk.Label(panel, text="程序与知识库独立保存。此向导不联网，也不修改原件。", wraplength=530).pack(anchor="w", pady=(8, 18))
    status = tk.StringVar(value="请选择一种操作")
    busy = False
    selected = None
    result = queue.Queue()
    buttons = []

    def set_busy(value, label):
        nonlocal busy
        busy = value
        status.set(label)
        for b in buttons:
            b.configure(state="disabled" if value else "normal")

    def pick_new():
        parent = filedialog.askdirectory(parent=window, title="选择新工作区的上级目录")
        if not parent:
            return None
        name = simpledialog.askstring("新工作区", "输入尚不存在的目录名称", initialvalue="MyWorkspace", parent=window)
        if not name:
            return None
        if len(validate_name(name)) != 1:
            raise ValueError("目录名称不能包含路径")
        return Path(parent) / name

    def work(fn, done, label):
        set_busy(True, label)
        def run():
            try:
                result.put((True, fn()))
            except Exception:
                result.put((False, None))
        def poll():
            try:
                ok, value = result.get_nowait()
            except queue.Empty:
                window.after(100, poll)
                return
            set_busy(False, "操作完成" if ok else "操作未完成")
            if ok:
                done(value)
            else:
                messagebox.showerror("未完成", "校验或操作失败。请保留原件和任何恢复副本，不要覆盖已有目录。", parent=window)
        threading.Thread(target=run, daemon=False).start()
        window.after(100, poll)

    def finish(value):
        nonlocal selected
        if messagebox.askyesno("关联工作区", "检查完成。是否现在打开这个工作区并由 WJ 记住它？\n"+str(value["path"]), parent=window):
            selected = value
            window.destroy()
        else:
            status.set("未关联；已生成的独立工作区仍然保留")

    def execute(mode, target, source=None, expected=None):
        if not messagebox.askyesno("确认操作", "目标：\n"+str(target)+"\n\n确认执行？不会覆盖现有工作区。", parent=window):
            return
        work(lambda: prepare_workspace(mode, target, program=program, confirmed=True,
                                       source=source, expected=expected), finish, "正在执行和校验…")

    def choose(mode):
        try:
            if mode == "existing":
                target = filedialog.askdirectory(parent=window, title="选择已有 WJ 工作区", initialdir=str(initial or Path.home()))
                if target:
                    execute(mode, target)
            elif mode == "create":
                target = pick_new()
                if target:
                    execute(mode, target)
            elif mode == "restore":
                source = filedialog.askopenfilename(parent=window, title="选择 WJ 备份", filetypes=[("ZIP", "*.zip")])
                if source:
                    target = pick_new()
                    if target:
                        execute(mode, target, source)
            else:
                source = filedialog.askdirectory(parent=window, title="选择旧 Library 文件夹")
                if source:
                    target = pick_new()
                    if not target:
                        return
                    from wj_legacy_library_migrate import plan
                    def reviewed(report):
                        summary = "原件：{}\n笔记：{}\n大小：{} 字节\n\n确认迁移到新目录？".format(report["files"], report["notes"], report["bytes"])
                        if messagebox.askyesno("预检完成", summary, parent=window):
                            execute(mode, target, source, report["plan_sha256"])
                    work(lambda: plan(source), reviewed, "正在只读预检…")
        except (ValueError, OSError):
            messagebox.showerror("选择失败", "请选择独立的有效目录。原件未被覆盖。", parent=window)

    for mode, title in (("create", "创建全新工作区"), ("existing", "关联已有工作区"),
                        ("migrate", "迁移旧版 Library"), ("restore", "从备份恢复")):
        button = ttk.Button(panel, text=title, command=lambda m=mode: choose(m))
        button.pack(fill="x", pady=6, ipady=5)
        buttons.append(button)
    ttk.Label(panel, textvariable=status, wraplength=530).pack(anchor="w", pady=16)
    def close():
        if not busy:
            window.destroy()
    window.protocol("WM_DELETE_WINDOW", close)
    window.mainloop()
    return selected
