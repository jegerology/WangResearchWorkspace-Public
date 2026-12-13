import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from tooling.n1_fixture import stage_previous, no_seed, isolated_env


class FixtureIsolationTests(unittest.TestCase):
    def test_only_pinned_bytes_and_no_adjacent_library(self):
        with tempfile.TemporaryDirectory() as td:
            area=Path(td)
            src=area/"previous"
            src.mkdir()
            data=b"# synthetic\n"
            pins={"app.py":hashlib.sha256(data).hexdigest()}
            (src/"app.py").write_bytes(data)
            (src/"unapproved.py").write_bytes(b"# unrelated")
            stage_previous(src,area/"old",pins)
            self.assertEqual([p.name for p in (area/"old").iterdir()],["app.py"])
            (src/"Library").mkdir()
            with self.assertRaisesRegex(ValueError,"Adjacent Library"):
                stage_previous(src,area/"blocked",pins)
            self.assertFalse((area/"blocked").exists())
            (src/"Library").rmdir()
            (src/"app.py").write_bytes(b"# changed")
            with self.assertRaisesRegex(ValueError,"byte mismatch"):
                stage_previous(src,area/"changed",pins)
            self.assertFalse((area/"changed").exists())
            (area/"old"/"LIBRARY").mkdir()
            with self.assertRaises(ValueError):no_seed(area/"old")

    def test_env_excludes_credentials_and_import_overrides(self):
        with tempfile.TemporaryDirectory() as td, patch.dict("os.environ",{
            "GITHUB_TOKEN":"synthetic","PYTHONPATH":"bad","HTTP_PROXY":"bad","HOME":"bad"}):
            env=isolated_env(Path(td))
            self.assertFalse({"GITHUB_TOKEN","PYTHONPATH","HTTP_PROXY"} & env.keys())
            self.assertEqual(env["HOME"],str(Path(td)/"home"))
