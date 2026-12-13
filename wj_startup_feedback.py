"""Local startup diagnostics; never repair or delete a workspace on failure."""
import sqlite3
from pathlib import Path


class WorkspaceOpenError(RuntimeError):
    pass


def open_workspace(factory, directory):
    root = Path(directory)
    legacy = ((root / 'workspace.sqlite3').exists() or
              (root / 'workspace.sqlite3').is_symlink()) and not (root / 'database' / 'workspace.db').exists()
    try:
        return factory(directory)
    except (OSError, ValueError, sqlite3.Error) as exc:
        reason = str(exc).strip()[:1200] or type(exc).__name__
        message = '工作区未能打开。未启动本地服务。\n原因：' + reason
        if legacy:
            message += ('\n检测到旧版工作区。请保留 workspace.sqlite3、files 及整个旧目录，'
                        '不要删除或覆盖已有目标文件。关闭旧版程序，核查原件和磁盘空间后重试。'
                        '若校验失败，请从可信备份恢复至新的空目录。')
        else:
            message += ('\n请保留当前工作区和已有备份，核查错误原因后重试。'
                        '如需恢复，请选择新的空目录，不要覆盖现有工作区。')
        raise WorkspaceOpenError(message) from exc


def native_error(title, message):
    # A windowed frozen executable may have no console. Prefer the OS dialog,
    # without needing a working Tk or WebView2 installation.
    import ctypes
    result = ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
    if not result:
        raise OSError('Windows error dialog unavailable')


def report_failure(error, argv, *, platform, frozen, stderr, dialog=native_error):
    title = 'Wang 工作区打开失败' if isinstance(error, WorkspaceOpenError) else 'Wang 运行失败'
    message = str(error) or type(error).__name__
    if stderr is not None:
        try:
            print(title + '\n' + message, file=stderr, flush=True)
        except (OSError, ValueError):
            pass
    # Automated restore, smoke tests and headless runs must never wait for a dialog.
    if platform == 'win32' and frozen and not any(arg.split('=', 1)[0] in ('--no-browser', '--self-test', '--restore', '--index-local') for arg in argv):
        try:
            dialog(title, message)
        except Exception:
            pass  # Caller still exits with the original exception, never success.
