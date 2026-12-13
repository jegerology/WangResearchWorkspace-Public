import datetime
import unittest
from pathlib import Path
from unittest.mock import Mock
from wj_backup_status import BackupStatus

class BackupStatusTests(unittest.TestCase):
    def setUp(self):
        self.status=BackupStatus()
        self.store=Mock()
        self.store.daily_snapshots.return_value=[]
        self.store.daily_backup.return_value=Path('new.zip')
    def test_success_and_copy(self):
        self.assertEqual(self.status.attempt(self.store,'startup').name,'new.zip')
        self.assertEqual(self.status.snapshot()['state'],'created')
        copy=self.status.snapshot();copy['state']='wrong'
        self.assertEqual(self.status.snapshot()['state'],'created')
    def test_existing_name_is_not_verification(self):
        self.store.daily_snapshots.return_value=[(datetime.date.today(),Path('old.zip'))]
        self.assertIsNone(self.status.attempt(self.store,'startup',skip_existing=True))
        self.store.daily_backup.assert_not_called()
        self.assertEqual(self.status.snapshot()['state'],'existing_unverified')
    def test_failure_and_retry(self):
        self.store.daily_backup.side_effect=OSError('private path')
        self.assertIsNone(self.status.attempt(self.store,'startup'))
        self.assertEqual(self.status.snapshot()['state'],'failed')
        self.assertNotIn('private path',str(self.status.snapshot()))
        self.store.daily_backup.side_effect=None
        self.status.attempt(self.store,'manual',raise_failure=True)
        self.assertEqual(self.status.snapshot()['state'],'created')
    def test_manual_failure_is_not_swallowed(self):
        self.store.daily_backup.side_effect=ValueError('failed')
        with self.assertRaises(ValueError):self.status.attempt(self.store,'manual',raise_failure=True)
        self.assertEqual(self.status.snapshot()['state'],'failed')
    def test_unexpected_bug_not_swallowed(self):
        self.store.daily_backup.side_effect=TypeError('bug')
        with self.assertRaises(TypeError):self.status.attempt(self.store,'startup')

if __name__=='__main__':unittest.main()
