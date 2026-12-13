import json
import tempfile
import unittest
from pathlib import Path
from wj_import_stages import mark_stage,recover_stages,PAYLOAD

class ImportStageRecovery(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve()
        (self.root/'settings').mkdir()
        (self.root/'settings'/'workspace.json').write_text(json.dumps({'id':'fixture'}))
    def stage(self,name,owner=None):
        p=self.root/name;p.mkdir()
        if owner is not None:mark_stage(p,owner)
        (p/PAYLOAD).write_bytes(b'partial bytes')
        return p
    def test_owned_stage_quarantined_without_deleting_bytes(self):
        p=self.stage('.wj-original-12345678','fixture')
        self.assertEqual(recover_stages(self.root),{'quarantined':1,'unrecognized':0})
        self.assertFalse(p.exists())
        recovered=list((self.root/'logs'/'abandoned-imports').iterdir())
        self.assertEqual(len(recovered),1)
        self.assertEqual((recovered[0]/PAYLOAD).read_bytes(),b'partial bytes')
        self.assertEqual(recover_stages(self.root),{'quarantined':0,'unrecognized':0})
    def test_unknown_and_other_workspace_untouched(self):
        a=self.stage('.wj-original-12345678')
        b=self.stage('.wj-original-abcdefgh','other')
        self.assertEqual(recover_stages(self.root),{'quarantined':0,'unrecognized':2})
        self.assertTrue(a.exists() and b.exists())
    def test_unexpected_extra_file_prevents_move(self):
        p=self.stage('.wj-original-12345678','fixture')
        (p/'user.txt').write_bytes(b'keep')
        self.assertEqual(recover_stages(self.root)['unrecognized'],1)
        self.assertEqual((p/'user.txt').read_bytes(),b'keep')
    def test_quarantine_symlink_is_refused(self):
        p=self.stage('.wj-original-12345678','fixture')
        outside=self.root/'outside';outside.mkdir()
        try:(self.root/'logs').symlink_to(outside,target_is_directory=True)
        except (OSError,NotImplementedError):self.skipTest('symlink unavailable')
        self.assertEqual(recover_stages(self.root)['unrecognized'],1)
        self.assertTrue(p.exists())
        self.assertFalse(list(outside.iterdir()))

if __name__=='__main__':unittest.main()
