import hashlib
import io
import json
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from wj_learning_bundle import inspect,receive,mapping

def bundle(*,body='教材\n\n![图](images/figure.png)\n',alter=None,extra=None,manifest_edit=None):
    files={'text.md':body.encode(),'original.docx':b'PK\x03\x04synthetic opaque original',
           'images/figure.png':b'\x89PNG\r\n\x1a\nsynthetic opaque image'}
    hashes={k:hashlib.sha256(v).hexdigest() for k,v in files.items()}
    m={'type':'wj-learning-staging-bundle','native_wj_backup':False,
       'title':'Synthetic lesson','category':'专业知识/学习','source_sha256':hashes['original.docx'],'files':hashes}
    if manifest_edit:manifest_edit(m)
    if alter:files.update(alter)
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        for k,v in files.items():z.writestr(k,v)
        z.writestr('manifest.json',json.dumps(m,ensure_ascii=False))
        if extra:extra(z)
    return out.getvalue()

class LearningBundleAdmission(unittest.TestCase):
    def check(self,raw):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:return inspect(z)

    def test_valid_image_mapping_and_source(self):
        plan,body=self.check(bundle())
        self.assertEqual(plan['image_references'],['images/figure.png'])
        self.assertEqual(plan['source'],'original.docx')
        self.assertIn('教材',body)
        self.assertEqual(len(plan['files']),3)

    def test_tampering(self):
        with self.assertRaises(ValueError):self.check(bundle(alter={'text.md':b'changed'}))

    def test_missing_or_remote_image(self):
        for target in ('images/missing.png','https://example.invalid/a.png','../figure.png'):
            with self.subTest(target=target),self.assertRaises(ValueError):
                self.check(bundle(body='![image]('+target+')'))

    def test_unlisted_traversal_case_alias_and_symlink(self):
        def link(z):
            info=zipfile.ZipInfo('images/linked.png')
            info.create_system=3;info.external_attr=(stat.S_IFLNK|0o777)<<16
            z.writestr(info,'../../outside')
        for extra in (lambda z:z.writestr('../escape.md','x'),
                      lambda z:z.writestr('images/FIGURE.PNG','x'),
                      lambda z:z.writestr('unknown.txt','x'),link):
            with self.subTest(extra=extra),self.assertRaises(ValueError):self.check(bundle(extra=extra))

    def test_backup_or_wrong_original_hash_refused(self):
        for key,value in [('native_wj_backup',True),('source_sha256','0'*64)]:
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.check(bundle(manifest_edit=lambda m:m.update({key:value})))

    def test_duplicate_manifest_fields_rejected(self):
        raw=b'{"type":"a","type":"b"}'
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w') as z:
            z.writestr('manifest.json',raw);z.writestr('text.md','x')
        with self.assertRaises(ValueError):self.check(out.getvalue())

class LearningBundleStore(unittest.TestCase):
    def setUp(self):
        from app import Store,Conflict
        self.conflict=Conflict
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.store=Store(self.root/'workspace')
        self.raw=bundle()
        self.digest=hashlib.sha256(self.raw).hexdigest()

    def submit(self,mode='import',expected=None,raw=None):
        raw=self.raw if raw is None else raw
        return receive(self.store,io.BytesIO(raw),len(raw),mode=mode,
                       expected=self.digest if expected is None else expected,conflict=self.conflict)

    def test_preview_has_no_catalog_writes_and_confirmation_matches(self):
        before=self.store.list_files()
        result=self.submit('preview')
        self.assertEqual(result['bundle_sha256'],self.digest)
        self.assertEqual(self.store.list_files(),before)
        with self.assertRaises(ValueError):self.submit(expected='0'*64)
        self.assertEqual(self.store.list_files(),before)

    def test_import_repeat_edit_restore_and_mapping(self):
        from app import Store
        from wj_core import workspace_restore
        result=self.submit()
        self.assertEqual(result['state'],'imported')
        note_id=result['note_id']
        note=self.store.get_note(note_id)
        meta=mapping(self.store,note_id)['bundle']
        self.assertEqual(len(meta['files']),4)
        self.assertEqual(len(note['attachments']),4)
        self.store.save_note({**note,'body':'user edit'})
        self.assertEqual(self.submit()['state'],'already_imported')
        self.assertEqual(self.store.get_note(note_id)['body'],'user edit')
        archive=self.root/'backup.zip';self.store.backup(archive)
        restored=Store(workspace_restore(archive,self.root/'restored'))
        self.assertEqual(mapping(restored,note_id),mapping(self.store,note_id))
        self.assertEqual(restored.get_note(note_id)['body'],'user edit')

    def test_failed_formal_note_keeps_catalog_and_retries(self):
        with patch.object(self.store,'_put',side_effect=OSError('synthetic commit failure')):
            result=self.submit()
        self.assertEqual(result['state'],'import_incomplete')
        note_id='U-'+self.digest[:32]
        self.assertIsNone(self.store.get_note(note_id))
        self.assertIsNone(mapping(self.store,note_id)['bundle'])
        self.assertEqual(len(result['catalog']),4)
        self.assertEqual(self.submit()['state'],'imported')

    def test_readable_snapshot_preserves_inline_images_and_old_revisions(self):
        from wj_note_workbench import snapshot
        result=self.submit();note=self.store.get_note(result['note_id'])
        request={'id':note['id'],'version':note['version']}
        first=snapshot(self.store,request)
        p=self.store.dir/first['note']
        text=p.read_text(encoding='utf-8')
        img=mapping(self.store,note['id'])['bundle']['files']['images/figure.png']
        relative='attachments/'+img['sha256']+'.png'
        self.assertIn('![图]('+relative+')',text)
        self.assertEqual((p.parent/relative).read_bytes(),b'\x89PNG\r\n\x1a\nsynthetic opaque image')
        self.assertEqual(snapshot(self.store,request)['state'],'unchanged')
        updated=self.store.save_note({**note,'attachments':[i for i in note['attachments'] if i!=img['id']]})
        second=snapshot(self.store,{'id':updated['id'],'version':updated['version']})
        new=self.store.dir/second['note']
        self.assertNotEqual(p,new)
        self.assertIn('图片未关联',new.read_text(encoding='utf-8'))
        self.assertFalse((new.parent/relative).exists())
        self.assertEqual(p.read_text(encoding='utf-8'),text)
        with self.assertRaises(ValueError):snapshot(self.store,request)

    def test_removed_image_not_resurrected(self):
        result=self.submit();note=self.store.get_note(result['note_id'])
        image=mapping(self.store,note['id'])['bundle']['files']['images/figure.png']['id']
        self.store.save_note({**note,'attachments':[i for i in note['attachments'] if i!=image]})
        self.assertNotIn('images/figure.png',mapping(self.store,note['id'])['bundle']['files'])
        self.assertEqual(self.submit()['state'],'already_imported')

if __name__=='__main__':unittest.main()
