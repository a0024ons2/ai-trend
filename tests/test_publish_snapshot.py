import copy
import hashlib
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from pipeline import publish_snapshot as p, snapshot as sn, snapshot_adapter as sa, reviewed_baseline as rb, diff_update as du
from tests.test_snapshot_adapter import sample, NOW

class InitialPublishTest(unittest.TestCase):
    def setUp(self):
        self.preview=sa.preview(sample(),NOW)[0]
        self.old=rb.build(NOW)["snapshot"]
    def build(self):
        return p.initial_snapshot(self.preview,confirmed=True,now=NOW)
    def test_reviewed_seed_only(self):
        s=self.build()
        self.assertEqual(s["comparison"],self.old["comparison"])
        self.assertEqual(s["llm_oss"],self.old["llm_oss"])
        self.assertEqual(s["articles"],self.preview["articles"])
        self.assertEqual(s["widget"],self.preview["widget"])
        self.assertEqual(len(s["sources"]),58)
        self.assertEqual(s["status"],"partial")
        self.assertEqual(sum(f["status"]=="verified" for x in s["comparison"] for f in x["facts"].values()),40)
        sn.validate(s,NOW)
    def test_original_hash_and_timestamp(self):
        key=next(k for k in self.old["sources"] if k in self.preview["sources"])
        self.preview["sources"][key]["document_hash"]="a"*64
        self.assertEqual(self.build()["sources"][key],self.old["sources"][key])
    def test_source_failure_stales_value(self):
        key=next(f["source_ids"][0] for f in self.old["comparison"][0]["facts"].values()
                 if f["status"]=="verified" and f["source_ids"][0] in self.preview["sources"])
        self.preview["sources"][key].update(status="failed",last_success_at=None,document_hash=None)
        s=self.build()
        old_facts=list(du.input_facts(self.old))
        new_facts=list(du.input_facts(s))
        for old,new in zip(old_facts,new_facts):
            if old["status"]=="verified" and key in old["source_ids"]:
                self.assertEqual(new,dict(old,status="stale"))
            else:self.assertEqual(new,old)
        self.assertEqual(s["sources"][key]["last_success_at"],rb.CHECKED)
    def test_explicit_authorization(self):
        with self.assertRaises(sn.Invalid):p.initial_snapshot(self.preview,now=NOW)
        with self.assertRaises(sn.Invalid):p.initial_snapshot(self.preview,confirmed=1,now=NOW)
    def test_empty_news(self):
        b=sample();b["enrichment"]["news_review"]=[]
        self.preview=sa.preview(b,NOW)[0]
        with self.assertRaises(sn.Invalid):self.build()
    def test_injected_value(self):
        x=self.preview["comparison"][0]["facts"]["CMP-01"]
        x["value"]="not reviewed"
        with self.assertRaises(sn.Invalid):self.build()
    def test_old_review(self):
        with self.assertRaisesRegex(sn.Invalid,"seed too old"):
            p.initial_snapshot(self.preview,confirmed=True,now=NOW+timedelta(days=1))
    def test_stale_collection(self):
        with self.assertRaisesRegex(sn.Invalid,"fresh collection"):
            p.initial_snapshot(self.preview,confirmed=True,now=NOW+timedelta(hours=3))
    def test_changed_url(self):
        key=next(iter(self.preview["sources"]))
        self.preview["sources"][key]["url"]="https://example.com/"
        with self.assertRaises(sn.Invalid):self.build()
    def test_missing_inventory(self):
        key=next(k for k in self.preview["sources"] if k.startswith("oss:") and k not in
                 {i for f in du.input_facts(self.preview) for i in f["source_ids"]})
        del self.preview["sources"][key]
        with self.assertRaises(sn.Invalid):self.build()
    def test_failed_generation(self):
        self.preview["status"]="failed"
        with self.assertRaises(sn.Invalid):self.build()
    def test_artifact(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);sn.write_atomic(root/"snapshot-preview.json",self.preview,NOW)
            report=p.prepare(root,root/"site",confirmed=True,now=NOW)
            self.assertEqual(sorted(i.name for i in (root/"site").iterdir()),["index.html","snapshot.json"])
            raw=(root/"site/snapshot.json").read_bytes()
            self.assertEqual(report["sha256"],hashlib.sha256(raw).hexdigest())
            self.assertEqual(report["bytes"],len(raw))
            self.assertEqual(report["models"],11)
            with self.assertRaises(FileExistsError):p.prepare(root,root/"site",confirmed=True,now=NOW)
    def test_no_output_without_confirmation(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);sn.write_atomic(root/"snapshot-preview.json",self.preview,NOW)
            with self.assertRaises(sn.Invalid):p.prepare(root,root/"site",now=NOW)
            self.assertFalse((root/"site").exists())

class PublicationGuardTest(unittest.TestCase):
    def health(self):
        return json.dumps({"mode":"connection_probe","production_data":False,"run_id":p.PROBE_RUN,
                           "revision":p.PROBE_SHA,"checked_at":rb.CHECKED}).encode()
    @patch.object(p,"fetch")
    def test_preflight(self,get):
        get.side_effect=[None,self.health()]
        p.preflight(NOW)
        self.assertEqual([x.args[0] for x in get.call_args_list],["snapshot.json","health.json"])
    @patch.object(p,"fetch")
    def test_existing_snapshot(self,get):
        get.return_value=b"{}"
        with self.assertRaisesRegex(sn.Invalid,"existing snapshot"):p.preflight(NOW)
        self.assertEqual(get.call_count,1)
    @patch.object(p,"fetch")
    def test_missing_marker(self,get):
        get.return_value=None
        with self.assertRaises(sn.Invalid):p.preflight(NOW)
    @patch.object(p,"fetch")
    def test_wrong_marker(self,get):
        get.side_effect=[None,self.health().replace(p.PROBE_RUN.encode(),b"123")]
        with self.assertRaises(sn.Invalid):p.preflight(NOW)
    @patch.object(p,"fetch")
    def test_bad_duplicate_json(self,get):
        get.side_effect=[None,b'{"mode":"connection_probe","mode":"other"}']
        with self.assertRaises(sn.Invalid):p.preflight(NOW)
    @patch.object(p,"fetch")
    def test_verify(self,get):
        raw=sn.encode(p.initial_snapshot(sa.preview(sample(),NOW)[0],confirmed=True,now=NOW))
        get.side_effect=[raw,None]
        p.verify_once(hashlib.sha256(raw).hexdigest(),len(raw),NOW)
    @patch.object(p,"fetch")
    def test_verify_checksum(self,get):
        get.return_value=b"{}"
        with self.assertRaises(sn.Invalid):p.verify_once("a"*64,2,NOW)
    @patch.object(p,"fetch")
    def test_verify_old_marker(self,get):
        raw=sn.encode(p.initial_snapshot(sa.preview(sample(),NOW)[0],confirmed=True,now=NOW))
        get.side_effect=[raw,self.health()]
        with self.assertRaisesRegex(sn.Invalid,"old probe marker"):p.verify_once(hashlib.sha256(raw).hexdigest(),len(raw),NOW)
    @patch.object(p,"build_opener")
    def test_only_404_is_absence(self,opener):
        from urllib.error import HTTPError
        for code in (301,403,429,503):
            opener.return_value.open.side_effect=HTTPError(p.BASE,code,"",None,None)
            with self.assertRaises(sn.Invalid):p.fetch("snapshot.json",100)
        opener.return_value.open.side_effect=HTTPError(p.BASE,404,"",None,None)
        self.assertIsNone(p.fetch("snapshot.json",100))
    def test_no_redirect(self):
        self.assertIsNone(p.NoRedirect().redirect_request(None,None,None,None,None,None))

if __name__=="__main__":unittest.main()
