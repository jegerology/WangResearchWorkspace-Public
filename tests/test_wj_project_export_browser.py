"""Opt-in WJ project export acceptance in the actual Chromium workspace UI."""
import csv
import io
import json
import os
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

from app import Store, WorkspaceServer
from wj_experiment_results import attach
from wj_recovery import blank


@unittest.skipUnless(os.environ.get('WJ_TEST_CHROMIUM'), 'set WJ_TEST_CHROMIUM to test the browser workflow')
class ProjectExportBrowser(unittest.TestCase):
    def test_export_project_from_ui(self):
        from playwright.sync_api import sync_playwright

        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            store=Store(root/'workspace')
            state=blank()
            state['projects']=[{'id':'p1','name':'Chromium fixture'}]
            state['records']=[{'id':'r1','project':'p1','title':'Fixture experiment',
                               'date':'2026-12-12','method':'method fixture','result':'结果示例'}]
            store.write_legacy({'rev':store.legacy()['rev'],'data':state})
            raw=b'a,b\n1,2\n'
            attach(store,'r1','p1','fixture.csv',io.BytesIO(raw),len(raw),confirmed=True)

            with WorkspaceServer(0,store) as server, sync_playwright() as p:
                thread=threading.Thread(target=server.serve_forever,daemon=True)
                thread.start()
                try:
                    browser=p.chromium.launch(executable_path=os.environ['WJ_TEST_CHROMIUM'],args=['--no-sandbox'])
                    page=browser.new_page(accept_downloads=True)
                    page.set_default_timeout(6000)
                    page.on('dialog',lambda dialog: dialog.accept())
                    page.goto(server.launch_url)
                    page.goto(server.origin+'/legacy')
                    page.get_by_role('button',name='项目',exact=True).click()
                    page.get_by_role('button',name='论文资料导出',exact=True).click()
                    panel=page.locator('#wjPaperExport')
                    panel.get_by_role('button',name='仅结果',exact=True).click()
                    panel.locator('select').select_option('csv')
                    panel.get_by_role('button',name='预览导出内容',exact=True).click()
                    with page.expect_download() as event:
                        panel.get_by_role('button',name='确认并下载',exact=True).click()
                    result=event.value
                    self.assertEqual(result.suggested_filename,'experiment_records.csv')
                    rows=list(csv.reader(io.StringIO(result.path().read_text(encoding='utf-8-sig'))))
                    self.assertEqual(rows[1],['r1','Fixture experiment','2026-12-12','结果示例'])
                    self.assertNotIn('method fixture',str(rows))

                    panel.get_by_role('button',name='完整资料包',exact=True).click()
                    panel.get_by_role('button',name='预览导出内容',exact=True).click()
                    with page.expect_download() as event:
                        panel.get_by_role('button',name='确认并下载',exact=True).click()
                    with zipfile.ZipFile(event.value.path()) as archive:
                        self.assertIn('methods.docx',archive.namelist())
                        self.assertIn('results.docx',archive.namelist())
                        manifest=json.loads(archive.read('manifest.json'))
                        self.assertEqual(len(manifest['assets']),1)
                        self.assertEqual(archive.read(manifest['assets'][0]['member']),raw)
                    browser.close()
                finally:
                    server.shutdown()
                    thread.join(4)
