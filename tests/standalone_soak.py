"""Bounded, synthetic load probe. Run with python tests/standalone_soak.py.

Set WJ_SOAK_SECONDS for a longer observation. Never uses an existing workspace.
RSS includes the HTTP client and server in the same process. Descriptor counts
and current RSS use Linux procfs when available. Durations are not pass gates.
"""
from contextlib import closing
from http.client import HTTPConnection
import json
import math
import os
from pathlib import Path
import statistics
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app


def resources():
    sample = dict(threads=threading.active_count())
    proc = Path('/proc/self')
    if sys.platform == 'linux' and proc.is_dir():
        sample['fds'] = len(list((proc / 'fd').iterdir()))
        for line in (proc / 'status').read_text().splitlines():
            key, value = line.split(':', 1)
            if key in ('VmRSS', 'VmHWM'):
                sample[key + '_MiB'] = round(int(value.split()[0]) / 1024, 2)
    return sample


def emit(**fields):
    print(json.dumps(dict(**fields, **resources())), flush=True)


class StandaloneSoak(unittest.TestCase):
    def test_search_and_session(self):
        duration = int(os.getenv('WJ_SOAK_SECONDS', '120'))
        self.assertGreater(duration, 0)
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(app, 'LIBRARY', root / 'no-seed'))
        baseline = resources()
        store = app.Store(root / 'workspace')
        query = 'synthetic-0007'
        expected = [f'synthetic-{n:05}' for n in range(70, 80)]
        for i in range(1, 10001):
            store.save_note(dict(title=f'synthetic-{i:05}', body='正文' * 256))
            if i not in (1000, 10000):
                continue
            with store.connect() as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM notes').fetchone()[0], i)
            samples = []
            for _ in range(50):
                start = time.perf_counter()
                hits = store.list_notes(query)
                samples.append(1000 * (time.perf_counter() - start))
                self.assertEqual([row['title'] for row in hits], expected)
            emit(query='Store.list_notes', rows=i, repetitions=len(samples),
                 median_ms=round(statistics.median(samples), 3),
                 p95_ms=round(sorted(samples)[math.ceil(0.95 * len(samples)) - 1], 3))

        with app.WorkspaceServer(0, store) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                self.exercise_http(server, query, expected, duration)
            finally:
                server.shutdown()
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive())
        with store.connect() as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
        final = resources()
        emit(stage='after_shutdown', baseline=baseline)
        for key in ('threads', 'fds'):
            if key in baseline:
                self.assertEqual(final[key], baseline[key], key)

    def exercise_http(self, server, query, expected, duration):
        def request(path, cookie=None):
            headers = {} if cookie is None else {'Cookie': cookie}
            with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=15)) as http:
                http.request('GET', path, headers=headers)
                response = http.getresponse()
                raw = response.read()
                if cookie is None:
                    self.assertEqual(response.status, 303)
                    return response.getheader('Set-Cookie').split(';')[0]
                self.assertEqual(response.status, 200)
                return json.loads(raw)

        cookie = request('/_launch/' + server.launch_key)
        self.assertEqual(request('/api/info', cookie)['notes'], 10000)
        start = time.perf_counter()
        count = 0
        report_at = duration / 4
        emit(stage='warm')
        while time.perf_counter() - start < duration:
            if count % 20 == 0:
                self.assertEqual(request('/api/info', cookie)['notes'], 10000)
            else:
                hits = request('/api/notes?q=' + query, cookie)
                self.assertEqual([item['title'] for item in hits], expected)
            count += 1
            elapsed = time.perf_counter() - start
            if elapsed >= report_at:
                emit(stage='loopback', elapsed_s=round(elapsed, 2), requests=count)
                report_at += duration / 4


if __name__ == '__main__':
    unittest.main(verbosity=2)
