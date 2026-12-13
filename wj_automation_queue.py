"""Isolated durable queue for allowlisted WJ operations; no worker or external I/O."""
import hashlib
import json
import re
import sqlite3
from contextlib import closing, contextmanager

# action: (triggers, permission, network, produces a reviewable draft)
RULES = {
    'knowledge-check': (('startup', 'timer', 'manual'), 'github.knowledge.read', True, False),
    'feed-check': (('startup', 'timer', 'manual'), 'github.feed.read', True, False),
    'plugin-check': (('startup', 'timer', 'manual'), 'github.plugins.read', True, False),
    'zotero-refresh': (('startup', 'timer', 'manual'), 'zotero.read', False, False),
    'index-refresh': (('import', 'manual'), 'index.local', False, False),
    'ocr': (('import', 'manual'), 'ocr.local', False, True),
    'organize': (('import', 'manual'), 'ai.local', False, True),
    'task-draft': (('manual',), 'ai.local', False, True),
    'weekly-draft': (('timer', 'manual'), 'ai.local', False, True),
    'metric-check': (('import', 'manual'), 'metrics.public.read', True, True),
}
ID = re.compile(r'[A-Za-z0-9_.:-]{1,128}')


def _id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError('invalid opaque identifier')
    return value


class Queue:
    """Use only a disposable DB until integrated with host authorization and writer fence."""
    def __init__(self, path):
        self.path = str(path)
        with self._tx() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS automation_jobs (
                id TEXT PRIMARY KEY, action TEXT NOT NULL, object_id TEXT NOT NULL,
                event_id TEXT NOT NULL, trigger TEXT NOT NULL, state TEXT NOT NULL,
                seq INTEGER NOT NULL UNIQUE)''')

    @contextmanager
    def _tx(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as c:
            c.row_factory = sqlite3.Row
            with c:
                c.execute('BEGIN IMMEDIATE')
                yield c

    def submit(self, action, object_id, event_id, trigger, *, enabled, granted):
        if action not in RULES or trigger not in RULES[action][0]:
            raise ValueError('unregistered action or trigger')
        if action not in enabled or RULES[action][1] not in granted:
            raise PermissionError('disabled or unapproved action')
        _id(object_id); _id(event_id)
        key = hashlib.sha256(json.dumps([action,object_id,event_id], separators=(',', ':')).encode()).hexdigest()
        with self._tx() as c:
            row = c.execute('SELECT * FROM automation_jobs WHERE id=?', (key,)).fetchone()
            if row is not None:
                return dict(row)
            c.execute('INSERT INTO automation_jobs VALUES (?,?,?,?,?,?,(SELECT coalesce(max(seq),0)+1 FROM automation_jobs))',
                      (key,action,object_id,event_id,trigger,'queued'))
            return dict(c.execute('SELECT * FROM automation_jobs WHERE id=?',(key,)).fetchone())

    def claim(self, *, enabled, granted, online, resources_ready):
        if type(online) is not bool or type(resources_ready) is not bool:
            raise ValueError('explicit host state required')
        with self._tx() as c:
            if not resources_ready or c.execute("SELECT 1 FROM automation_jobs WHERE state IN ('running','cancel-requested')").fetchone():
                return None
            for row in c.execute("SELECT * FROM automation_jobs WHERE state='queued' ORDER BY seq").fetchall():
                _,perm,network,_ = RULES[row['action']]
                if row['action'] not in enabled or perm not in granted:
                    c.execute("UPDATE automation_jobs SET state='blocked' WHERE id=?",(row['id'],))
                    continue
                if network and not online:
                    continue
                c.execute("UPDATE automation_jobs SET state='running' WHERE id=?",(row['id'],))
                return dict(row) | {'state':'running'}
            return None

    def cancel(self, job_id):
        with self._tx() as c:
            cur=c.execute("UPDATE automation_jobs SET state=CASE state WHEN 'queued' THEN 'cancelled' WHEN 'running' THEN 'cancel-requested' ELSE 'cancelled' END WHERE id=? AND state IN ('queued','running','blocked')",(job_id,))
            return cur.rowcount==1

    def finish(self, job_id, *, success):
        if type(success) is not bool:
            raise ValueError('explicit outcome required')
        with self._tx() as c:
            row=c.execute('SELECT * FROM automation_jobs WHERE id=?',(job_id,)).fetchone()
            if row is None or row['state'] not in ('running','cancel-requested'):
                raise ValueError('not an active job')
            state=('cancelled' if row['state']=='cancel-requested' else 'failed' if not success else
                   'review-required' if RULES[row['action']][3] else 'completed')
            c.execute('UPDATE automation_jobs SET state=? WHERE id=?',(state,job_id))
            return state
