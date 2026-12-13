import tempfile
import unittest
from pathlib import Path
from wj_note_files import materialize, literal

class NoteFilesTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.args=dict(module='knowledge',category='enzymes',object_id='entry-1',revision='a'*64,
                       markdown='# Note',attachments=[('Paper.pdf',b'%PDF-fixture'),('Image.png',b'\x89PNG\r\n\x1a\nfixture')],confirmed=True)
    def write(self,**overrides): return materialize(self.root,**(self.args|overrides))
    def test_tree_and_embeds(self):
        x=self.write(); p=self.root/x['note']; text=p.read_text()
        self.assertIn('exports/workspace-view/knowledge/enzymes/entry-1/',x['note'])
        self.assertIn('![[attachments/',text); self.assertIn('![Image\\.png](attachments/',text)
        self.assertEqual(len(list((p.parent/'attachments').iterdir())),2)
        self.assertEqual(self.write()['state'],'unchanged')
    def test_external_edit_preserved(self):
        p=self.root/self.write()['note']; p.write_text('local edit')
        with self.assertRaises(ValueError): self.write()
        self.assertEqual(p.read_text(),'local edit')
        self.assertEqual(self.write(revision='b'*64)['state'],'created')
    def test_invalid_paths_and_signature(self):
        for kw in ({'category':'../outside'},{'object_id':'con'},{'attachments':[('x.pdf',b'wrong')]}):
            with self.assertRaises(ValueError): self.write(**kw)
        with self.assertRaises(PermissionError): self.write(confirmed=False)
    def test_literal_and_other_attachment(self):
        self.assertIn('\\<script\\>',literal('<script>'))
        p=self.root/self.write(attachments=[('other.exe',b'fixture')])['note']
        self.assertIn('.bin)',p.read_text()); self.assertNotIn('.exe)',p.read_text())
    def test_symlink_refused(self):
        outside=self.root/'outside'; outside.mkdir(); (self.root/'exports').symlink_to(outside,target_is_directory=True)
        with self.assertRaises(ValueError): self.write()
        self.assertEqual(list(outside.iterdir()),[])

if __name__=='__main__': unittest.main()
