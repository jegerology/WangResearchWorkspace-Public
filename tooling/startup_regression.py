"""Time fresh application processes through their first authenticated HTTP response."""
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
from queue import Queue
import signal
from statistics import median
import subprocess
import sys
import tempfile
from threading import Thread
from time import perf_counter
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def sample(home):
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home))
    start = perf_counter()
    with subprocess.Popen([sys.executable, 'app.py', '--no-browser', '--data-dir', home/'workspace'],
                          cwd=ROOT, env=env, stdout=subprocess.PIPE, text=True) as child:
        try:
            # Never print or persist the launch URL or session cookie.
            lines = Queue()
            Thread(target=lambda: lines.put(child.stdout.readline()), daemon=True).start()
            launch = urlsplit(lines.get(timeout=30).strip().split(' | ')[-1])
            if launch.hostname != '127.0.0.1' or not launch.path.startswith('/_launch/'):
                raise RuntimeError('missing local launch URL')
            with closing(HTTPConnection(launch.hostname, launch.port, timeout=10)) as http:
                http.request('GET', launch.path)
                response = http.getresponse()
                response.read()
                if response.status != 303:
                    raise RuntimeError('launch failed')
                cookie = response.getheader('Set-Cookie').split(';')[0]
                http.request('GET', '/api/info', headers={'Cookie': cookie})
                response = http.getresponse()
                if response.status != 200 or not json.loads(response.read()):
                    raise RuntimeError('workspace not ready')
                return round((perf_counter()-start)*1000, 2)
        finally:
            if os.name == 'posix':
                child.send_signal(signal.SIGINT)
            else:
                child.terminate()
            try:
                child.wait(timeout=15)
            except subprocess.TimeoutExpired:
                child.kill()
                raise


if __name__ == '__main__':
    if (ROOT / 'Library').exists():
        raise SystemExit('Use a clean source checkout without a seed Library')
    with tempfile.TemporaryDirectory() as temp:
        pairs = []
        for i in range(5):
            home = Path(temp) / str(i)
            home.mkdir()
            pairs.append([sample(home), sample(home)])
        for label, times in zip(('new', 'reopen'), zip(*pairs)):
            print(json.dumps(dict(workspace=label, samples_ms=times, median_ms=median(times))))
