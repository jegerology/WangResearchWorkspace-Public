"""Run with python tooling/storage_regression.py. Uses ~2.1 GiB of temp space.

Run the lock contention check separately with:
python tooling/storage_regression.py LockContention

Synthetic Store and offline ZIP round-trip only. RSS is the process high-water
mark (including fixture generation), not an isolated allocation measurement.
"""
import errno
import io
import json
import random
import shutil
import sqlite3
import statistics
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
from wj_archive_policy import FREE_RESERVE, read, save
from wj_core import asset_path, file_sha, workspace_restore

MIB = 1024**2


def peak_mib():
    if sys.platform in ('linux', 'darwin'):
        import resource
        unit = MIB if sys.platform == 'darwin' else 1024
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / unit, 2)
    return None


def measure(name, operation, *args):
    start = time.perf_counter()
    result = operation(*args)
    print(json.dumps(dict(stage=name, seconds=round(time.perf_counter()-start, 5),
                          peak_rss_mib=peak_mib())), flush=True)
    return result


class BoundedStream:
    def __init__(self, source):
        self.source = source
        self.total = self.largest = 0

    def read(self, n):
        if not 0 < n <= MIB:
            raise AssertionError(f'unbounded read: {n}')
        self.largest = max(self.largest, n)
        block = self.source.read(n)
        self.total += len(block)
        return block


class SyntheticStore(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        # Never seed from a user's adjacent Library.
        self.enterContext(patch.object(app, 'LIBRARY', self.root / 'no-seed'))
        self.store = measure('fresh_store', app.Store, self.root / '合成 工作区')
        self.old = self.store.import_file('old.txt', io.BytesIO(b'old'), 3)

    def set_limit(self, limit):
        return save(self.store, dict(expected_revision=read(self.store)['revision'],
                                     max_file_bytes=limit), app.Conflict)


class LockContention(SyntheticStore):
    def test_staged_file_cleanup_after_busy_timeout(self):
        # Hold an independent SQLite writer through the production busy timeout.
        # Keep the normal Store timeout and let its real transaction fail.
        store = self.store
        catalog = store.list_files()
        before = set(store.dir.iterdir())
        with store.connect() as writer:
            writer.execute('BEGIN IMMEDIATE')
            with self.assertRaises(sqlite3.OperationalError) as failure:
                store.import_file('busy.txt', io.BytesIO(b'test'), 4)
            self.assertEqual(failure.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
        self.assertEqual(store.list_files(), catalog)
        self.assertEqual(set(store.dir.iterdir()), before, 'unpublished original left behind')


class StorageRegression(SyntheticStore):
    def test_interrupted_and_unsupported(self):
        store = self.store
        before = set(store.dir.rglob('*'))
        catalog = store.list_files()
        with self.assertRaisesRegex(ValueError, '不支持'):
            store.import_file('unknown.wjunknown', io.BytesIO(b'x'), 1)
        with self.assertRaisesRegex(ValueError, '中断'):
            store.import_file('short.txt', io.BytesIO(b'a'*MIB), MIB+1)
        ample = shutil.disk_usage(store.dir)
        low = ample._replace(free=FREE_RESERVE)
        # Admit and write the first chunk before disk pressure appears.
        with patch('wj_archive_policy.shutil.disk_usage', side_effect=[ample, ample, low]):
            with self.assertRaisesRegex(ValueError, '磁盘'):
                store.import_file('partial.txt', io.BytesIO(b'b'*(MIB+1)), MIB+1)
        with patch('app.os.fsync', side_effect=OSError(errno.ENOSPC, 'synthetic full disk')):
            with self.assertRaises(OSError) as failure:
                store.import_file('flush.txt', io.BytesIO(b'bad'), 3)
            self.assertEqual(failure.exception.errno, errno.ENOSPC)
        self.assertEqual(store.list_files(), catalog)
        self.assertEqual(set(store.dir.rglob('*')), before)

    def test_record_write_during_staging(self):
        store = self.store
        entered, resume = threading.Event(), threading.Event()

        class SlowStream(io.BytesIO):
            def read(self, n):
                entered.set()
                if not resume.wait(10):
                    raise TimeoutError('staging held the record lock')
                return super().read(n)

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(store.import_file, 'slow.txt', SlowStream(b'abc'), 3)
            try:
                self.assertTrue(entered.wait(5))
                self.assertTrue(store.import_lock.locked())
                note = store.save_note({'title': 'synthetic', 'attachments': [self.old['id']]})
                self.assertEqual(store.get_note(note['id']), note)
            finally:
                resume.set()
            self.assertEqual(future.result(timeout=5)['size'], 3)

    def test_note_search(self):
        # Populate via the public Store path, excluding setup from query time.
        for i in range(1000):
            self.store.save_note({'title': f'synthetic-{i:04}', 'body': '正文' * 256})
        timings = []
        for _ in range(50):
            start = time.perf_counter()
            matches = self.store.list_notes('synthetic-007')
            timings.append((time.perf_counter()-start)*1000)
            self.assertEqual(len(matches), 10)
        print(json.dumps(dict(query='Store.list_notes', rows=1000, repetitions=len(timings),
                              median_ms=round(statistics.median(timings), 4),
                              p95_ms=round(sorted(timings)[47], 4))), flush=True)

    def test_large_offline_roundtrip(self):
        store = self.store
        self.assertGreater(shutil.disk_usage(self.root).free, 2500*MIB,
                           'need at least 2500 MiB free in temp')
        original = self.root / 'synthetic.zip'
        # Incompressible fixture exercises a backup larger than the browser
        # restore budget without changing that separate safety boundary.
        rng = random.Random(133)
        with zipfile.ZipFile(original, 'x', zipfile.ZIP_STORED) as z:
            with z.open('synthetic.bin', 'w') as out:
                for _ in range(513):
                    out.write(rng.randbytes(MIB))
        size = original.stat().st_size
        expected = file_sha(original)
        self.assertEqual(read(store)['max_file_bytes'], 512*MIB)
        with original.open('rb') as source:
            stream = BoundedStream(source)
            with self.assertRaisesRegex(ValueError, '容量'):
                store.import_file(original.name, stream, size)
            self.assertEqual(stream.total, 0)
            self.set_limit(size)
            saved = measure('import', store.import_file, original.name, stream, size)
            self.assertEqual(stream.total, size)
            self.assertFalse(saved['indexed'])
            print(json.dumps(dict(original_bytes=size, largest_read=stream.largest)))
        original.unlink()
        self.set_limit(0)
        extra = store.import_file('new.txt', io.BytesIO(b'added'), 5)
        policy = self.set_limit(1)
        note = store.save_note({'title': 'v1', 'attachments': [self.old['id'], saved['id']]})
        current = store.save_note({**note, 'title': 'v2', 'attachments': [extra['id']]})
        archive = self.root / '备份.zip'
        measure('backup', store.backup, archive)
        print(json.dumps(dict(backup_bytes=archive.stat().st_size)))
        self.assertGreater(archive.stat().st_size, 512*MIB)
        with self.assertRaises(FileExistsError):
            workspace_restore(archive, store.dir)
        destination = measure('restore', workspace_restore, archive, self.root / '独立 还原')
        restored = measure('reopen', app.Store, destination)
        for workspace in (store, restored):
            self.assertEqual(read(workspace), policy)
            self.assertEqual(workspace.get_note(note['id']), current)
            self.assertEqual(workspace.history(note['id']), [note])
            self.assertEqual(len(workspace.list_files()), 3)
            row = workspace.file_row(saved['id'])
            self.assertEqual((row['size'], row['sha']), (size, expected))
            self.assertEqual(file_sha(asset_path(workspace.dir, expected, row['name'])), expected)
            with workspace.connect() as db:
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
        timings = []
        for _ in range(100):
            start = time.perf_counter()
            row = restored.file_row(saved['id'])
            timings.append((time.perf_counter()-start)*1000)
            self.assertEqual(row['sha'], expected)
        print(json.dumps(dict(query='Store.file_row', rows=3, repetitions=len(timings),
                              median_ms=round(statistics.median(timings), 4),
                              p95_ms=round(sorted(timings)[94], 4))), flush=True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
