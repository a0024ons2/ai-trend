import copy
import unittest
from datetime import timedelta
from pipeline import snapshot as sn, snapshot_adapter as sa, reviewed_baseline as rb, diff_update as du
from tests.test_snapshot_adapter import sample,NOW

class DiffUpdateTest(unittest.TestCase):
    def setUp(self):
        self.old=rb.build(NOW)["snapshot"]
        self.new,_=sa.preview(sample(),NOW)
        self.sid="prices:claude"
        self.field="CMP-02"
        self.service=1
    def go(self):
        return du.update(self.old,self.new,NOW)
    def field_value(self,s):
        return s["comparison"][self.service]["facts"][self.field]
    def hash_pair(self,a="a",b="a"):
        self.old["sources"][self.sid]["document_hash"]=a*64
        self.new["sources"][self.sid]["document_hash"]=b*64
    def test_baseline_live_shape(self):
        s,d=self.go()
        self.assertEqual((len(s["comparison"]),len(s["llm_oss"]),len(s["sources"])),(5,11,58))
        self.assertEqual(sum(f["value"] is not None for x in s["comparison"] for f in x["facts"].values()),40)
        self.assertEqual(sum(p["amount"]["value"] is not None for x in s["comparison"] for p in x["plans"]),18)
        self.assertFalse(d["publishable"])
        self.assertEqual(len(s["articles"]),1)
        self.assertTrue(d["candidate_review"]["models"])
        self.assertEqual(d["candidate_review"]["benchmarks"],1)
    def test_same_hash_retains_verified(self):
        self.hash_pair()
        s,d=self.go()
        self.assertEqual(d["source_changes"][self.sid],"unchanged")
        self.assertEqual(self.field_value(s),self.field_value(self.old))
    def test_changed_hash_needs_review(self):
        self.hash_pair("a","b")
        s,d=self.go()
        self.assertEqual(d["source_changes"][self.sid],"document_changed")
        self.assertEqual(self.field_value(s)["status"],"needs_review")
        self.assertEqual(self.field_value(s)["value"],self.field_value(self.old)["value"])
        self.assertEqual(self.field_value(s)["checked_at"],rb.CHECKED)
    def test_first_hash_not_verified(self):
        self.new["sources"][self.sid]["document_hash"]="b"*64
        s,d=self.go()
        self.assertEqual(d["source_changes"][self.sid],"baseline_hash_missing")
        self.assertEqual(self.field_value(s)["status"],"needs_review")
    def test_missing_hash_not_verified(self):
        s,d=self.go()
        self.assertEqual(d["source_changes"][self.sid],"hash_unavailable")
        self.assertEqual(self.field_value(s)["status"],"needs_review")
    def test_unmonitored_source_not_failed_attempt(self):
        s,d=self.go()
        sid="review:chatgpt_jp_plans"
        self.assertEqual(d["source_changes"][sid],"not_monitored")
        self.assertEqual(s["sources"][sid]["status"],"partial")
        self.assertEqual(s["sources"][sid]["checked_at"],rb.CHECKED)
        self.assertEqual(s["comparison"][0]["facts"]["CMP-02"]["status"],"stale")
    def test_failure_preserve_hash_and_review_date(self):
        self.hash_pair()
        self.new["sources"][self.sid].update(status="failed",last_success_at=None,document_hash=None)
        s,d=self.go()
        self.assertEqual(d["source_changes"][self.sid],"unavailable")
        self.assertEqual(s["sources"][self.sid]["document_hash"],"a"*64)
        self.assertEqual(s["sources"][self.sid]["last_success_at"],rb.CHECKED)
        self.assertEqual(self.field_value(s)["status"],"stale")
        self.assertEqual(self.field_value(s)["checked_at"],rb.CHECKED)
    def test_recovered_not_auto_verified(self):
        self.hash_pair()
        self.old["sources"][self.sid]["status"]="partial"
        for f in du.input_facts(self.old):
            if self.sid in f["source_ids"] and f["status"]=="verified":f["status"]="stale"
        s,d=self.go()
        self.assertEqual(d["source_changes"][self.sid],"recovered_same_hash")
        self.assertEqual(self.field_value(s)["status"],"needs_review")
    def test_previous_needs_review_stays_pending(self):
        self.hash_pair()
        self.field_value(self.old)["status"]="needs_review"
        s,_=self.go()
        self.assertEqual(self.field_value(s)["status"],"needs_review")
    def test_additional_source_needs_review(self):
        self.hash_pair()
        self.new["comparison"][self.service]["facts"][self.field]=sn.fact(status="needs_review",source_ids=["features:claude_plans"],checked_at=sn.stamp(NOW))
        s,_=self.go()
        self.assertEqual(self.field_value(s)["status"],"needs_review")
        self.assertEqual(self.field_value(s)["source_ids"],[self.sid])
    def test_incoming_value_forbidden(self):
        self.new["comparison"][0]["facts"]["CMP-02"]=sn.fact("unapproved","needs_review",["prices:chatgpt"],sn.stamp(NOW))
        with self.assertRaises(sn.Invalid):self.go()
    def test_verified_incoming_forbidden(self):
        self.new["comparison"][0]["facts"]["CMP-02"]=sn.fact("unapproved","verified",["prices:chatgpt"],sn.stamp(NOW))
        with self.assertRaises(sn.Invalid):self.go()
    def test_all_failure_preserves_previous(self):
        self.new["status"]="failed"
        s,d=self.go()
        self.assertEqual(s,self.old)
        self.assertEqual(d["mode"],"retain_previous")
        self.assertTrue(d["preserved_previous"])
    def test_non_newer_rejected(self):
        with self.assertRaises(sn.Invalid):du.update(self.old,self.old,NOW)
    def test_source_url_change_rejected(self):
        self.new["sources"][self.sid]["url"]="https://claude.com/other"
        with self.assertRaises(sn.Invalid):self.go()
    def test_source_time_rollback_rejected(self):
        self.new["sources"][self.sid]["checked_at"]="2026-12-23T07:00:00Z"
        self.new["sources"][self.sid]["last_success_at"]="2026-12-23T07:00:00Z"
        with self.assertRaises(sn.Invalid):self.go()
    def test_pending_plan_no_promotion(self):
        self.new["comparison"][0]["plans"]=[{"plan_id":"unapproved","region":None,"currency":None,"tax":"unknown","billing_cycle":"unknown","amount":sn.fact(),"conditions":None}]
        s,d=self.go()
        self.assertEqual(len(s["comparison"][0]["plans"]),len(self.old["comparison"][0]["plans"]))
        self.assertEqual(d["candidate_review"]["plans"][0]["plan_id"],"unapproved")
    def test_no_model_or_benchmark_growth(self):
        s,d=self.go()
        self.assertEqual({x["model_id"] for x in s["llm_oss"]},{x["model_id"] for x in self.old["llm_oss"]})
        self.assertTrue(all(not x["benchmarks"] for x in s["comparison"]))
        self.assertGreater(d["candidate_review"]["benchmarks"],0)
    def test_no_mutation(self):
        a,b=copy.deepcopy(self.old),copy.deepcopy(self.new)
        self.go()
        self.assertEqual((a,b),(self.old,self.new))
    def test_news_retention_and_expiration(self):
        s,d=self.go()
        later=NOW+timedelta(days=1);b=sample()
        b["generated_at"]=later.isoformat();b["sections"]["news"]["data"]["as_of"]=later.isoformat()
        b["enrichment"]["news_review"]=[]
        n,_=sa.preview(b,later)
        r,_=du.update(s,n,later)
        self.assertEqual(len(r["articles"]),1)
        self.assertEqual(r["daily_ids"],[])
        self.assertEqual(len(r["weekly_ids"]),1)
        much_later=NOW+timedelta(days=8)
        b["generated_at"]=much_later.isoformat();b["sections"]["news"]["data"]["as_of"]=much_later.isoformat()
        n,_=sa.preview(b,much_later)
        r,_=du.update(r,n,much_later)
        self.assertEqual(r["articles"],{})
    def test_collection_only(self):
        b=sample();del b["enrichment"]
        c=du.collection_only(b)
        s,_=sa.preview(c,NOW)
        self.assertEqual(s["articles"],{})
        self.assertEqual(s["widget"]["gpt"]["status"],"partial")
        self.assertNotIn("enrichment",b)
        with self.assertRaises(sn.Invalid):du.collection_only(c)

if __name__=="__main__":unittest.main()
