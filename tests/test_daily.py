"""P0-4 regressions with disposable synthetic workspaces."""
import io
import tempfile
import unittest
from pathlib import Path

from app import Conflict, Store
from wj_daily import drafts, change_draft, restore_fresh
from wj_recovery import FIELDS, perform


class Daily(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.st=Store(self.root/'workspace')

    def draft(self, entry='', token='', **changes):
        base=drafts(self.st,'records',entry)['base']
        req={'kind':'records','entry':entry,'token':token,'base':base,
             'action':'put','values':{'title':'Draft synthetic','date':'2026-12-11','method':'SELECT_METHOD'}}
        req.update(changes)
        return change_draft(self.st,req,FIELDS,Conflict)

    def save(self, title='Formal', ident='', **extra):
        return perform(self.st,{'action':'save','kind':'records','rev':self.st.legacy()['rev'],
                'id':ident,'values':{'title':title,'date':'2026-12-11','method':'SELECT_METHOD',
                'raw':'UNSELECTED_INTERNAL','result':'UNSELECTED_RESULT'},**extra},Conflict)

    def test_draft_separate_durable_and_atomic_commit(self):
        out=self.draft(values={'title':'','method':'cannot finalize blank title'})
        self.assertEqual({'rev':0,'data':None},self.st.legacy())
        self.st=Store(self.root/'workspace')
        self.assertEqual(out['token'],drafts(self.st,'records','')['draft']['token'])
        req={'kind':'records','entry':'','token':out['token']}
        with self.assertRaises(ValueError):
            self.save('',authored_draft=req)
        self.assertIsNotNone(drafts(self.st,'records','')['draft'])
        finalized=self.save(authored_draft=req)
        self.assertEqual(finalized['rev'],1)
        self.assertEqual(finalized['tables']['records'][0]['history'],[])
        self.assertEqual(drafts(self.st,'records')['items'],[])

    def test_cas_conflicts_cannot_overwrite_or_discard(self):
        out=self.draft()
        with self.assertRaises(Conflict):self.draft()
        with self.assertRaises(Conflict):self.save(authored_draft={'kind':'records','entry':'','token':'f'*32})
        self.assertEqual(self.st.legacy()['rev'],0)
        self.assertEqual(out['token'],drafts(self.st,'records','')['draft']['token'])
        self.assertEqual(change_draft(self.st,{'kind':'records','entry':'','action':'discard',
                         'token':out['token']},FIELDS,Conflict),{'discarded':True})
        self.assertEqual(self.st.legacy()['rev'],0)

    def test_existing_draft_stale_after_update_and_different_target(self):
        ident=self.save()['tables']['records'][0]['id']
        out=self.draft(ident)
        with self.assertRaises(ValueError):
            self.save(authored_draft={'kind':'records','entry':ident,'token':out['token']})
        self.save('New official',ident)
        check=drafts(self.st,'records',ident)
        self.assertTrue(check['draft']['stale'])
        with self.assertRaises(Conflict):self.draft(ident,out['token'],base=check['draft']['base'])
        # Stale text remains available for deliberate recovery, not silently rebased.
        self.assertEqual(drafts(self.st,'records',ident)['draft']['values']['title'],'Draft synthetic')

    def test_only_selected_fields_and_stale_preview_rejected(self):
        r=self.save(); ident=r['tables']['records'][0]['id']
        req={'id':ident,'rev':r['rev'],'fields':['title','method']}
        p=perform(self.st,{'action':'record_export_preview',**req},Conflict)
        self.assertIn('SELECT_METHOD',p['text'])
        self.assertNotIn('UNSELECTED',p['text'])
        self.assertNotIn(ident,p['text'])
        with self.assertRaises(ValueError):
            perform(self.st,{'action':'record_export_preview',**req,'fields':['method','raw']},Conflict)
        with self.assertRaises(ValueError):
            perform(self.st,{'action':'record_export_txt',**req,'fields':['result'],
                            'digest':p['digest'],'confirm':True},Conflict)
        out=perform(self.st,{'action':'record_export_txt',**req,'digest':p['digest'],'confirm':True},Conflict)
        self.assertEqual((self.st.dir/out['path']).read_text(encoding='utf8'),p['text'])

    def test_verified_restore_is_fresh_and_bad_zip_unchanged(self):
        self.save()
        self.draft()
        date=self.st.legacy()
        with self.assertRaises(ValueError):restore_fresh(self.st,io.BytesIO(b'not-zip'),7)
        self.assertEqual(list(self.root.glob('WJ_restored_*')),[])
        b=self.root/'valid.zip';self.st.backup(b)
        with b.open('rb') as raw:result=restore_fresh(self.st,raw,b.stat().st_size)
        p=Path(result['path']);self.assertNotEqual(p,self.st.dir)
        check=Store(p)
        self.assertEqual(check.legacy(),date)
        self.assertEqual(self.st.legacy(),date)
        self.assertEqual(len(drafts(check,'records')['items']),1)


    def test_multiple_new_slots_and_legacy_slot_survive_reopen(self):
        a='draft-new:'+'a'*32
        b='draft-new:'+'b'*32
        legacy=self.draft(values={'title':'legacy'})
        x=self.draft(a,values={'title':'first independent'})
        y=self.draft(b,values={'title':'second independent'})
        self.st=Store(self.root/'workspace')
        self.assertEqual({r['entry'] for r in drafts(self.st,'records')['items']},{'',a,b})
        with self.assertRaises(Conflict):
            self.save(authored_draft={'kind':'records','entry':a,'token':y['token']})
        self.assertEqual(self.st.legacy()['rev'],0)
        self.save(authored_draft={'kind':'records','entry':a,'token':x['token']})
        self.assertIsNone(drafts(self.st,'records',a)['draft'])
        self.assertEqual(drafts(self.st,'records',b)['draft']['token'],y['token'])
        self.assertEqual(drafts(self.st,'records','')['draft']['token'],legacy['token'])
        arc=self.root/'drafts.zip'
        self.st.backup(arc)
        with arc.open('rb') as f:result=restore_fresh(self.st,f,arc.stat().st_size)
        check=Store(Path(result['path']))
        self.assertEqual(drafts(check,'records',b)['draft']['values']['title'],'second independent')
        self.assertEqual(drafts(check,'records','')['draft']['values']['title'],'legacy')
