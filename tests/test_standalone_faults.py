"""Authenticated bundle and crash recovery checks in disposable workspaces only."""
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
import zipfile

import app
from test_learning_bundle import bundle
from wj_core import asset_path, file_sha, workspace_restore
import wj_daily
import wj_note_drafts
import wj_recovery


ROOT = Path(__file__).resolve().parents[1]


class StandaloneFaults(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(app, 'LIBRARY', self.root/'no-seed'))
        self.store = app.Store(self.root/'工作区')

    def test_bundle_http_transaction_retry_and_archive(self):
        server = self.enterContext(app.WorkspaceServer(0, self.store))
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 5)
        self.addCleanup(server.shutdown)
        raw = bundle()
        digest = sha256(raw).hexdigest()
        note_id = 'U-' + digest[:32]
        api = '/api/learning-bundle'

        def submit(path=api, mode=None, expected='', data=raw, authorized=True):
            headers = {'Origin': server.origin}
            if authorized:
                headers['Cookie'] = f'{server.cookie_name}={server.session_key}'
            if mode:
                headers.update({'X-WJ-Learning': mode, 'X-WJ-Bundle-SHA256': expected,
                                'Content-Type': 'application/zip'})
            with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=10)) as client:
                client.request('POST' if mode else 'GET', path, data if mode else None, headers)
                result = client.getresponse()
                payload = result.read()
                if result.getheader('Content-Type').startswith('application/json'):
                    payload = json.loads(payload)
                return result.status, payload

        for mode in (None, 'preview', 'import'):
            self.assertEqual(submit(mode=mode, expected=digest, authorized=False)[0], 403)
        for name in ('wj-attachment-input.js', 'wj-attachment-input.css'):
            self.assertEqual(submit('/'+name, authorized=False)[0], 403)
            self.assertEqual(submit('/'+name), (200, (ROOT/'assets'/name).read_bytes()))
        self.assertEqual(submit(mode='preview', data=raw[:-32])[0], 400)
        self.assertEqual(submit(mode='import')[0], 400)
        status, plan = submit(mode='preview')
        self.assertEqual(status, 200)
        self.assertEqual(plan['bundle_sha256'], digest)
        self.assertEqual(plan['image_references'], ['images/figure.png'])
        self.assertEqual(submit(mode='import', expected=digest, data=bundle(body='changed'))[0], 400)
        self.assertEqual(self.store.list_files(), [])
        self.assertIsNone(self.store.get_note(note_id))

        # Abort AFTER inserting the note, so both it and its metadata must roll back.
        with self.store.connect() as db:
            db.execute("""CREATE TRIGGER synthetic_abort AFTER INSERT ON notes
                          BEGIN SELECT RAISE(ABORT, 'synthetic note failure'); END""")
        status, failed = submit(mode='import', expected=digest)
        self.assertEqual(status, 200)
        self.assertEqual(failed['state'], 'import_incomplete')
        self.assertIn('synthetic note failure', failed['message'])
        self.assertIsNone(self.store.get_note(note_id))
        self.assertEqual(submit(api+'?id='+note_id), (200, {'bundle': None}))
        with self.store.connect() as db:
            db.execute('DROP TRIGGER synthetic_abort')
        originals = self.store.list_files()
        self.assertEqual(len(originals), 4)
        self.assertEqual(submit(mode='import', expected=digest)[1]['state'], 'imported')
        mapping = submit(api+'?id='+note_id)[1]['bundle']
        self.assertEqual(mapping['files'], failed['catalog'])
        note = self.store.get_note(note_id)
        edit = self.store.save_note(dict(note, body='保留人工修订'))
        self.assertEqual(submit(mode='import', expected=digest)[1]['state'], 'already_imported')
        self.assertEqual(self.store.list_files(), originals)
        self.assertFalse(list(self.store.dir.glob('.wj-learning-*')))
        status, content = submit('/api/backup')
        self.assertEqual(status, 200)
        archive = self.root/'backup.zip'
        archive.write_bytes(content)
        restored = app.Store(workspace_restore(archive, self.root/'还原'))
        self.assertEqual(restored.get_note(note_id), edit)
        self.assertEqual(restored.history(note_id), [note])
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            for name, ref in mapping['files'].items():
                row = restored.file_row(ref['id'])
                target = asset_path(restored.dir, row['sha'], row['name'])
                self.assertEqual(target.read_bytes(), raw if name == 'bundle.zip' else z.read(name))
                self.assertEqual(file_sha(target), ref['sha256'])

    def test_all_draft_kinds_survive_uncommitted_process_exit_and_restore(self):
        attached = self.store.import_file('附件.txt', io.BytesIO(b'old'), 3)
        original = self.store.save_note(dict(title='原版', attachments=[attached['id']]))
        entry = original['id']
        snapshot = {key: original[key] for key in wj_note_drafts.TEXT_FIELDS}
        snapshot.update(title='新版本', page=0, attachments=[attached['id']])
        saved = wj_note_drafts.change(self.store, dict(action='put', entry=entry,
            base=1, token='', values=snapshot), app.Conflict)
        slot = 'draft-new:'+'a'*32
        fields = {'records': {'title':'实验', 'date':'2026-12-12', 'method':'步骤'},
                  'methodEdits': {'title':'操作规程', 'text':'合成内容'}}
        markers = {}
        for kind, values in fields.items():
            ack = wj_daily.change_draft(self.store, dict(action='put', kind=kind, entry=slot,
                base='new', token='', values=values), wj_recovery.FIELDS, app.Conflict)
            markers[kind] = dict(kind=kind, entry=slot, token=ack['token'])

        # Hard exit after SQL writes, before the transaction context commits.
        result = subprocess.run([sys.executable, '-c', """
import os, sys, app, wj_note_drafts
from pathlib import Path
app.LIBRARY = Path(sys.argv[1]).parent/'no-seed'
class Interrupted(app.Store):
    def _put(self, c, note):
        super()._put(c, note)
        os._exit(82)
wj_note_drafts.change(Interrupted(sys.argv[1]),
    dict(action='finalize', entry=sys.argv[2], token=sys.argv[3]), app.Conflict)
""", self.store.dir, entry, saved['token']], cwd=ROOT, timeout=30)
        self.assertEqual(result.returncode, 82)
        reopened = app.Store(self.store.dir)
        archive = self.root/'草稿.zip'
        reopened.backup(archive)
        restored = app.Store(workspace_restore(archive, self.root/'副本'))
        self.assertEqual(restored.get_note(entry), original)
        self.assertEqual(restored.history(entry), [])
        self.assertEqual(wj_note_drafts.read(restored, entry)['draft']['values'], snapshot)
        finalized = wj_note_drafts.change(restored, dict(action='finalize', entry=entry,
            token=saved['token']), app.Conflict)
        self.assertEqual(finalized['attachments'], [attached['id']])
        self.assertEqual(restored.history(entry), [original])
        self.assertIsNone(wj_note_drafts.read(restored, entry)['draft'])
        for kind, values in fields.items():
            draft = wj_daily.drafts(restored, kind, slot)['draft']
            self.assertEqual(draft['values'], values)
            submit = dict(action='save', kind=kind, values=values, id='',
                          authored_draft=markers[kind], rev=restored.legacy()['rev'])
            with self.assertRaises(app.Conflict):
                wj_recovery.perform(restored, dict(submit, rev=submit['rev']+1), app.Conflict)
            self.assertEqual(wj_daily.drafts(restored, kind, slot)['draft'], draft)
            state = wj_recovery.perform(restored, submit, app.Conflict)
            self.assertEqual(state['tables'][kind][0]['title'], values['title'])
            self.assertIsNone(wj_daily.drafts(restored, kind, slot)['draft'])
            self.assertEqual(wj_daily.drafts(reopened, kind, slot)['draft'], draft)
        self.assertEqual(reopened.get_note(entry), original)
        self.assertEqual(wj_note_drafts.read(reopened, entry)['draft']['token'], saved['token'])

    def test_modified_original_and_repacked_zip_cannot_replace_history(self):
        data = b'12345678'
        item = self.store.import_file('original.txt', io.BytesIO(data), len(data))
        old = self.store.save_note(dict(title='原版', attachments=[item['id']]))
        current = self.store.save_note(dict(old, title='修订版'))
        original = asset_path(self.store.dir, sha256(data).hexdigest(), item['name'])
        archive = self.root/'verified.zip'
        self.store.backup(archive)
        digest = file_sha(archive)
        damaged = self.root/'modified.zip'
        with zipfile.ZipFile(archive) as source, zipfile.ZipFile(damaged, 'x') as target:
            name = original.relative_to(self.store.dir).as_posix()
            self.assertIn(name, source.namelist())
            for entry in source.namelist():
                # Valid ZIP CRC and unchanged length, but wrong original digest.
                target.writestr(entry, data[::-1] if entry == name else source.read(entry))
        with zipfile.ZipFile(damaged) as z:
            self.assertIsNone(z.testzip())
        new_dir = self.root/'new'
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            workspace_restore(damaged, new_dir)
        self.assertFalse(new_dir.exists())
        original.write_bytes(data[::-1])
        with self.assertRaises(ValueError):
            self.store.backup(self.root/'unsafe.zip')
        self.assertFalse((self.root/'unsafe.zip').exists())
        self.assertEqual(file_sha(archive), digest)
        restored = app.Store(workspace_restore(archive, new_dir))
        self.assertEqual(restored.get_note(old['id']), current)
        self.assertEqual(restored.history(old['id']), [old])
        self.assertEqual((new_dir/name).read_bytes(), data)
        self.assertEqual(original.read_bytes(), data[::-1])
