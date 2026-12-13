import sqlite3
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from wj_ai_preferences import KEY, get, set_preferences, require_public_search


class Store:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path)
        try:
            with db:
                yield db
        finally:
            db.close()


class PreferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'test.db'
        self.store = Store(self.path)

    def test_default_and_persistence(self):
        self.assertFalse(get(self.store)['public_search_enabled'])
        with self.assertRaises(PermissionError):
            require_public_search(self.store)
        set_preferences(self.store, {'public_search_enabled': True})
        require_public_search(self.store)
        set_preferences(self.store, {'public_search_enabled': False})
        reopened = Store(self.path)
        self.assertFalse(get(reopened)['public_search_enabled'])
        with self.assertRaises(PermissionError):
            require_public_search(reopened)
        set_preferences(reopened, {'public_search_enabled': True})
        require_public_search(self.store)

    def test_invalid_payload(self):
        for data in ({'public_search_enabled': 1}, {'public_search_enabled': True, 'private': 'x'}, {}):
            with self.assertRaises(ValueError):
                set_preferences(self.store, data)
        self.assertFalse(get(self.store)['public_search_enabled'])

    def test_corrupt_value_denies(self):
        with self.store.connect() as db:
            db.execute('INSERT INTO meta(key,value) VALUES(?,?)', (KEY, 'invalid'))
        with self.assertRaises(PermissionError):
            require_public_search(self.store)
