"""Persistent selection CAS for host-owned plugin lifecycle; no code loading."""
import json
import sqlite3
from contextlib import closing
from wj_plugin_lifecycle import transition


class SelectionStore:
    def __init__(self, path):
        self.path = str(path)
        with closing(sqlite3.connect(self.path)) as c, c:
            c.execute('CREATE TABLE IF NOT EXISTS plugin_selection (id INTEGER PRIMARY KEY CHECK(id=1), generation INTEGER NOT NULL, payload TEXT NOT NULL)')
            c.execute('INSERT OR IGNORE INTO plugin_selection VALUES (1,0,?)', ('{"selected":{},"previous":{}}',))

    @staticmethod
    def _read(c):
        generation, raw = c.execute('SELECT generation,payload FROM plugin_selection WHERE id=1').fetchone()
        state = json.loads(raw)
        return {'generation': generation, **{k: {i:tuple(p) for i,p in state[k].items()} for k in ('selected','previous')}}

    def read(self):
        with closing(sqlite3.connect(self.path)) as c:
            return self._read(c)

    def change(self, **request):
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            before = self._read(c)
            after = transition(before, **request)
            payload = json.dumps({k:after[k] for k in ('selected','previous')}, sort_keys=True)
            n = c.execute('UPDATE plugin_selection SET generation=?,payload=? WHERE id=1 AND generation=?',
                (after['generation'],payload,before['generation'])).rowcount
            if n != 1:
                raise ValueError('selection changed concurrently')
            return after
