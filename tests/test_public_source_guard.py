import unittest
from tooling.public_source_guard import check, allowed


class SourcePrivacyTests(unittest.TestCase):
    def test_code_and_synthetic_fixture_generators_allowed(self):
        for path in ("app.py", "wj_knowledge_store.py", "tests/lit_fixture.py",
                     "docs/ARCHITECTURE.md", "assets/index.html", ".github/workflows/source-browser.yml"):
            self.assertTrue(allowed(path, "100644"), path)

    def test_research_files_and_linked_private_data_rejected(self):
        bad = ("Library/notes.json", "library/files/demo.pdf", "Workspace/database/workspace.db",
               "tests/real-experiment.pdf", "docs/notes.docx", "tests/trajectory.xtc",
               "assets/personal.png", "tooling/.env", "privateknowledge/notes.md",
               "tests/attachments/personal.txt", "docs/../notes.txt", "notes.json")
        self.assertEqual(check([("100644", p) for p in bad]), list(bad))
        self.assertFalse(allowed("docs/link.md", "120000"))
        self.assertFalse(allowed("tooling/private-submodule", "160000"))

    def test_path_guard_not_content_attestation(self):
        self.assertTrue(allowed("docs/example.md", "100644"))
        # Markdown and source code still need independent content/history review.


if __name__ == "__main__":
    unittest.main()
