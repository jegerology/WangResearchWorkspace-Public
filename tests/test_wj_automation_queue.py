import tempfile
import unittest
from pathlib import Path
from wj_automation_queue import Queue, RULES

class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'queue.db'; self.q=Queue(self.path)
        self.enabled=set(RULES); self.granted={r[1] for r in RULES.values()}
    def submit(self, action='ocr', event='event-1', trigger='manual'):
        return self.q.submit(action,'object-1',event,trigger,enabled=self.enabled,granted=self.granted)
    def claim(self, **kwargs):
        return self.q.claim(**(dict(enabled=self.enabled,granted=self.granted,online=True,resources_ready=True)|kwargs))
    def test_durable_dedup(self):
        a=self.submit(); self.q=Queue(self.path)
        self.assertEqual(a,self.submit(trigger='import'))
    def test_no_unregistered_or_unapproved(self):
        with self.assertRaises(ValueError): self.submit('arbitrary-script')
        self.granted.clear()
        with self.assertRaises(PermissionError): self.submit()
    def test_offline_does_not_block_local(self):
        a=self.submit('knowledge-check'); b=self.submit()
        self.assertEqual(self.claim(online=False)['id'],b['id'])
        self.q.finish(b['id'],success=True)
        self.assertEqual(self.claim()['id'],a['id'])
    def test_revoked_permission_blocks(self):
        self.submit(); self.granted.clear(); self.assertIsNone(self.claim())
        self.granted.add('ocr.local'); self.assertIsNone(self.claim())
    def test_single_active_and_cancel_ack(self):
        a=self.submit(); b=self.submit(event='event-2'); self.claim()
        self.assertTrue(self.q.cancel(a['id'])); self.assertIsNone(self.claim())
        self.assertEqual(self.q.finish(a['id'],success=True),'cancelled')
        self.assertEqual(self.claim()['id'],b['id'])
    def test_review_and_completed(self):
        a=self.submit(); self.claim()
        self.assertEqual(self.q.finish(a['id'],success=True),'review-required')
        b=self.submit('feed-check'); self.claim()
        self.assertEqual(self.q.finish(b['id'],success=True),'completed')
    def test_resource_and_restart(self):
        a=self.submit(); self.assertIsNone(self.claim(resources_ready=False)); self.claim()
        self.q=Queue(self.path); self.assertIsNone(self.claim())
        self.assertEqual(self.q.finish(a['id'],success=False),'failed')
    def test_invalid_trigger(self):
        with self.assertRaises(ValueError): self.submit('task-draft',trigger='timer')
