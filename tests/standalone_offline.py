"""Standalone admission only. No search, model or external service calls."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import wj_ai_preferences as preferences


class OfflineDefaults(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(app, 'LIBRARY', root / 'no-seed'))
        self.store = app.Store(root / 'synthetic')

    def test_local_reader_not_enabled(self):
        self.assertFalse(app.lit_ai_status(self.store)['enabled'])

    def test_disabled_search_persists(self):
        preferences.set_preferences(self.store, {'public_search_enabled': False})
        with self.assertRaises(PermissionError):
            preferences.require_public_search(app.Store(self.store.dir))

    def test_standalone_search_default(self):
        self.assertFalse(preferences.get(self.store)['public_search_enabled'],
                         'Standalone workspace enables external search by default')


if __name__ == '__main__':
    unittest.main(verbosity=2)
