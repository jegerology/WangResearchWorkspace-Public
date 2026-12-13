import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from wj_knowledge_store import KnowledgeStore, remote_envelope, revision_id, digest, Conflict
from wj_knowledge_search import search, duplicate_candidates
from wj_knowledge_feed import FeedClient

REPO='fixture-owner/fixture-knowledge'
SOURCE='synthetic-knowledge'
from wj_knowledge_curator import propose, MODELS

class JointKnowledgeTests(unittest.TestCase):
    def test_feed_store_search_curator_and_conflict(self):
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/"work.db"
            store=KnowledgeStore(db)
            client=FeedClient("synthetic-token",repository=REPO,source=SOURCE,confirmed=True)
            commit="a"*40
            meta=dict(title="合成酶学",category="enzyme",kind="knowledge",review="verified",format="plain",attachments={})
            base="合成知识：10 mM".encode()
            local="合成知识：10 mM\n个人笔记：不采用100 mM".encode()
            remote="合成知识：10 mM\n云端新增来源".encode()
            def download_and_stage(body,version,parent):
                e=remote_envelope(SOURCE,"doc",version,parent,body,meta)
                rid=revision_id(e)
                entry=dict(e,revision=rid)
                index=json.dumps({"schema":"wj.knowledge/2","source":SOURCE,
                    "items":[{k:v for k,v in entry.items() if k not in ("origin","source")}]}).encode()
                repo=json.dumps({"full_name":REPO,"private":True}).encode()
                ref=json.dumps({"ref":"refs/heads/published","object":{"type":"commit","sha":commit}}).encode()
                with patch.object(client,"_get",side_effect=[repo,ref,index,body]):
                    checked=client.check()
                    payload=client.download(checked["commit"],checked["items"][0])
                self.assertTrue(payload["complete"])
                self.assertFalse(payload["saved"])
                return store.stage(SOURCE,"doc",version,parent,payload["body"],entry["meta"],rid,assets=payload["assets"])
            initial=download_and_stage(base,1,None)
            self.assertEqual(search(db,"合成知识")["total"],0)
            a=store.resolve(store.preview(initial["id"]),"take_remote",op="accept",actor="synthetic")
            self.assertEqual(search(db,"合成知识")["items"][0]["id"],a["id"])
            aid=store.annotate(a["id"],a["working"],b"independent note")
            edited=store.edit(a["id"],a["generation"],local,meta,op="edit",actor="synthetic")
            staged=download_and_stage(remote,2,a["seen"])
            plan=store.preview(a["id"])
            self.assertEqual(plan["state"],"diverged")
            self.assertEqual(store.get(a["id"])["body"],local)
            clips=[dict(id=a["id"],revision=rid,start=0,end=len(body.decode()),sha=digest(body))
                   for rid,body in ((edited["working"],local),(staged["seen"],remote))]
            model=next(iter(MODELS))
            suggestion=dict(category="enzyme",tags=["test"],relation="complementary",
                rationale="synthetic model proposal",draft="合成知识：10 mM\n个人笔记：不采用100 mM\n云端新增来源",evidence=[0,1])
            with patch("wj_knowledge_curator.check_runtime",return_value="a"*64),patch("wj_knowledge_curator._local_json",return_value={"model":model,"done":True,"message":{"role":"assistant","content":json.dumps(suggestion)}}):
                draft=propose(db,clips,["enzyme"],model,confirmed_local=True)
            self.assertFalse(draft["saved"])
            self.assertEqual(store.get(a["id"])["body"],local)
            with self.assertRaises(Conflict):
                store.resolve(plan,"merge_draft",body=draft["proposal"]["draft"].encode(),meta=meta,op="unapproved",actor="synthetic")
            saved=store.resolve(plan,"merge_draft",body=draft["proposal"]["draft"].encode(),meta=meta,approved=True,op="approved",actor="synthetic")
            self.assertEqual(store.get(a["id"],edited["working"])["body"],local)
            self.assertEqual(store.get(a["id"],staged["seen"])["body"],remote)
            self.assertEqual(store.get(a["id"],a["working"])["body"],base)
            self.assertEqual(store.annotations(a["id"])[0]["id"],aid)
            self.assertEqual(search(db,"云端新增")["items"][0]["id"],a["id"])
            self.assertEqual(saved["accepted"],staged["seen"])
