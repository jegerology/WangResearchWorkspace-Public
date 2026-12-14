import io
import logging
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch
from wj_startup_feedback import (WorkspaceOpenError, desktop_fallback_text, open_workspace,
                                 report_failure, start_desktop, write_desktop_failure)


class StartupFeedbackTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.dialog = Mock()
        self.stderr = io.StringIO()

    def test_open_success_returns_original_store(self):
        store = object()
        factory = Mock(return_value=store)
        self.assertIs(open_workspace(factory, self.root), store)
        factory.assert_called_once_with(self.root)

    def test_legacy_failure_explains_retention_and_retry(self):
        old = self.root / 'workspace.sqlite3'
        old.write_bytes(b'old database')
        files = self.root / 'files'
        files.mkdir()
        asset = files / 'original'
        asset.write_bytes(b'original bytes')
        failure = ValueError('迁移原件校验失败')
        with self.assertRaises(WorkspaceOpenError) as caught:
            open_workspace(Mock(side_effect=failure), self.root)
        self.assertIs(caught.exception.__cause__, failure)
        message = str(caught.exception)
        for part in ('未启动本地服务', '迁移原件校验失败', 'workspace.sqlite3', '新的空目录'):
            self.assertIn(part, message)
        self.assertEqual(old.read_bytes(), b'old database')
        self.assertEqual(asset.read_bytes(), b'original bytes')
        self.assertFalse((self.root/'database').exists())

    def test_existing_workspace_error_does_not_claim_legacy(self):
        for failure in (sqlite3.DatabaseError('bad database'), OSError('disk full')):
            with self.subTest(failure=failure), self.assertRaises(WorkspaceOpenError) as caught:
                open_workspace(Mock(side_effect=failure), self.root)
            self.assertIn(str(failure), str(caught.exception))
            self.assertNotIn('检测到旧版', str(caught.exception))

    def test_unexpected_programming_error_propagates(self):
        with self.assertRaises(TypeError):
            open_workspace(Mock(side_effect=TypeError('bug')), self.root)

    def test_frozen_windows_dialog_and_headless_exclusions(self):
        error = WorkspaceOpenError('synthetic open failure')
        report_failure(error, [], platform='win32', frozen=True, stderr=None, dialog=self.dialog)
        self.dialog.assert_called_once_with('Wang 工作区打开失败', str(error))
        self.dialog.reset_mock()
        for flag in ('--no-browser', '--self-test', '--restore', '--restore=fixture.zip'):
            report_failure(error, [flag], platform='win32', frozen=True, stderr=self.stderr, dialog=self.dialog)
        report_failure(error, [], platform='linux', frozen=True, stderr=self.stderr, dialog=self.dialog)
        self.dialog.assert_not_called()
        self.assertIn(str(error), self.stderr.getvalue())

    def test_dialog_failure_does_not_mask_original_error(self):
        self.dialog.side_effect = OSError('dialog unavailable')
        report_failure(RuntimeError('shutdown failure'), [], platform='win32', frozen=True,
                       stderr=self.stderr, dialog=self.dialog)
        self.dialog.assert_called_once_with('Wang 运行失败', 'shutdown failure')
        self.assertIn('shutdown failure', self.stderr.getvalue())


class DesktopFailureTests(unittest.TestCase):
    def setUp(self):
        ctx = tempfile.TemporaryDirectory()
        self.addCleanup(ctx.cleanup)
        self.root = Path(ctx.name)
        self.key = 'synthetic-session-key-not-for-disclosure'
        self.url = 'http://127.0.0.1:51234/_launch/' + self.key

    def test_start_success_has_no_diagnostics(self):
        webview = Mock()
        recorder = Mock()
        self.assertEqual(start_desktop(self.url, config_root=self.root,
                                       load=lambda: webview, record=recorder), (True, None))
        recorder.assert_not_called()
        webview.start.assert_called_once_with(gui='edgechromium', debug=False)

    def test_stage_and_full_exception_chain_without_launch_credentials(self):
        for name in ('import_webview', 'create_window', 'start_edgechromium'):
            with self.subTest(stage=name):
                def broken(*args, **kw):
                    try:
                        raise FileNotFoundError('合成 DLL 未加载')
                    except OSError as cause:
                        raise RuntimeError(self.url + ' ' + self.key) from cause
                webview = Mock()
                loader = broken if name == 'import_webview' else lambda: webview
                if name == 'create_window':
                    webview.create_window.side_effect = broken
                if name == 'start_edgechromium':
                    webview.start.side_effect = broken
                started, path = start_desktop(self.url, config_root=self.root, load=loader)
                self.assertFalse(started)
                self.assertEqual(path.parent, self.root / 'logs')
                log = path.read_text(encoding='utf-8')
                for item in (name, '合成 DLL 未加载', 'FileNotFoundError', 'RuntimeError', 'Traceback'):
                    self.assertIn(item, log)
                self.assertNotIn(self.url, log)
                self.assertNotIn(self.key, log)
        self.assertEqual(len(list((self.root / 'logs').glob('*.log'))), 3)

    def test_unwritable_config_keeps_temp_log(self):
        config = self.root / 'not-a-directory'
        config.write_text('unchanged', encoding='utf-8')
        with patch('tempfile.tempdir', str(self.root)):
            path = write_desktop_failure(OSError('synthetic'), 'import_webview',
                                         launch_url=self.url, config_root=config)
        self.assertEqual(path.parent, self.root)
        self.assertIn('OSError: synthetic', path.read_text(encoding='utf-8'))
        self.assertEqual(config.read_text(encoding='utf-8'), 'unchanged')

    def test_backend_error_logged_once_before_loaded(self):
        logger = logging.getLogger('pywebview')
        webview = Mock()
        window = webview.create_window.return_value
        event = MagicMock()
        event.__iadd__.return_value = event
        event.__isub__.return_value = event
        event.is_set.return_value = False
        window.events.loaded = event
        before = tuple(logger.handlers)
        def start(**kw):
            logger.error('synthetic backend failure %s', self.url)
            logger.error('second synthetic failure')
        webview.start.side_effect = start
        self.assertEqual(start_desktop(self.url, config_root=self.root,
                                       load=lambda: webview), (True, None))
        logs = list((self.root / 'logs').glob('*.log'))
        self.assertEqual(len(logs), 1)
        text = logs[0].read_text(encoding='utf-8')
        self.assertIn('webview_backend_error', text)
        self.assertIn('synthetic backend failure', text)
        self.assertNotIn(self.key, text)
        self.assertNotIn('second synthetic failure', text)
        self.assertEqual(tuple(logger.handlers), before)

    def test_backend_error_after_loaded_is_not_recorded(self):
        logger = logging.getLogger('pywebview')
        webview = Mock()
        event = MagicMock()
        event.__iadd__.return_value = event
        event.__isub__.return_value = event
        event.is_set.return_value = True
        webview.create_window.return_value.events.loaded = event
        webview.start.side_effect = lambda **kw: logger.error('synthetic later error')
        recorder = Mock()
        start_desktop(self.url, config_root=self.root, load=lambda: webview, record=recorder)
        recorder.assert_not_called()

    def test_later_navigation_cannot_reenable_startup_logging(self):
        logger = logging.getLogger('pywebview')
        webview = Mock()
        event = MagicMock()
        event.__iadd__.return_value = event
        event.__isub__.return_value = event
        event.is_set.return_value = False
        webview.create_window.return_value.events.loaded = event
        def start(**kw):
            event.__iadd__.call_args.args[0]()
            logger.error('synthetic later navigation error')
        webview.start.side_effect = start
        recorder = Mock()
        start_desktop(self.url, config_root=self.root, load=lambda: webview, record=recorder)
        recorder.assert_not_called()
        event.__isub__.assert_called_once()

    def test_recorder_failure_does_not_prevent_fallback(self):
        recorder = Mock(side_effect=RuntimeError('synthetic diagnostic failure'))
        started, path = start_desktop(self.url, config_root=self.root,
                                      load=Mock(side_effect=ImportError('synthetic')),
                                      record=recorder)
        self.assertEqual((started, path), (False, None))
        recorder.assert_called_once()

    def test_traceback_formatting_failure_does_not_prevent_fallback(self):
        with patch('wj_startup_feedback.traceback.TracebackException.from_exception',
                   side_effect=RuntimeError('synthetic formatting failure')):
            self.assertEqual(start_desktop(self.url, config_root=self.root,
                                           load=Mock(side_effect=ImportError('synthetic'))),
                             (False, None))

    def test_write_failure_does_not_block_browser_and_copy_has_real_newline(self):
        with patch('tempfile.NamedTemporaryFile', side_effect=PermissionError('synthetic')):
            started, path = start_desktop(self.url, config_root=self.root,
                                          load=Mock(side_effect=ImportError('synthetic')))
        self.assertEqual((started, path), (False, None))
        for browser in (True, False):
            label = desktop_fallback_text(path, browser)
            self.assertEqual(len(label.splitlines()), 3)
            self.assertNotIn(r'\n', label)
            self.assertIn('诊断日志未能写入', label)
        self.assertIn('未能自动打开', desktop_fallback_text(path, False))
        self.assertIn(str(self.root), desktop_fallback_text(self.root, True))


class DesktopStateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.url = 'http://127.0.0.1:12345/_launch/synthetic-private-token-not-real'
        self.logger = logging.getLogger('pywebview')
        self.webview = Mock()
        self.event = MagicMock()
        self.event.__iadd__.return_value = self.event
        self.event.__isub__.return_value = self.event
        self.event.is_set.return_value = False
        self.webview.create_window.return_value.events.loaded = self.event

    def fail(self):
        self.logger.error('WebView2 initialization failed with exception:\n %s', self.url)

    def run_gui(self, action, **kwargs):
        self.webview.start.side_effect = lambda **kw: action()
        before = tuple(self.logger.handlers)
        result = start_desktop(self.url, config_root=self.root,
                               load=lambda: self.webview, **kwargs)
        self.assertEqual(tuple(self.logger.handlers), before)
        self.event.__isub__.assert_called_once()
        return result

    def test_normal_close_without_failure(self):
        self.assertEqual(self.run_gui(lambda: None), (True, None))
        self.assertFalse((self.root / 'logs').exists())

    def test_explicit_init_failure_returns_fallback_with_log(self):
        started, path = self.run_gui(self.fail)
        self.assertFalse(started)
        text = path.read_text(encoding='utf-8')
        self.assertIn('webview_initialization_failed', text)
        self.assertNotIn(self.url, text)
        self.assertNotIn('synthetic-private-token-not-real', text)

    def test_failure_even_if_log_cannot_be_written(self):
        for recorder in (Mock(return_value=None), Mock(side_effect=OSError('synthetic'))):
            with self.subTest(recorder=recorder):
                self.event.__isub__.reset_mock()
                self.assertEqual(self.run_gui(self.fail, record=recorder), (False, None))
                recorder.assert_called_once()

    def test_generic_error_does_not_trigger_fallback(self):
        self.assertEqual(self.run_gui(lambda: self.logger.error('ordinary error')), (True, None))
        self.assertEqual(len(list((self.root / 'logs').glob('*.log'))), 1)

    def test_generic_then_init_failure_prioritizes_real_failure(self):
        def action():
            self.logger.error('ordinary error')
            self.fail()
            self.fail()
        started, path = self.run_gui(action)
        self.assertFalse(started)
        self.assertIn('webview_initialization_failed', path.read_text(encoding='utf-8'))
        self.assertEqual(len(list((self.root / 'logs').glob('*.log'))), 2)

    def test_recovery_after_initial_failure_latches_loaded(self):
        def action():
            self.fail()
            self.event.__iadd__.call_args.args[0]()
            self.event.is_set.return_value = False
            self.fail()
        self.assertEqual(self.run_gui(action), (True, None))
        self.assertEqual(len(list((self.root / 'logs').glob('*.log'))), 1)

    def test_load_flag_set_on_return_prevents_fallback(self):
        def action():
            self.fail()
            self.event.is_set.return_value = True
        self.assertEqual(self.run_gui(action), (True, None))

    def test_after_load_does_not_record_startup_error(self):
        def action():
            self.event.__iadd__.call_args.args[0]()
            self.fail()
        recorder = Mock()
        self.assertEqual(self.run_gui(action, record=recorder), (True, None))
        recorder.assert_not_called()

    def test_unobservable_lifecycle_does_not_infer_failure(self):
        self.event.__iadd__.side_effect = RuntimeError('synthetic subscription failure')
        recorder = Mock()
        self.assertEqual(self.run_gui(self.fail, record=recorder), (True, None))
        recorder.assert_not_called()


if __name__ == '__main__':
    unittest.main()
