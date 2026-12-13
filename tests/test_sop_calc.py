from decimal import localcontext
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from app import Conflict, Store
from wj_core import workspace_restore
from wj_recovery import perform
from wj_sop_calc import calculate, execute, START, END

INPUT = {"stock":{"value":"1.0","unit":"mol/L"}, "target":{"value":"100","unit":"mmol/L"},
         "final":{"value":"50000","unit":"µL"}}
BODY = "纯合成正文。\n\n第二段亦需保留；非实验方案。"


class SopCalculator(unittest.TestCase):
    def test_independent_truth_and_boundaries(self):
        with localcontext() as ctx:
            ctx.prec=2
            r=calculate(INPUT)
        self.assertEqual(r["stock_mL"]["exact"],["5","1"])
        self.assertEqual(r["final_mL"]["exact"],["50","1"])
        r=calculate(INPUT|{"stock":{"value":"0.3","unit":"mol/L"}})
        self.assertEqual(r["stock_mL"]["exact"],["50","3"])
        self.assertEqual(r["stock_mL"]["display"],"16.6667")
        for value in ("0","1000"):
            r=calculate(INPUT|{"target":{"value":value,"unit":"mmol/L"}})
            self.assertEqual(r["stock_mL"]["exact"],["0" if value=="0" else "50","1"])
        for key,value,unit in (("stock","0","mol/L"),("target","2000","mmol/L"),
                               ("final","1","mg/mL"),("stock","NaN","mol/L"),("stock","1e-900","mol/L")):
            with self.assertRaises(ValueError):
                calculate(INPUT|{key:{"value":value,"unit":unit}})
        with self.assertRaises(ValueError):
            calculate({"stock":INPUT["stock"]})

    def test_historical_atomic_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            store=Store(root/"data")
            def invoke(action, **args):
                return execute(store,{"action":action,"rev":store.legacy()["rev"],**args},Conflict)
            def save(kind, values, ident=""):
                return perform(store,{"action":"save","rev":store.legacy()["rev"],"kind":kind,
                                      "id":ident,"values":values},Conflict)["tables"][kind][-1]["id"]
            def method():
                return store.legacy()["data"]["records"][0]["method"]
            pid=save("projects",{"name":"合成项目"})
            sid=save("methodEdits",{"title":"合成 SOP","version":"1.0","text":BODY})
            token=invoke("versions",id=sid)["versions"][0]["token"]
            invoke("bind",id=sid,token=token,confirm=True)
            save("methodEdits",{"title":"合成 SOP","version":"2.0","text":"不同正文。"},sid)
            v=invoke("versions",id=sid)["versions"]
            self.assertEqual(v[0]["token"],token)
            self.assertFalse(v[1]["bound"])
            rid=invoke("create",id=sid,token=token,project=pid,title="合成实验",date="2026-12-11",confirm=True)["id"]
            self.assertEqual(method(),BODY)
            rev=store.legacy()["rev"]
            p=invoke("preview",id=rid,inputs=INPUT)
            self.assertEqual(store.legacy()["rev"],rev)
            self.assertEqual(method(),BODY)
            with self.assertRaises(Conflict):
                invoke("apply",id=rid,inputs=INPUT,preview=p["preview"],reason="未确认")
            with self.assertRaises(ValueError):
                invoke("apply",id=rid,inputs=INPUT,preview=p["preview"],confirm=True,reason="")
            with patch("wj_sop_calc.write_state", side_effect=RuntimeError("synthetic interruption before commit")):
                with self.assertRaises(RuntimeError):
                    invoke("apply",id=rid,inputs=INPUT,preview=p["preview"],confirm=True,reason="rolled back")
            self.assertEqual(store.legacy()["rev"],rev)
            self.assertEqual(method(),BODY)
            self.assertEqual(invoke("status",id=rid)["events"],[])
            applied=invoke("apply",id=rid,inputs=INPUT,preview=p["preview"],confirm=True,reason="审计隐私标记 48219")
            self.assertEqual(applied["event"]["inputs"],INPUT)
            again=invoke("preview",id=rid,inputs=INPUT)
            self.assertTrue(again["no_change"])
            self.assertEqual(invoke("apply",id=rid,inputs=INPUT,preview=again["preview"],confirm=True)["rev"],applied["rev"])
            self.assertEqual(method().count(START),1)
            self.assertIn("储液体积：5 mL",method())
            manual=method().replace("储液体积：5","储液体积：人改")+"\n段外文字保留"
            save("records",{"method":manual},rid)
            with self.assertRaises(Conflict):
                invoke("apply",id=rid,inputs=INPUT,preview=again["preview"],confirm=True,reason="过期")
            new=INPUT|{"final":{"value":"25","unit":"mL"}}
            p=invoke("preview",id=rid,inputs=new)
            self.assertTrue(p["conflict"])
            self.assertIn("人改",p["before_block"])
            self.assertIn("2.5 mL",p["after_block"])
            with self.assertRaises(Conflict):
                invoke("apply",id=rid,inputs=new,preview=p["preview"],confirm=True,reason="未确认冲突")
            invoke("apply",id=rid,inputs=new,preview=p["preview"],confirm=True,confirm_conflict=True,reason="已核对")
            self.assertTrue(method().endswith("段外文字保留"))
            u=invoke("undo_preview",id=rid)
            invoke("undo",id=rid,preview=u["preview"],confirm=True,reason="撤销")
            self.assertEqual(method(),manual)
            s=invoke("status",id=rid)
            self.assertEqual(s["snapshot"]["source"]["text"],BODY)
            self.assertEqual([e["kind"] for e in s["events"]],["apply","apply","undo"])
            with self.assertRaises(sqlite3.IntegrityError):
                with store.connect() as c:
                    c.execute("UPDATE wj6_events SET payload='{}'")
            archive=root/"backup.zip"
            store.backup(archive)
            store=Store(workspace_restore(archive,root/"restore"))
            self.assertEqual(invoke("status",id=rid),s)
            self.assertEqual(method(),manual)
            share=perform(store,{"action":"export_preview","rev":store.legacy()["rev"],
                          "selection":[{"kind":"records","id":rid,"fields":["method"]}]},Conflict)
            self.assertIn("人改",share["html"])
            self.assertNotIn("48219",share["html"])
            save("records",{"method":manual.replace(END,"")},rid)
            with self.assertRaises(ValueError):
                invoke("preview",id=rid,inputs=new)
