"""Integration regressions for migration publication; synthetic data only."""
import io
import os
import subprocess
import sys
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

class MigrationStoreTests(unittest.TestCase):
    def test_legacy_copy_failure_preserves_source_and_allows_retry(self):
        import app
        from wj_core import asset_path, file_sha
        with tempfile.TemporaryDirectory() as td, patch.object(app,'LIBRARY',Path(td)/'no-seed'):
            root=Path(td).resolve()
            src=app.Store(root/'current')
            item=src.import_file('fixture.txt',io.BytesIO(b'original'),8)
            note=src.save_note({'title':'migration','body':'original','attachments':[item['id']]})
            row=src.file_row(item['id'])
            old=root/'legacy'
            (old/'files').mkdir(parents=True)
            olddb=old/'workspace.sqlite3'
            with closing(sqlite3.connect(src.db)) as s,closing(sqlite3.connect(olddb)) as d:
                s.backup(d)
            oldasset=old/'files'/row['sha']
            oldasset.write_bytes(b'original')
            before=file_sha(olddb)
            with patch('wj_migration_copy.publish_database',side_effect=OSError('synthetic publication failure')):
                with self.assertRaises(OSError):app.Store(old)
            self.assertFalse((old/'database'/'workspace.db').exists())
            self.assertEqual(file_sha(olddb),before)
            self.assertEqual(oldasset.read_bytes(),b'original')
            self.assertEqual(asset_path(old,row['sha'],row['name']).read_bytes(),b'original')
            restored=app.Store(old)
            self.assertEqual(restored.get_note(note['id'])['attachments'],[item['id']])
            self.assertEqual(file_sha(olddb),before)
            self.assertEqual(oldasset.read_bytes(),b'original')

    def test_legacy_corruption_cli_reports_safe_recovery_without_launch(self):
        import app
        from wj_core import file_sha
        with tempfile.TemporaryDirectory() as td, patch.object(app,'LIBRARY',Path(td)/'no-seed'):
            root=Path(td).resolve()
            src=app.Store(root/'current')
            item=src.import_file('fixture.txt',io.BytesIO(b'original'),8)
            row=src.file_row(item['id'])
            old=root/'legacy'
            (old/'files').mkdir(parents=True)
            olddb=old/'workspace.sqlite3'
            with closing(sqlite3.connect(src.db)) as s,closing(sqlite3.connect(olddb)) as d:
                s.backup(d)
            oldasset=old/'files'/row['sha']
            oldasset.write_bytes(b'badbytes')
            old_hash=file_sha(olddb)
            config=root/'config'
            config.mkdir()
            env={**os.environ,'HOME':str(config),'USERPROFILE':str(config),
                 'LOCALAPPDATA':str(config),'APPDATA':str(config),'PYTHONIOENCODING':'utf-8'}
            result=subprocess.run([sys.executable,str(Path(app.__file__).resolve()),
                                   '--data-dir',str(old),'--no-browser'],
                                  capture_output=True,text=True,encoding='utf-8',env=env,timeout=30)
            self.assertNotEqual(result.returncode,0)
            self.assertNotIn('http://127.0.0.1:',result.stdout)
            for phrase in ('工作区未能打开','未启动本地服务','迁移原件校验失败','workspace.sqlite3','新的空目录'):
                self.assertIn(phrase,result.stderr)
            self.assertFalse((old/'database'/'workspace.db').exists())
            self.assertFalse((config/'WangResearchWorkspace'/'location.json').exists())
            self.assertEqual(file_sha(olddb),old_hash)
            self.assertEqual(oldasset.read_bytes(),b'badbytes')

if __name__=='__main__':unittest.main()
