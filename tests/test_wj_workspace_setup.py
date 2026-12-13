import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app import Store
from wj_core import select_location
from wj_workspace_setup import prepare_workspace, checked_path, existing_identity


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.area = Path(self.tmp.name).resolve()
        self.program = self.area / "program"
        self.program.mkdir()
        self.target = self.area / "new workspace"

    def test_create_and_reopen_no_config_write(self):
        with patch.dict("os.environ", {"LOCALAPPDATA": str(self.area / "config")}):
            with patch("app.APP_HOME", self.program):
                chosen = prepare_workspace("create", self.target, program=self.program, confirmed=True)
                self.assertEqual(existing_identity(self.target, self.program), chosen)
                self.assertEqual(Store(self.target).list_notes(), [])
                self.assertFalse((self.area / "config").exists())
                with self.assertRaises(FileExistsError):
                    prepare_workspace("create", self.target, program=self.program, confirmed=True)

    def test_no_confirmation_no_mutation(self):
        with self.assertRaises(PermissionError):
            prepare_workspace("create", self.target, program=self.program)
        self.assertFalse(self.target.exists())

    def test_refuse_program_and_arbitrary_directory(self):
        for p in (self.program / "bad", self.area):
            with self.assertRaises((ValueError, FileExistsError)):
                checked_path(p, self.program, fresh=p != self.area)
        with self.assertRaises((ValueError, OSError)):
            existing_identity(self.program, self.program)
        self.assertFalse((self.program / "bad").exists())

    def test_restore_independent_copy(self):
        with patch("app.APP_HOME", self.program):
            source = Store(self.area / "original")
            saved = source.save_note({"title":"Synthetic", "body":"fixture", "category":"test", "kind":"专业知识"})
            archive = self.area / "archive.zip"
            source.backup(archive)
            chosen = prepare_workspace("restore", self.target, program=self.program, source=archive, confirmed=True)
            self.assertEqual(chosen["id"], source.workspace["id"])
            self.assertEqual(Store(self.target).get_note(saved["id"]), saved)
            self.assertTrue(archive.is_file())

    def test_chooser_cancel_does_not_remember(self):
        with patch.dict("os.environ", {"LOCALAPPDATA": str(self.area / "config")}):
            chosen,cfg=select_location(None,choose=True,chooser=lambda _:None)
            self.assertIsNone(chosen)
            self.assertFalse(cfg.exists())
