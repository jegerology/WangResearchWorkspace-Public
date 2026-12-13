import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from tooling.reviewed_source_export import export, MANDATORY


class ReviewedSourceExportTests(unittest.TestCase):
    def test_exact_approved_bytes_only_and_no_git_history(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "source"
            repo.mkdir()
            def git(*args):
                return subprocess.check_output(["git", "-C", str(repo), *args])
            git("init", "-q")
            git("config", "user.name", "Synthetic")
            git("config", "user.email", "fixture@example.invalid")
            files = {}
            for name in sorted(MANDATORY | {"docs/ASSETS.md", "audit/fixture.txt", "docs/unapproved.md"}):
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                raw = ("synthetic " + name).encode()
                path.write_bytes(raw)
                if name in MANDATORY:
                    files[name] = hashlib.sha256(raw).hexdigest()
            git("add", ".")
            git("commit", "-qm", "synthetic")
            commit = git("rev-parse", "HEAD").decode().strip()
            manifest = {"schema":"wj.reviewed-source/1","commit":commit,"files":files}
            # Export immutable committed bytes, never a dirty worktree.
            (repo / "README.md").write_text("changed local text", encoding="utf-8")
            dest = root / "approved"
            self.assertEqual(export(repo, manifest, dest), len(MANDATORY))
            self.assertFalse((dest / ".git").exists())
            self.assertFalse((dest / "docs").exists())
            self.assertEqual((dest / "README.md").read_bytes(), b"synthetic README.md")
            bad = dict(files, **{"docs/ASSETS.md": "a"*64})
            with self.assertRaises(ValueError):
                export(repo, dict(manifest, files=bad), root / "blocked")
            self.assertFalse((root / "blocked").exists())
            with self.assertRaises(ValueError):
                export(repo, dict(manifest, files=dict(files, **{"README.md":"0"*64})), root / "mismatch")
            self.assertFalse((root / "mismatch").exists())
            with self.assertRaises(ValueError):
                export(repo, manifest, dest)


if __name__ == "__main__":
    unittest.main()
