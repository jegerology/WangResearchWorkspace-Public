import json
import unittest
from unittest.mock import patch
from wj_knowledge_store import digest, revision_id, remote_envelope, Conflict
from wj_knowledge_feed import FeedClient, parse_index

REPO='fixture-owner/fixture-knowledge'
SOURCE='synthetic-knowledge'
PREFIX='/repos/'+REPO

COMMIT="a"*40
BODY=b"10 mM"
def entry(**changes):
    e=remote_envelope(SOURCE,"alpha",1,None,BODY,dict(title="synthetic",category="enzyme",kind="knowledge",review="verified",format="plain",attachments={}))
    e=dict(e,**{}) | changes
    return dict(e,revision=revision_id(e))
def raw(*entries):
    return json.dumps(dict(schema="wj.knowledge/2",source=SOURCE,items=[{k:v for k,v in e.items() if k not in ("origin","source")} for e in entries])).encode()

class FeedTests(unittest.TestCase):
    def setUp(self):
        self.client=FeedClient("synthetic-token",repository=REPO,source=SOURCE,confirmed=True)
        self.repo=json.dumps({"full_name":REPO,"private":True}).encode()
        self.ref=json.dumps({"ref":"refs/heads/published","object":{"type":"commit","sha":COMMIT}}).encode()
    def test_source_manifest_and_metadata_identity(self):
        self.assertEqual(parse_index(raw(entry()),source=SOURCE),[entry()])
        with self.assertRaises(ValueError): parse_index(raw(entry(),entry()),source=SOURCE)
        e=entry(); e["meta"]["title"]="tampered"
        with self.assertRaises(ValueError): parse_index(raw(e),source=SOURCE)
    def test_explicit_authorization(self):
        with self.assertRaises(ValueError): FeedClient("test")
        with self.assertRaises(ValueError): FeedClient("test",confirmed=True)
        with self.assertRaises(ValueError): FeedClient("test",repository="https://example.invalid",source=SOURCE,confirmed=True)
        with self.assertRaises(ValueError): FeedClient("bad\nheader",repository=REPO,source=SOURCE,confirmed=True)
    def test_pinned_check_incremental(self):
        with patch.object(self.client,"_get",side_effect=[self.repo,self.ref,raw(entry())]) as get:
            r=self.client.check()
            self.assertEqual(r["items"],[entry()])
            self.assertEqual(get.call_args.args[0],PREFIX+"/contents/index.json?ref="+COMMIT)
        with patch.object(self.client,"_get",side_effect=[self.repo,self.ref]) as get:
            self.assertTrue(self.client.check(COMMIT)["unchanged"])
            self.assertEqual(get.call_count,2)
    def test_public_or_wrong_repo_rejected(self):
        with patch.object(self.client,"_get",return_value=json.dumps({"full_name":REPO,"private":False}).encode()) as get:
            with self.assertRaises(ValueError): self.client.check()
            self.assertEqual(get.call_count,1)
    def test_download_checksum_and_no_write(self):
        with patch.object(self.client,"_get",return_value=BODY):
            r=self.client.download(COMMIT,entry())
            self.assertEqual(r["body"],BODY);self.assertFalse(r["saved"]);self.assertTrue(r["complete"])
        with patch.object(self.client,"_get",return_value=b"100 mM"):
            with self.assertRaises(Conflict): self.client.download(COMMIT,entry())
    def test_attachment_on_demand(self):
        asset=b"figure";h=digest(asset)
        e=entry();m=dict(e["meta"],attachments={"figure":h});e=entry(meta=m)
        with patch.object(self.client,"_get",return_value=BODY) as get:
            self.assertFalse(self.client.download(COMMIT,e)["complete"]);self.assertEqual(get.call_count,1)
        with patch.object(self.client,"_get",side_effect=[BODY,asset]):
            r=self.client.download(COMMIT,e,include_attachments=True)
            self.assertTrue(r["complete"]);self.assertEqual(r["assets"],{h:asset})
