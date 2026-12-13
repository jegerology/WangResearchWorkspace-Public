import unittest
from wj_sync_preview import fingerprint,preview

class SyncTests(unittest.TestCase):
    def setUp(self):
        self.a="a"*64
        self.b="b"*64
        self.event=dict(schema=1,workspace="w",device="d",event="e",object="o",parent=self.a,revision=self.b,deleted=False,assets=[])
    def view(self,**kw):
        return preview(self.event,**(dict(workspace="w",approved_devices={"d"},verified_events={fingerprint(self.event)},
            known_events={},current_revisions={"o":self.a},verified_revisions={("o",self.a),("o",self.b)},verified_assets=set())|kw))
    def test_eligible_but_never_applied(self):
        out=self.view()
        self.assertEqual(out["state"],"eligible-for-transaction")
        self.assertFalse(out["applied"])
    def test_duplicate_and_id_reuse(self):
        self.assertEqual(self.view(known_events={("d","e"):fingerprint(self.event)})["state"],"duplicate")
        self.assertEqual(self.view(known_events={("d","e"):"f"*64})["state"],"event-id-conflict")
    def test_conflict_and_missing(self):
        self.assertEqual(self.view(current_revisions={"o":"c"*64})["state"],"revision-conflict")
        self.assertEqual(self.view(verified_revisions={("o",self.b)})["state"],"missing-parent")
        self.assertEqual(self.view(verified_revisions={("other",self.b)})["state"],"missing-content")
    def test_unauthorized(self):
        self.assertEqual(self.view(workspace="other")["state"],"unauthorized")
        self.assertEqual(self.view(verified_events=set())["state"],"unauthorized")
    def test_delete_does_not_override_concurrent_edit(self):
        self.event["deleted"]=True
        self.assertEqual(self.view(current_revisions={"o":"c"*64})["state"],"revision-conflict")
