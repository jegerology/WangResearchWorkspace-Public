import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from wj_knowledge_store import KnowledgeStore, digest
from wj_knowledge_curator import propose, validate_proposal, MODELS, LocalModelUnavailable

def proposal(**changes):
    return dict(category="colour",tags=["QX"],relation="related",rationale="related",draft="draft",evidence=[0]) | changes

class CuratorTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.db=Path(self.t.name)/"work.db"; self.s=KnowledgeStore(self.db)
        self.body=b"10 mM, not 100 mM"
        self.a=self.s.create_local(self.body,dict(title="synthetic",category="colour",kind="knowledge",review="verified",format="plain",attachments={}),op="one",actor="test")
        self.selection=[dict(id=self.a["id"],revision=self.a["working"],start=0,end=len(self.body),sha=digest(self.body))]
        self.model=next(iter(MODELS))
    def test_explicit_consent(self):
        with patch("wj_knowledge_curator.check_runtime") as check:
            with self.assertRaises(ValueError): propose(self.db,self.selection,["colour"],self.model)
            check.assert_not_called()
    def test_valid_stub_read_only(self):
        before=self.s.history(self.a["id"])
        with patch("wj_knowledge_curator.check_runtime",return_value="a"*64), patch("wj_knowledge_curator._local_json",return_value={"model":self.model,"done":True,"message":{"role":"assistant","content":json.dumps(proposal())}}):
            out=propose(self.db,self.selection,["colour"],self.model,confirmed_local=True)
        self.assertFalse(out["saved"])
        self.assertTrue(out["requires_review"])
        self.assertEqual(out["anchors"],self.selection)
        self.assertEqual(before,self.s.history(self.a["id"]))
    def test_invalid_output_rejected(self):
        for d in [proposal(category="other"),proposal(evidence=[True]),proposal(evidence=[1]),proposal(delete=True),proposal(evidence=[])]:
            with self.assertRaises(ValueError): validate_proposal(json.dumps(d),["colour"],1)
    def test_anchor_mismatch_no_model_call(self):
        self.selection[0]["sha"]="0"*64
        with patch("wj_knowledge_curator.check_runtime") as check:
            with self.assertRaises(ValueError): propose(self.db,self.selection,["colour"],self.model,confirmed_local=True)
            check.assert_not_called()
    def test_unavailable_runtime_no_inference(self):
        with patch("wj_knowledge_curator.check_runtime",side_effect=LocalModelUnavailable("offline")), patch("wj_knowledge_curator._local_json") as infer:
            with self.assertRaises(LocalModelUnavailable): propose(self.db,self.selection,["colour"],self.model,confirmed_local=True)
            infer.assert_not_called()
    def test_incomplete_or_tool_output(self):
        for msg in ({"role":"assistant","tool_calls":[{}],"content":"{}"},{"role":"assistant","content":"{}"}):
            with patch("wj_knowledge_curator.check_runtime",return_value="a"*64),patch("wj_knowledge_curator._local_json",return_value={"model":self.model,"done":True,"message":msg}):
                with self.assertRaises(LocalModelUnavailable): propose(self.db,self.selection,["colour"],self.model,confirmed_local=True)
