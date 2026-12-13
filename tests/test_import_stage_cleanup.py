import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import contextmanager
from unittest.mock import patch
from app import Store

class ImportStageCleanup(unittest.TestCase):
    def test_busy_writer_does_not_leave_unpublished_original(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            with patch('app.LIBRARY',root/'no-seed'):
                store=Store(root/'workspace')
            store.import_file('old.txt',io.BytesIO(b'old'),3)
            before=set(store.dir.iterdir())
            catalog=store.list_files()
            original=store.connect
            @contextmanager
            def short_wait():
                with original() as c:
                    c.execute('PRAGMA busy_timeout=10')
                    yield c
            with original() as writer:
                writer.execute('BEGIN IMMEDIATE')
                with patch.object(store,'connect',short_wait):
                    with self.assertRaises(sqlite3.OperationalError) as exc:
                        store.import_file('busy.txt',io.BytesIO(b'test'),4)
                    self.assertEqual(exc.exception.sqlite_errorcode,sqlite3.SQLITE_BUSY)
            self.assertEqual(set(store.dir.iterdir()),before)
            self.assertEqual(store.list_files(),catalog)
            result=store.import_file('busy.txt',io.BytesIO(b'test'),4)
            self.assertIsNotNone(store.file_row(result['id']))
            self.assertEqual(set(store.dir.iterdir()),before)

if __name__=='__main__':unittest.main()
