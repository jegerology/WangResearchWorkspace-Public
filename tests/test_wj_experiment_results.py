"""Synthetic Store integration; uses actual ELN, project and asset modules."""
import io
import json
import tempfile
from pathlib import Path
import unittest
from app import Store
from wj_recovery import blank
from wj_core import workspace_restore
from wj_experiment_results import attach, read_results, table_preview, record_links

class ResultAttachmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(self.tmp.name)
        state = blank()
        state['projects'] = [{'id':'p1','name':'Project'}]
        state['records'] = [{'id':'r1','title':'Assay','project':'p1'},
                            {'id':'r2','title':'Unassigned','project':''}]
        self.store.write_legacy({'rev':self.store.legacy()['rev'],'data':state})
        self.initial_files=len(self.store.list_files())
    def add(self, record='r1', project='p1', name='readout.csv', raw=b'a,b\n1,2\n'):
        return attach(self.store,record,project,name,io.BytesIO(raw),len(raw),confirmed=True)
    def test_attachment_and_dedup(self):
        a=self.add()
        b=self.add()
        self.assertEqual(a['state'],'attached')
        self.assertTrue(a['changed'])
        self.assertFalse(b['changed'])
        self.assertEqual(a['file_id'],b['file_id'])
        items=read_results(self.store,'r1')['items']
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]['title'],'readout.csv')
        with self.store.connect() as c:
            self.assertEqual(c.execute('SELECT project_id FROM project_assets').fetchone()[0],'p1')
    def test_unassigned_and_record_scope(self):
        self.assertEqual(self.add('r2','')['state'],'attached')
        self.assertEqual(len(read_results(self.store,'r2')['items']),1)
        self.assertEqual(read_results(self.store,'r1')['items'],[])
    def test_stale_project_before_import(self):
        with self.assertRaises(ValueError):
            self.add('r1','wrong')
        self.assertEqual(len(self.store.list_files()),self.initial_files)
    def test_unsupported_and_consent(self):
        with self.assertRaises(ValueError):
            self.add(name='bad.exe')
        with self.assertRaises(PermissionError):
            attach(self.store,'r1','p1','a.csv',io.BytesIO(b'a'),1)
        self.assertEqual(len(self.store.list_files()),self.initial_files)
    def test_archive_still_readable(self):
        self.add()
        state=self.store.legacy()
        state['data']['records'][0]['_wj_deleted']=True
        self.store.write_legacy(state)
        self.assertEqual(len(read_results(self.store,'r1')['items']),1)
        with self.assertRaises(ValueError):
            self.add()

    def test_table_preview_literal_and_scope(self):
        a=self.add(raw=b'Name,Value\n"sample,1",=1+2\n')
        result=table_preview(self.store,'r1',a['file_id'])
        self.assertEqual(result['rows'],[['Name','Value'],['sample,1','=1+2']])
        self.assertFalse(result['truncated'])
        with self.assertRaises(PermissionError):
            table_preview(self.store,'r2',a['file_id'])
    def test_preview_truncated(self):
        a=self.add(raw=b'A,B\n'+b'x,y\n'*15)
        result=table_preview(self.store,'r1',a['file_id'])
        self.assertEqual(len(result['rows']),12)
        self.assertTrue(result['truncated'])

    def test_imported_unlinked_on_project_change(self):
        original=self.store.import_file
        def move_record(*args,**kwargs):
            result=original(*args,**kwargs)
            state=self.store.legacy()
            state['data']['records'][0]['project']=''
            self.store.write_legacy(state)
            return result
        self.store.import_file=move_record
        result=self.add()
        self.assertEqual(result['state'],'imported_unlinked')
        self.assertEqual(read_results(self.store,'r1')['items'],[])
        self.assertIsNotNone(self.store.file_row(result['file_id']))
        with self.store.connect() as c:
            self.assertIsNone(c.execute('SELECT project_id FROM project_assets WHERE project_id=?',('p1',)).fetchone())
    def test_backup_restore_with_result(self):
        added=self.add()
        path=Path(self.tmp.name)/'test-result.zip'
        with self.assertRaises(ValueError):
            self.store.backup(path)
        self.assertFalse(path.exists())
        path=Path(self.tmp.name)/'backups'/'test-result.zip'
        self.store.backup(path)
        with tempfile.TemporaryDirectory() as dest:
            restored=Store(workspace_restore(path,Path(dest)/'workspace'))
            items=read_results(restored,'r1')['items']
            self.assertEqual(items[0]['file_id'],added['file_id'])
            self.assertEqual(table_preview(restored,'r1',added['file_id'])['rows'],[['a','b'],['1','2']])

    def test_backlinks_active_and_archived(self):
        added=self.add()
        self.add('r2','')
        state=self.store.legacy()
        state['data']['records'][0]['_wj_deleted']=True
        self.store.write_legacy(state)
        links=record_links(self.store,added['file_id'])['records']
        self.assertEqual({x['id']:x['archived'] for x in links},{'r1':True,'r2':False})

if __name__=='__main__':
    unittest.main()
