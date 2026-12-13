import tempfile
import unittest
from pathlib import Path
from io import BytesIO
from unittest.mock import patch
from app import Store, Conflict
from wj_core import workspace_restore
from wj_note_drafts import change, read, MAX_BYTES

class NoteDraftService(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=Store(self.root/'workspace')
        self.a='U-'+'a'*32
        self.b='U-'+'b'*32

    def put(self,entry,values,base=0,token=''):
        defaults={k:'' for k in ('title','category','kind','status','source','body','code','ext','file','file_id','editor','change')}
        defaults.update(page=0,attachments=[])
        old=self.store.get_note(entry)
        if old:
            defaults.update({k:old.get(k,defaults[k]) for k in defaults})
        defaults.update(values)
        return change(self.store,dict(action='put',entry=entry,token=token,base=base,values=defaults),Conflict)

    def finalize(self,entry,token):
        return change(self.store,dict(action='finalize',entry=entry,token=token),Conflict)

    def test_multiple_new_and_atomic_finalize_with_attachment(self):
        data=b'synthetic attachment'
        f=self.store.import_file('fixture.txt',BytesIO(data),len(data))
        a=self.put(self.a,{'title':'first','body':'正文','attachments':[f['id']]})
        b=self.put(self.b,{'title':'','body':'not finished'})
        self.assertIsNone(self.store.get_note(self.a))
        self.store=Store(self.store.dir)
        self.assertEqual(read(self.store,self.a)['draft']['values']['body'],'正文')
        with self.assertRaises(Conflict):self.finalize(self.a,b['token'])
        with patch.object(self.store,'_put',side_effect=OSError('synthetic transaction failure')):
            with self.assertRaises(OSError):self.finalize(self.a,a['token'])
        self.assertIsNone(self.store.get_note(self.a))
        self.assertEqual(read(self.store,self.a)['draft']['token'],a['token'])
        note=self.finalize(self.a,a['token'])
        self.assertEqual(note['attachments'],[f['id']])
        self.assertEqual(note['id'],self.a)
        self.assertIsNone(read(self.store,self.a)['draft'])
        self.assertEqual(read(self.store,self.b)['draft']['token'],b['token'])
        with self.assertRaises(ValueError):self.finalize(self.b,b['token'])
        self.assertEqual(read(self.store,self.b)['draft']['token'],b['token'])

    def test_existing_note_conflict_history_and_stale_draft(self):
        n=self.store.save_note({'title':'existing','body':'v1'})
        vals={'title':'existing','body':'draft v2'}
        x=self.put(n['id'],vals,base=1)
        y=self.put(n['id'],{**vals,'body':'new draft'},base=1,token=x['token'])
        with self.assertRaises(Conflict):self.finalize(n['id'],x['token'])
        self.store.save_note({**n,'body':'other window'})
        self.assertTrue(read(self.store,n['id'])['draft']['stale'])
        with self.assertRaises(Conflict):self.finalize(n['id'],y['token'])
        self.assertEqual(self.store.get_note(n['id'])['body'],'other window')
        self.assertEqual(self.store.history(n['id'])[0]['body'],'v1')
        self.assertEqual(read(self.store,n['id'])['draft']['values']['body'],'new draft')

    def test_reject_missing_attachment_and_oversize_without_overwrite(self):
        x=self.put(self.a,{'body':'saved'})
        for values in ({'attachments':['missing']},{'body':'x'*MAX_BYTES},{'page':True},{'attachments':['x','x']}):
            with self.assertRaises(ValueError):self.put(self.a,values,token=x['token'])
        self.assertEqual(read(self.store,self.a)['draft']['values']['body'],'saved')
        self.assertEqual(read(self.store,self.a)['draft']['token'],x['token'])

    def test_incomplete_snapshot_rejected_without_overwrite(self):
        x=self.put(self.a,{'title':'saved','body':'keep'})
        request={'action':'put','entry':self.a,'token':x['token'],'base':0,
                 'values':{'title':'partial','body':'accidentally omitted attachments'}}
        with self.assertRaises(ValueError):change(self.store,request,Conflict)
        self.assertEqual(read(self.store,self.a)['draft']['token'],x['token'])
        self.assertEqual(read(self.store,self.a)['draft']['values']['body'],'keep')

    def test_backup_restores_draft_and_formal_note(self):
        f=self.store.import_file('fixture.txt',BytesIO(b'abc'),3)
        self.put(self.a,{'title':'unfinished','attachments':[f['id']]})
        n=self.store.save_note({'title':'formal','body':'committed'})
        archive=self.root/'backup.zip'
        self.store.backup(archive)
        restored=Store(workspace_restore(archive,self.root/'restored'))
        self.assertEqual(read(restored,self.a)['draft'],read(self.store,self.a)['draft'])
        self.assertEqual(restored.get_note(n['id']),n)
        self.assertEqual(restored.file_row(f['id'])['sha'],self.store.file_row(f['id'])['sha'])

if __name__=='__main__':unittest.main()
