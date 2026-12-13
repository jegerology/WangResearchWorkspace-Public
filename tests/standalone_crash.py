"""Independent hard-exit check: python tests/standalone_crash.py -v."""
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app
from wj_core import WorkspaceLock, asset_path, file_sha


class HardExit(unittest.TestCase):
    def test_partial_original_does_not_linger_after_restart(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(app, 'LIBRARY', Path(temp)/'no-seed'):
            root = Path(temp)/'workspace'
            store = app.Store(root)
            old = store.import_file('old.txt', io.BytesIO(b'prior'), 5)
            catalog = store.list_files()
            result = subprocess.run([sys.executable, '-c', """
import os, sys, app
from pathlib import Path
app.LIBRARY = Path(sys.argv[1]).parent/'no-seed'

class CrashOnSecondRead:
    written = False

    def read(self, n):
        if self.written:
            os._exit(81)
        self.written = True
        return b'x' * n

with app.WorkspaceLock(Path(sys.argv[1])):
    app.Store(sys.argv[1]).import_file('partial.txt', CrashOnSecondRead(), 1024**2+1)
""", root], cwd=ROOT, timeout=30)
            self.assertEqual(result.returncode, 81)
            with WorkspaceLock(root):
                reopened = app.Store(root)
                self.assertEqual(reopened.list_files(), catalog)
                row = reopened.file_row(old['id'])
                self.assertEqual(file_sha(asset_path(root, row['sha'], row['name'])), row['sha'])
                archive = Path(temp)/'snapshot.zip'
                reopened.backup(archive)
                with zipfile.ZipFile(archive) as z:
                    self.assertFalse(any('.wj-original-' in name for name in z.namelist()))
                leftovers = [(p.relative_to(root).as_posix(), p.stat().st_size)
                             for p in root.glob('.wj-original-*/*')]
                self.assertEqual(leftovers, [], 'unpublished original bytes remain after restart')


if __name__ == '__main__':
    unittest.main()
