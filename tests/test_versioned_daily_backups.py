import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import Store
from wj_core import workspace_restore

class VersionedDailyBackups(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.store=Store(self.root/'workspace')

    def test_same_day_distinct_restore_and_failure_preserves(self):
        n=self.store.save_note({'title':'before','body':'first'})
        first=self.store.daily_backup()
        old=first.read_bytes()
        self.store.save_note({**n,'body':'second'})
        with patch.object(self.store,'backup',side_effect=OSError('synthetic failure')):
            with self.assertRaises(OSError):self.store.daily_backup()
        self.assertEqual(first.read_bytes(),old)
        second=self.store.daily_backup()
        self.assertNotEqual(first,second)
        self.assertEqual(first.read_bytes(),old)
        a=Store(workspace_restore(first,self.root/'restore-first'))
        b=Store(workspace_restore(second,self.root/'restore-second'))
        self.assertEqual(a.get_note(n['id'])['body'],'first')
        self.assertEqual(b.get_note(n['id'])['body'],'second')

    def test_old_daily_name_recognized_and_unrelated_untouched(self):
        other=self.store.dir/'backups'/'research-milestone.zip'
        other.write_bytes(b'do not prune')
        old=self.store.dir/'backups'/'WJ_2026-01-01.zip'
        old.write_bytes(b'legacy naming fixture')
        self.assertIn(old,[p for _,p in self.store.daily_snapshots()])
        self.store.daily_backup()
        self.assertEqual(other.read_bytes(),b'do not prune')

    def test_same_day_corrupt_newer_names_never_prune_valid_history(self):
        import datetime
        note=self.store.save_note({'title':'historical','body':'first'})
        first=self.store.daily_backup()
        original=first.read_bytes()
        day=datetime.date.today().isoformat()
        directory=self.store.dir/'backups'
        # Both names sort ahead of ordinary daytime snapshots but are invalid ZIPs.
        for suffix in ('235959_999999_aaaaaaaaaaaa','235959_999999_bbbbbbbbbbbb'):
            (directory/('WJ_'+day+'_'+suffix+'.zip')).write_bytes(b'damaged')
        self.store.save_note({**note,'body':'second'})
        second=self.store.daily_backup()
        self.assertNotEqual(first,second)
        self.assertEqual(first.read_bytes(),original)
        restored=Store(workspace_restore(first,self.root/'historical-restore'))
        self.assertEqual(restored.get_note(note['id'])['body'],'first')

    def test_old_days_are_not_pruned_by_unverified_date_names(self):
        import datetime
        directory=self.store.dir/'backups'
        today=datetime.date.today()
        # Keep an old byte sentinel even when many more recent names exist.
        old=directory/('WJ_'+(today-datetime.timedelta(days=90)).isoformat()+'.zip')
        old.write_bytes(b'old historical recovery data')
        for days in range(1,35):
            (directory/('WJ_'+(today-datetime.timedelta(days=days)).isoformat()+'.zip')).write_bytes(b'unverified')
        self.store.daily_backup()
        self.assertEqual(old.read_bytes(),b'old historical recovery data')

if __name__=='__main__':unittest.main()
