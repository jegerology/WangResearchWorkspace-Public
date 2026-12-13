import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from wj_startup_feedback import WorkspaceOpenError, open_workspace, report_failure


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


if __name__ == '__main__':
    unittest.main()
