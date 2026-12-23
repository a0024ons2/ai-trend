import copy
import hashlib
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from pipeline import refresh_snapshot as r, publish_snapshot as ps, snapshot as sn, snapshot_adapter as sa, diff_update as du
from pipeline.configuration import LIMITS
from tests.test_snapshot_adapter import sample,NOW

LATER=NOW+timedelta(days=1)

def incoming():
    b=sample()
    b["generated_at"]=LATER.isoformat()
    for section in b["sections"].values():
        for key in ("sources","results"):
            for row in section["data"].get(key,[]):row["checked_at"]=LATER.isoformat()
    d=b["sections"]["news"]["data"];d["as_of"]=LATER.isoformat()
    for row in (d["records"][0],b["enrichment"]["news_review"][0]):
        row.update(url="https://openai.com/news/new-demo",published_at=(LATER-timedelta(hours=1)).isoformat())
    b["enrichment"].update(model=LIMITS["model"],attempted_api_calls=1,request_bytes=1000,
        retry_attempts=0,max_output_tokens_per_request=1000,stop_reason=None,
        coverage={"news":{"input":1,"processed":1,"unprocessed":0}})
    return b

class RefreshTest(unittest.TestCase):
    def setUp(self):
        self.old=ps.initial_snapshot(sa.preview(sample(),NOW)[0],confirmed=True,now=NOW)
        self.bundle=incoming()
    def go(self):return r.refresh(self.old,self.bundle,LATER)
    def test_retains_reviewed_values_and_merges_news(self):
        s,d=self.go()
        self.assertEqual((len(s["articles"]),len(s["daily_ids"]),len(s["weekly_ids"])),(2,1,2))
        self.assertEqual((len(s["llm_oss"]),len(s["sources"])),(11,58))
        self.assertEqual(sum(f["value"] is not None for x in s["comparison"] for f in x["facts"].values()),40)
        self.assertEqual(sum(p["amount"]["value"] is not None for x in s["comparison"] for p in x["plans"]),18)
        self.assertEqual(sum(f["status"]=="verified" for x in s["comparison"] for f in x["facts"].values()),0)
        self.assertEqual(s["status"],"partial")
        self.assertEqual(d["mode"],"partial_update")
        r.preserve_values(self.old,s)
    def test_no_mutation(self):
        original=copy.deepcopy(self.old);self.go();self.assertEqual(original,self.old)
    def test_all_failure(self):
        for section in self.bundle["sections"].values():section["status"]="failed"
        with self.assertRaises(sn.Invalid):self.go()
    def test_no_ai_result(self):
        e=self.bundle["enrichment"];e["news_review"]=[];e["coverage"]["news"].update(processed=0,unprocessed=1);e["stop_reason"]="http_503"
        with self.assertRaisesRegex(sn.Invalid,"no conclusive"):self.go()
    def test_only_review_results(self):
        self.bundle["enrichment"]["news_review"][0]["decision"]="review"
        with self.assertRaisesRegex(sn.Invalid,"no conclusive"):self.go()
    def test_partial_after_transient_error(self):
        self.bundle["enrichment"]["stop_reason"]="http_503"
        self.assertEqual(self.go()[0]["status"],"partial")
    def test_quota_and_auth_and_invalid_response(self):
        for reason in ("http_429","http_403","http_404","network_or_response_validation","secret_missing"):
            self.bundle["enrichment"]["stop_reason"]=reason
            with self.assertRaisesRegex(sn.Invalid,"unsafe API stop"):self.go()
    def test_budget_limits(self):
        for key,limit in (("attempted_api_calls",8),("request_bytes",30000),("retry_attempts",2)):
            with self.subTest(key=key):
                b=copy.deepcopy(self.bundle)
                b["enrichment"][key]=limit+1
                with self.assertRaisesRegex(sn.Invalid,"budget"):r.refresh(self.old,b,LATER)
    def test_wrong_model(self):
        self.bundle["enrichment"]["model"]="other"
        with self.assertRaisesRegex(sn.Invalid,"unapproved model"):self.go()
    def test_valid_no_news(self):
        self.bundle["sections"]["news"]["data"]["records"]=[]
        e=self.bundle["enrichment"];e["news_review"]=[];e["coverage"]["news"].update(input=0,processed=0,unprocessed=0)
        s,_=self.go()
        self.assertEqual(len(s["articles"]),1)
        self.assertEqual(len(s["daily_ids"]),0)
    def test_expiration(self):
        # Old article remains valid at old window, but not at the new one.
        a=next(iter(self.old["articles"].values()))
        a["published_at"]=sn.stamp(NOW-timedelta(days=6,hours=1))
        self.old["daily_ids"],self.old["weekly_ids"],self.old["widget"]=sn.select(self.old["articles"],NOW,{c:"partial" for c in sn.CATEGORIES})
        self.assertEqual(len(self.go()[0]["articles"]),1)
    def test_bound_preserves_selected(self):
        s=self.go()[0];template=next(iter(s["articles"].values()))
        for i in range(48):
            a=copy.deepcopy(template);a["url"]="https://openai.com/news/example-"+str(i);a["id"]=sn.article_id(a["url"])
            a["published_at"]=sn.stamp(LATER-timedelta(hours=i+1));s["articles"][a["id"]]=a
        s["daily_ids"],s["weekly_ids"],s["widget"]=sn.select(s["articles"],LATER,{c:"partial" for c in sn.CATEGORIES})
        selected=set(s["daily_ids"]+s["weekly_ids"]);r.bound_articles(s)
        self.assertEqual(len(s["articles"]),40);self.assertTrue(selected<=set(s["articles"]));sn.validate(s,LATER)
    def test_prepare_allowlist(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);(root/"previous.json").write_bytes(sn.encode(self.old))
            (root/"enriched-review-bundle.json").write_text(json.dumps(self.bundle),encoding="utf-8")
            rep=r.prepare(root/"previous.json",root,root/"site",LATER)
            self.assertEqual(sorted(x.name for x in (root/"site").iterdir()),["index.html","snapshot.json"])
            self.assertEqual(rep["sha256"],hashlib.sha256((root/"site/snapshot.json").read_bytes()).hexdigest())
    def test_failed_prepare_no_artifact(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);raw=sn.encode(self.old);(root/"previous.json").write_bytes(raw)
            self.bundle["enrichment"]["stop_reason"]="http_429"
            (root/"enriched-review-bundle.json").write_text(json.dumps(self.bundle),encoding="utf-8")
            with self.assertRaises(sn.Invalid):r.prepare(root/"previous.json",root,root/"site",LATER)
            self.assertFalse((root/"site").exists())
            self.assertEqual((root/"previous.json").read_bytes(),raw)
    def test_previous_invalid(self):
        for raw in (None,b"{}",b"not json",b"x"*(sn.MAX_BYTES+1)):
            with self.assertRaises(ValueError):r.existing(raw,LATER)
    @patch.object(ps,"fetch")
    def test_fetch_existing_exact(self,get):
        raw=sn.encode(self.old);get.side_effect=[raw,None]
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/"previous.json";r.fetch_previous(path,LATER)
            self.assertEqual(path.read_bytes(),raw)
    @patch.object(ps,"fetch")
    def test_fetch_absence_fails_without_file(self,get):
        get.return_value=None
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/"previous.json"
            with self.assertRaises(sn.Invalid):r.fetch_previous(path,LATER)
            self.assertFalse(path.exists())
    @patch.object(ps,"fetch")
    def test_predeploy_unchanged(self,get):
        raw=sn.encode(self.old);get.return_value=raw
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/"previous.json";path.write_bytes(raw)
            r.assert_unchanged(path,LATER)
            get.return_value=sn.encode(self.go()[0])
            with self.assertRaisesRegex(sn.Invalid,"generation changed"):r.assert_unchanged(path,LATER)
    @patch.object(ps,"fetch")
    def test_verify_without_verified_fields(self,get):
        raw=sn.encode(self.go()[0]);get.side_effect=[raw,None]
        r.verify_once(r.digest(raw),len(raw),LATER)
    @patch.object(ps,"fetch")
    def test_verify_wrong_checksum(self,get):
        raw=sn.encode(self.go()[0]);get.return_value=raw
        with self.assertRaisesRegex(sn.Invalid,"mismatch"):r.verify_once("0"*64,len(raw),LATER)

if __name__=="__main__":unittest.main()
