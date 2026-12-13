import sqlite3
import tempfile
import unittest
from pathlib import Path
from wj_knowledge_store import KnowledgeStore, remote_envelope, revision_id
from wj_knowledge_search import search, duplicate_candidates, catalog

def meta(title):
    return dict(title=title,category="enzyme",kind="knowledge",review="verified",format="markdown",attachments={})

class SearchTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.db=Path(self.t.name)/"work.db"; self.s=KnowledgeStore(self.db); self.n=0
    def add(self,title,body):
        self.n+=1
        return self.s.create_local(body.encode(),meta(title),op=str(self.n),actor="test")
    def test_chinese_and_short_literal(self):
        a=self.add("合成时钟记录","蓝纸盒标签")
        self.assertEqual(search(self.db,"时钟")["items"][0]["id"],a["id"])
        self.assertEqual(search(self.db,"蓝纸盒")["items"][0]["id"],a["id"])
    def test_query_inert(self):
        self.add("a","text")
        self.assertEqual(search(self.db,'x" OR *')["total"],0)
    def test_duplicate_distinct_ids_and_scientific_values(self):
        a=self.add("enzyme","same 10 mM")
        b=self.add("other","same 10 mM")
        c=self.add("enzyme","same 100 mM")
        groups=duplicate_candidates(self.db)["exact"]
        self.assertEqual(len(groups),1)
        self.assertEqual({x[0] for x in groups[0]},{a["id"],b["id"]})
        self.assertNotIn(c["id"],{x[0] for x in groups[0]})
    def test_pending_and_deleted_excluded(self):
        a=self.add("word","hidden")
        self.s.edit(a["id"],a["generation"],b"hidden",meta("word"),deleted=True,op="del",actor="test")
        e=remote_envelope("source","doc",1,None,b"hidden",meta("word"))
        self.s.stage("source","doc",1,None,b"hidden",meta("word"),revision_id(e))
        self.assertEqual(search(self.db,"hidden")["total"],0)
        self.assertEqual(catalog(self.db),[])
    def test_no_change_to_formal_catalog(self):
        a=self.add("title","body")
        before=self.s.history(a["id"])
        search(self.db,"body"); duplicate_candidates(self.db)
        self.assertEqual(before,self.s.history(a["id"]))
    def test_nonexistent_database_not_created(self):
        path=self.db.parent/"missing.db"
        with self.assertRaises(ValueError): search(path,"text")
        self.assertFalse(path.exists())
