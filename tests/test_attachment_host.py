"""Synthetic host wiring. Only the fixture page and candidate assets are intercepted."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
from threading import Barrier, Thread
import unittest

from app import Store, WorkspaceServer
from wj_archive_policy import read
from wj_core import asset_path, workspace_restore


class AttachmentHost(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Store(self.root / 'source')
        self.server = WorkspaceServer(0, self.store)
        self.addCleanup(self.server.server_close)
        worker = Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 5)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, authorized=True):
        server = self.server
        headers = {'Origin': server.origin}
        if authorized:
            headers['Cookie'] = f'{server.cookie_name}={server.session_key}'
        if isinstance(body, dict):
            headers['Content-Type'] = 'application/json'
            body = json.dumps(body)
        with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=8)) as client:
            client.request(method, path, body, headers)
            response = client.getresponse()
            return response.status, response.read()

    def test_concurrent_policy_save_and_import(self):
        path = '/api/archive-policy'
        self.assertEqual(self.request('GET', path, authorized=False)[0], 403)
        self.assertEqual(self.request('POST', path, {}, authorized=False)[0], 403)
        barrier = Barrier(2)

        def save(limit):
            barrier.wait(timeout=5)
            return self.request('POST', path, {'expected_revision': 0, 'max_file_bytes': limit})

        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(save, [7, 12]))
        self.assertCountEqual([status for status, _ in replies], [200, 409])
        policy = json.loads(next(body for status, body in replies if status == 200))
        self.assertEqual(policy, read(self.store))
        self.assertEqual(policy['revision'], 1)
        size = policy['max_file_bytes']
        upload = '/api/upload?name=example.'
        self.assertEqual(self.request('POST', upload+'txt', b'a'*(size+1))[0], 400)
        self.assertEqual(self.request('POST', upload+'unknown', b'x')[0], 400)
        self.assertEqual(self.store.list_files(), [])
        self.assertEqual(self.request('POST', upload+'txt', b'a'*size)[0], 200)
        self.assertEqual(len(self.store.list_files()), 1)

    @unittest.skipUnless(os.getenv('WJ_TEST_CHROMIUM'), 'requires WJ_TEST_CHROMIUM')
    def test_user_confirmed_originals_survive_note_and_zip(self):
        from playwright.sync_api import sync_playwright
        from PIL import Image

        origin = self.server.origin
        asset_dir = Path(__file__).resolve().parents[1] / 'assets'
        traffic = []

        def serve(route):
            url = route.request.url
            if url == origin + '/':
                route.fulfill(content_type='text/html; charset=utf-8', body="""
                    <meta charset="utf-8"><main></main><button id="save">Save originals</button>
                    <link rel="stylesheet" href="/wj-attachment-input.css">
                    <script src="/wj-attachment-input.js"></script>""")
            elif url in (origin+'/wj-attachment-input.js', origin+'/wj-attachment-input.css'):
                route.fulfill(path=asset_dir / url.rsplit('/', 1)[1])
            elif url.startswith(origin + '/'):
                traffic.append((route.request.method, url[len(origin):].split('?')[0]))
                route.continue_()
            else:
                traffic.append(('external', 'blocked'))
                route.abort()

        # A real, small PNG with a decoded area just above the aggregate pixel budget.
        png = BytesIO()
        with Image.new('1', (4001, 3000)) as bitmap:
            bitmap.save(png, 'PNG')
        limit = len(png.getvalue())
        policy = {'expected_revision': 0, 'max_file_bytes': limit}
        self.assertEqual(self.request('POST', '/api/archive-policy', policy)[0], 200)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ['WJ_TEST_CHROMIUM'])
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.route('**/*', serve)
            self.assertEqual(page.request.get(self.server.launch_url, max_redirects=0).status, 303)
            page.goto(origin + '/')
            traffic.clear()
            page.evaluate("""async () => {
                const policy = await (await fetch('/api/archive-policy')).json();
                window.input = WJAttachmentInput.mount(document.querySelector('main'), policy);
                document.querySelector('#save').onclick = () => {
                    window.saved = Promise.all(input.files().map(async file => {
                        const r = await fetch('/api/upload?name=' + encodeURIComponent(file.name),
                                              {method:'POST', body:file});
                        if (!r.ok) throw Error('upload failed');
                        return (await r.json()).id;
                    }));
                };
            }""")
            originals = {'实验.txt': b'12345678', 'x.csv': b'a,b\n'}
            originals['large.png'] = png.getvalue()
            page.locator('input[type=file]').set_input_files([
                dict(name=name, mimeType='image/png' if name.endswith('.png') else 'text/plain', buffer=data)
                for name, data in {**originals, 'over.txt': b'x'*(limit+1)}.items()])
            page.get_by_text('图片尺寸超过预览预算', exact=False).wait_for()
            self.assertEqual(page.locator('img').count(), 0)
            self.assertEqual(page.evaluate('input.files().length'), 3)
            self.assertEqual(traffic, [('GET', '/api/archive-policy')])
            self.assertEqual(self.store.list_files(), [])
            page.locator('#save').click()
            ids = page.evaluate('window.saved')
            self.assertEqual(traffic[1:], [('POST', '/api/upload')]*3)
            browser.close()

        values = dict.fromkeys('category kind status source body code ext file file_id editor change'.split(), '')
        values.update(title='Fixture', attachments=ids, page=0)
        entry = 'U-' + 'e'*32
        path = '/api/note-drafts'
        status, data = self.request('POST', path, dict(action='put', entry=entry, token='', base=0, values=values))
        self.assertEqual(status, 200, data)
        finalize = dict(action='finalize', entry=entry, token=json.loads(data)['token'])
        self.assertEqual(self.request('POST', path, finalize)[0], 200)
        status, data = self.request('GET', '/api/backup')
        self.assertEqual(status, 200)
        archive = self.root / 'snapshot.zip'
        archive.write_bytes(data)
        restored = Store(workspace_restore(archive, self.root / 'restored'))
        self.assertEqual(read(restored)['max_file_bytes'], limit)
        self.assertCountEqual(restored.get_note(entry)['attachments'], ids)
        self.assertCountEqual([f['name'] for f in restored.list_files()], originals)
        for fid in ids:
            row = restored.file_row(fid)
            self.assertEqual(asset_path(restored.dir, row['sha'], row['name']).read_bytes(), originals[row['name']])
