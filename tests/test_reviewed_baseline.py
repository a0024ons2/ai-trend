import copy
import hashlib
import unittest
from datetime import timedelta
from pipeline import snapshot as sn, reviewed_baseline as rb
from pipeline.collectors.oss.sources import MODELS
from pipeline.source_inventory import inventory

class ReviewedBaselineTest(unittest.TestCase):
    def setUp(self):
        self.now=sn.ts(rb.CHECKED)+timedelta(days=1)
        self.doc=rb.build(self.now)
        self.s=self.doc["snapshot"]
        self.services={x["service_id"]:x for x in self.s["comparison"]}
    def test_schema(self):
        sn.validate(self.s,self.now)
        self.assertFalse(self.doc["publishable"])
        self.assertEqual(self.s["status"],"partial")
        self.assertLess(len(sn.encode(self.s)),500000)
    def test_deterministic(self):
        self.assertEqual(self.doc,rb.build(self.now+timedelta(days=10)))
    def test_no_future_review(self):
        with self.assertRaises(sn.Invalid):rb.build(sn.ts(rb.CHECKED)-timedelta(seconds=1))
    def test_source_allowlist(self):
        expected={r["group"]+":"+r["source_id"]:r["url"] for r in inventory()}
        expected.update({k:v[0] for k,v in rb.EXTRA.items()})
        for key,row in self.s["sources"].items():
            self.assertEqual(row["url"],expected[key])
            self.assertEqual(row["checked_at"],rb.CHECKED)
            self.assertIsNone(row["document_hash"])
    def test_all_services_and_fields(self):
        self.assertEqual(set(self.services),set(sn.SERVICES))
        for x in self.services.values():
            self.assertEqual(set(x["facts"]),set(sn.CMP))
            self.assertTrue(any(f["status"]=="verified" for f in x["facts"].values()))
            self.assertTrue(any(p["amount"]["status"]=="verified" for p in x["plans"]))
    def test_facts_have_evidence(self):
        for x in self.services.values():
            for f in x["facts"].values():
                if f["status"]=="verified":
                    self.assertIsNotNone(f["value"])
                    self.assertTrue(f["source_ids"])
                    self.assertIsNotNone(f["conditions"])
                    self.assertEqual(f["checked_at"],rb.CHECKED)
                else:self.assertIsNone(f["value"])
    def test_prices_conditions(self):
        for x in self.services.values():
            for p in x["plans"]:
                if p["amount"]["status"]=="verified":
                    self.assertTrue(p["currency"] and p["region"] and p["conditions"])
                    self.assertNotEqual(p["billing_cycle"],"unknown")
                else:self.assertIsNone(p["amount"]["value"])
    def test_plan_price_no_inferred_currency(self):
        p={p["plan_id"]:p for p in self.services["claude"]["plans"]}
        self.assertEqual(p["pro"]["region"],"米国")
        self.assertIsNone(p["max"]["amount"]["value"])
        self.assertIsNone(p["ultra"]["amount"]["value"])
        self.assertIsNone(p["max"]["currency"])
    def test_no_promotional_price_as_standard(self):
        p={p["plan_id"]:p for p in self.services["microsoft_copilot"]["plans"]}
        self.assertEqual(p["365_personal"]["amount"]["value"],2130)
        self.assertEqual(p["365_premium"]["amount"]["value"],3200)
    def test_plan_boundary(self):
        p={p["plan_id"]:p for p in self.services["chatgpt"]["plans"]}
        self.assertEqual(p["plus"]["currency"],"JPY")
        self.assertIn("最低",p["pro_minimum"]["conditions"])
    def test_no_fabricated_news(self):
        self.assertEqual(self.s["articles"],{})
        self.assertEqual(self.s["daily_ids"],[])
        self.assertTrue(all(w["status"]=="unconfirmed" for w in self.s["widget"].values()))
    def test_no_unmeasured_benchmark(self):
        self.assertTrue(all(not x["benchmarks"] and x["facts"]["CMP-10"]["status"]=="unknown" for x in self.services.values()))
        self.assertTrue(all(not m["benchmarks"] for m in self.s["llm_oss"]))
    def test_models_align_with_adapter_ids(self):
        ids={m["model_id"] for m in self.s["llm_oss"]}
        for sid,provider,repo in MODELS:
            expected="m_"+hashlib.sha256((provider+"\0"+repo.split("/",1)[1]).encode()).hexdigest()[:24]
            self.assertIn(expected,ids)
        self.assertEqual(len(ids),len(self.s["llm_oss"]))
    def test_license_not_commercial_permission(self):
        for m in self.s["llm_oss"]:
            self.assertEqual(m["local_execution"]["status"],"unknown")
            self.assertEqual(m["facts"]["OSS-04"]["status"],"unknown")
            self.assertIsNone(m["release_date"])
            if m["license_id"]["status"]=="verified":
                self.assertEqual(m["facts"]["OSS-07"]["status"],"needs_review")
    def test_no_unreviewed_initial_publish(self):
        with self.assertRaises(sn.Invalid):sn.merge(None,self.s,initial=True,reviewed=False,now=self.now)
    def test_manual_review_preserves_value(self):
        new=copy.deepcopy(self.s)
        new["generated_at"]=sn.stamp(self.now)
        new["window_end"]=sn.stamp(self.now)
        key="CMP-03"
        entry=new["comparison"][0]
        old_value=entry["facts"][key]["value"]
        entry["facts"][key]=sn.fact()
        result,state=sn.merge(self.s,new,reviewed=False,now=self.now)
        self.assertEqual(state,"partial_update")
        self.assertEqual(result["comparison"][0]["facts"][key]["value"],old_value)
        self.assertEqual(result["comparison"][0]["facts"][key]["checked_at"],rb.CHECKED)
    def test_source_failure_stale(self):
        new=copy.deepcopy(self.s)
        new["generated_at"]=sn.stamp(self.now)
        new["window_end"]=sn.stamp(self.now)
        sid="features:chatgpt_limits"
        new["sources"][sid]["status"]="failed"
        new["sources"][sid]["last_success_at"]=None
        new["comparison"][0]["facts"]["CMP-03"]=sn.fact()
        result,state=sn.merge(self.s,new,reviewed=False,now=self.now)
        f=result["comparison"][0]["facts"]["CMP-03"]
        self.assertEqual(f["status"],"stale")
        self.assertEqual(f["checked_at"],rb.CHECKED)

if __name__=="__main__":unittest.main()
