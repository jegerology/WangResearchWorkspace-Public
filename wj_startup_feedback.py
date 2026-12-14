"""Local startup diagnostics; never repair or delete a workspace on failure."""
import datetime
import logging
import re
import sqlite3
import tempfile
import traceback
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


def load_webview():
    # Static import so PyInstaller can discover the desktop dependency.
    import webview
    return webview


def write_desktop_failure(error, stage, *, launch_url, config_root):
    """Keep the full exception chain locally, without the workspace session key."""
    details = ''.join(traceback.TracebackException.from_exception(
        error, capture_locals=False).format(chain=True))
    if launch_url:
        details = details.replace(launch_url, '<本地启动链接已隐藏>')
        token = launch_url.rsplit('/_launch/', 1)[-1]
        if token != launch_url and token:
            details = details.replace(token, '<启动凭据已隐藏>')
    details = re.sub(r'(/_launch/)[A-Za-z0-9_-]{20,}', r'\1<启动凭据已隐藏>', details)
    stamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
    for root in (Path(config_root) / 'logs', None):
        try:
            if root is not None:
                root.mkdir(parents=True, exist_ok=True)
            # Unique creation (no overwrite or symlink following at the file).
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n',
                    prefix='wang-desktop-startup-', suffix='.log', dir=root, delete=False) as log:
                log.write(f'UTC: {stamp}\n阶段: {stage}\n后端: edgechromium\n\n')
                log.write(details)
            return Path(log.name)
        except Exception:
            # Diagnostics must not hide the original desktop failure or block fallback.
            continue
    return None


class _DesktopBackendLog(logging.Handler):
    """Record the first backend error and an explicit initialization failure locally."""
    def __init__(self, url, config_root, record):
        super().__init__(logging.ERROR)
        self.url = url
        self.config_root = config_root
        self.record = record
        self.window = None
        self.loaded = False
        self.attempted = False
        self.initialization_failed = False
        self.path = None

    def mark_loaded(self):
        self.loaded = True

    def observe(self, window):
        self.window = window
        try:
            window.events.loaded += self.mark_loaded
        except Exception:
            # Without lifecycle observation, do not capture later page errors.
            self.loaded = True

    def detach(self):
        if self.window is not None:
            try:
                self.window.events.loaded -= self.mark_loaded
            except Exception:
                pass

    def has_loaded(self):
        if not self.loaded and self.window is not None:
            try:
                if self.window.events.loaded.is_set():
                    self.loaded = True
            except Exception:
                # No reliable observation: do not infer failed initialization.
                self.loaded = True
        return self.loaded

    def emit(self, entry):
        try:
            if self.has_loaded():
                return
            # This is the exact message emitted by pywebview 6.2.1 when
            # CoreWebView2InitializationCompleted reports IsSuccess=False.
            failed = entry.getMessage().startswith('WebView2 initialization failed with exception:')
            if self.initialization_failed or (self.attempted and not failed):
                return
            self.attempted = True
            if failed:
                self.initialization_failed = True
                # Preserve failure independently of whether diagnostics can be written.
                self.path = None
            message = self.format(entry)[:16384]
            stage = 'webview_initialization_failed' if failed else 'webview_backend_error'
            self.path = self.record(RuntimeError(message), stage,
                                    launch_url=self.url, config_root=self.config_root)
        except Exception:
            # A third-party logger must never interrupt native startup.
            pass


def start_desktop(url, *, config_root, load=load_webview, record=write_desktop_failure):
    """Return (started, failure log). Browser fallback stays in the caller."""
    stage = 'import_webview'
    backend = _DesktopBackendLog(url, config_root, record)
    logger = logging.getLogger('pywebview')
    try:
        webview = load()
        logger.addHandler(backend)
        stage = 'create_window'
        window = webview.create_window('Wang · Research Workspace', url, width=1380, height=900,
                                       min_size=(900, 620))
        backend.observe(window)
        stage = 'start_edgechromium'
        webview.start(gui='edgechromium', debug=False)
        if backend.initialization_failed and not backend.has_loaded():
            return False, backend.path
        return True, None
    except Exception as error:
        try:
            path = record(error, stage, launch_url=url, config_root=config_root)
        except Exception:
            # Even formatting or opening diagnostics may fail; preserve the local fallback.
            path = None
        return False, path or backend.path
    finally:
        logger.removeHandler(backend)
        backend.detach()
        backend.close()


def desktop_fallback_text(log_path, browser_started):
    result = ('桌面窗口不可用，已请求使用浏览器打开工作台。' if browser_started else
              '桌面窗口不可用，未能自动打开浏览器。请点击「打开工作台」重试。')
    lines = [result, '关闭本窗口以停止工作台。']
    lines.append(f'诊断日志：{log_path}' if log_path else '诊断日志未能写入。')
    return '\n'.join(lines)
