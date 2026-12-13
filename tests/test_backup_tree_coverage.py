import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from pathlib import Path
from app import Store
from wj_core import workspace_restore

class BackupTreeCoverage(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=Store(self.root/'workspace')

    def test_empty_folders_and_orphaned_library_objects_survive_migration(self):
        empty_project=self.store.dir/'projects'/'planned'/'empty'
        empty_export=self.store.dir/'exports'/'workspace-view'/'personal'/'empty'
        empty_project.mkdir(parents=True)
        empty_export.mkdir(parents=True)
        registered=self.store.import_file('registered.txt',io.BytesIO(b'registered'),10)
        orphan=b'orphaned but content-addressed'
        orphan_sha=hashlib.sha256(orphan).hexdigest()
        orphan_path=self.store.dir/'library'/'attachments'/orphan_sha
        orphan_path.write_bytes(orphan)
        archive=self.root/'portable.zip'
        self.store.backup(archive)
        with zipfile.ZipFile(archive) as z:
            names=z.namelist()
            self.assertEqual(len(names),len(set(names)))
            self.assertIn('projects/planned/empty/',names)
            self.assertIn('exports/workspace-view/personal/empty/',names)
            self.assertIn('settings/workspace.json',names)
            self.assertIn('library/attachments/'+orphan_sha,names)
            self.assertIn('library/pdf/',names)
            self.assertIn('library/images/',names)
            self.assertIn('library/scripts/',names)
            manifest=json.loads(z.read('.wj-backup.json'))
            self.assertIn('projects/planned/empty',manifest['directories'])
        restored_path=workspace_restore(archive,self.root/'restored')
        self.assertTrue((restored_path/'projects/planned/empty').is_dir())
        self.assertTrue((restored_path/'exports/workspace-view/personal/empty').is_dir())
        self.assertEqual((restored_path/'library/attachments'/orphan_sha).read_bytes(),orphan)
        restored=Store(restored_path)
        self.assertEqual(len(restored.list_files()),1)
        self.assertEqual(restored.file_row(registered['id'])['sha'],hashlib.sha256(b'registered').hexdigest())

    def test_corrupt_orphaned_content_address_is_rejected_without_publishing(self):
        good=b'expected bytes'
        sha=hashlib.sha256(good).hexdigest()
        path=self.store.dir/'library'/'attachments'/sha
        path.write_bytes(b'corrupted')
        target=self.root/'must-not-exist.zip'
        with self.assertRaises(ValueError):self.store.backup(target)
        self.assertFalse(target.exists())

    def test_unknown_nested_library_directory_is_not_silently_omitted(self):
        (self.store.dir/'library'/'attachments'/'manual-folder').mkdir()
        target=self.root/'must-not-exist.zip'
        with self.assertRaises(ValueError):self.store.backup(target)
        self.assertFalse(target.exists())

    def test_unknown_settings_file_is_not_silently_omitted(self):
        (self.store.dir/'settings'/'plugin-secret.json').write_text('synthetic')
        target=self.root/'must-not-exist.zip'
        with self.assertRaises(ValueError):self.store.backup(target)
        self.assertFalse(target.exists())

    def test_live_workspace_lock_is_tracked_but_not_archived(self):
        lock=self.store.dir/'settings'/'workspace.lock'
        lock.write_bytes(b'0')
        archive=self.root/'with-lock.zip'
        self.store.backup(archive)
        with zipfile.ZipFile(archive) as z:
            self.assertNotIn('settings/workspace.lock',z.namelist())

    def test_workspace_lock_change_during_backup_aborts(self):
        lock=self.store.dir/'settings'/'workspace.lock'
        lock.write_bytes(b'0')
        target=self.root/'lock-race.zip'
        original_add=__import__('wj_core')._add_member
        def mutate(z,manifest,name,path):
            original_add(z,manifest,name,path)
            if name=='settings/workspace.json':
                lock.write_bytes(b'1')
        with patch('wj_core._add_member',side_effect=mutate):
            with self.assertRaises(ValueError):self.store.backup(target)
        self.assertFalse(target.exists())

    def test_workspace_settings_change_during_backup_is_detected(self):
        target=self.root/'settings-race.zip'
        source=self.store.dir/'settings'/'workspace.json'
        original_add=__import__('wj_core')._add_member
        def mutate(z,manifest,name,path):
            original_add(z,manifest,name,path)
            if name=='settings/workspace.json':
                value=json.loads(source.read_text(encoding='utf-8'))
                value['created']=value['created']+'-changed'
                source.write_text(json.dumps(value),encoding='utf-8')
        with patch('wj_core._add_member',side_effect=mutate):
            with self.assertRaises(ValueError):self.store.backup(target)
        self.assertFalse(target.exists())

    def test_directory_manifest_tampering_is_rejected(self):
        (self.store.dir/'projects'/'empty').mkdir(parents=True)
        archive=self.root/'source.zip';self.store.backup(archive)
        bad=self.root/'tampered.zip'
        with zipfile.ZipFile(archive) as src,zipfile.ZipFile(bad,'w',zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                data=src.read(info.filename)
                if info.filename=='.wj-backup.json':
                    manifest=json.loads(data);manifest['directories']=[]
                    data=json.dumps(manifest,sort_keys=True).encode()
                dst.writestr(info,data)
        with self.assertRaises(ValueError):workspace_restore(bad,self.root/'bad-restore')
        self.assertFalse((self.root/'bad-restore').exists())

    def test_legacy_archive_without_directory_entries_remains_readable(self):
        archive=self.root/'source.zip';self.store.backup(archive)
        legacy=self.root/'legacy.zip'
        with zipfile.ZipFile(archive) as src,zipfile.ZipFile(legacy,'w',zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                if info.is_dir():continue
                data=src.read(info.filename)
                if info.filename=='.wj-backup.json':
                    manifest=json.loads(data);manifest.pop('directories',None)
                    data=json.dumps(manifest,sort_keys=True).encode()
                dst.writestr(info,data)
        restored=workspace_restore(legacy,self.root/'legacy-restore')
        self.assertTrue((restored/'database'/'workspace.db').is_file())

    def test_self_consistent_manifest_cannot_change_orphan_content_address(self):
        original=b'original orphan bytes'
        sha=hashlib.sha256(original).hexdigest()
        name='library/attachments/'+sha
        (self.store.dir/name).write_bytes(original)
        archive=self.root/'source.zip';self.store.backup(archive)
        bad=self.root/'bad-address.zip'
        replacement=b'modified orphan bytes'
        with zipfile.ZipFile(archive) as src,zipfile.ZipFile(bad,'w',zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                data=src.read(info.filename)
                if info.filename==name:data=replacement
                if info.filename=='.wj-backup.json':
                    manifest=json.loads(data)
                    manifest['files'][name]={'size':len(replacement),'sha256':hashlib.sha256(replacement).hexdigest()}
                    data=json.dumps(manifest,sort_keys=True).encode()
                dst.writestr(info,data)
        with self.assertRaisesRegex(ValueError,'内容寻址原件哈希与文件名不一致'):
            workspace_restore(bad,self.root/'bad-address-restore')
        self.assertFalse((self.root/'bad-address-restore').exists())
        self.assertEqual((self.store.dir/name).read_bytes(),original)

    def test_content_address_cannot_be_restored_as_directory(self):
        archive=self.root/'source.zip';self.store.backup(archive)
        name='library/attachments/'+'a'*64
        bad=self.root/'directory-as-object.zip'
        with zipfile.ZipFile(archive) as src,zipfile.ZipFile(bad,'w',zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                data=src.read(info.filename)
                if info.filename=='.wj-backup.json':
                    manifest=json.loads(data)
                    manifest['directories'].append(name)
                    data=json.dumps(manifest,sort_keys=True).encode()
                dst.writestr(info,data)
            dst.writestr(name+'/',b'')
        with self.assertRaisesRegex(ValueError,'备份包含不支持的目录'):
            workspace_restore(bad,self.root/'bad-directory-restore')
        self.assertFalse((self.root/'bad-directory-restore').exists())

if __name__=='__main__':unittest.main()
