import copy
import hashlib
import unittest
from datetime import datetime, timezone, timedelta
from pipeline import snapshot as sn, snapshot_adapter as sa
from pipeline.source_inventory import inventory
from pipeline.collect import JOBS

NOW=datetime(2026,12,23,12,tzinfo=timezone.utc)

def sample():
    stamp=NOW.isoformat()
    sections={k:{"status":"collected","data":{("results" if k in ("prices","api") else "sources"):[]}} for k in JOBS}
    for r in inventory():
        group=r["group"]
        section="benchmarks_and_llms" if group=="benchmarks" else group
        key="results" if group in ("prices","api") else "sources"
        row={"source_id":r["source_id"],"source":r["source_id"],"status":"fetched","checked_at":stamp}
        if group=="news":
            row.update(category=sa.NEWS_MAP[r["source_id"]][0],status="ok",selected=1,unique=1)
        sections[section]["data"][key].append(row)
    d=sections["news"]["data"]
    d["as_of"]=stamp
    d["records"]=[{"id":"n1","source":"openai","category":"gpt","url":"https://openai.com/news/demo?utm_source=test#heading","published_at":(NOW-timedelta(hours=1)).isoformat()}]
    review=[dict(d["records"][0],decision="include",relevant=True,importance="high",summary_ja="新モデルの提供が発表されました。")]
    evidence={"id":"e1","source":"chatgpt_plans","service":"chatgpt","field":"chat","excerpt":"Chat is included."}
    evidence["evidence_hash"]=hashlib.sha256(evidence["excerpt"].encode()).hexdigest()
    sections["features"]["data"]["records"]=[evidence]
    sections["prices"]["data"]["results"][0]["candidates"]=[{"amount":999}]
    sections["model_catalog"]["data"]["sources"][0].update(provider="openai",models=1)
    sid,provider,repo=sa.MODELS[0]
    sections["oss"]["data"]["models"]=[{"model_id":repo,"provider":provider,"license_declared":"example"}]
    sections["benchmarks_and_llms"]["data"].update(arena_license_verified=True,benchmark_candidates=[
        {"subset":"text","data_license":"CC-BY-4.0","organization":"OpenAI","model_name":"test-model","category":"overall","published_date":"2026-12-20","rating":1234}],
        documents={"muse_news":{"models":["Muse Wonder","Muse Wonder Full"]},"grok_models":[{"model_id":"grok-example"},{"model_id":"grok-example"}]})
    return {"integration_schema_version":1,"generated_at":stamp,"status":"review_only","publishable":False,"sections":sections,
            "enrichment":{"publishable":False,"status":"review_required","news_review":review,"feature_review":[copy.deepcopy(evidence)]}}

class AdapterTest(unittest.TestCase):
    def setUp(self):
        self.b=sample()
    def run_preview(self):
        return sa.preview(self.b,NOW)
    def test_valid(self):
        s,r=self.run_preview()
        sn.validate(s,NOW)
        self.assertEqual((r["source_count"],r["services"],r["articles"],r["daily"],r["weekly"],r["models"]),(55,5,1,1,1,4))
        self.assertFalse(r["publishable"])
        self.assertEqual(next(iter(s["articles"].values()))["url"],"https://openai.com/news/demo")
        self.assertTrue(next(iter(s["articles"].values()))["title_ja"].startswith("要約："))
        self.assertEqual(s["status"],"partial")
    def test_never_promotes(self):
        s,r=self.run_preview()
        x=s["comparison"][0]
        self.assertEqual(x["plans"],[])
        for k in ("CMP-01","CMP-02","CMP-04","CMP-10"):
            self.assertEqual(x["facts"][k]["status"],"needs_review")
        self.assertEqual(x["benchmarks"][0]["value"]["value"],None)
        self.assertEqual(x["benchmarks"][0]["measurement_date"],None)
        self.assertTrue(all(f["value"] is None for item in s["comparison"] for f in item["facts"].values()))
        self.assertEqual(r["verified_comparison_values"],0)
        self.assertTrue(all(m["license_id"]["value"] is None and m["local_execution"]["value"] is None for m in s["llm_oss"]))
        with self.assertRaises(sn.Invalid):sn.merge(None,s,initial=True,reviewed=True,now=NOW)
    def test_unprocessed_partial(self):
        self.b["enrichment"]["news_review"]=[]
        s,r=self.run_preview()
        self.assertEqual(s["widget"]["gpt"]["status"],"partial")
        self.assertEqual(r["articles"],0)
    def test_review_partial(self):
        self.b["enrichment"]["news_review"][0]["decision"]="review"
        self.assertEqual(self.run_preview()[0]["widget"]["gpt"]["status"],"partial")
    def test_missing_source(self):
        rows=self.b["sections"]["news"]["data"]["sources"]
        rows[:]=[r for r in rows if r["source"]!="microsoft"]
        s,r=self.run_preview()
        self.assertEqual(s["sources"]["news:microsoft"]["status"],"failed")
        self.assertEqual(s["widget"]["copilot"]["status"],"partial")
    def test_date_limits(self):
        for delta,expected in ((24,0),(23,1),(167,0),(168,0)):
            for rec in (self.b["sections"]["news"]["data"]["records"][0],self.b["enrichment"]["news_review"][0]):
                rec["published_at"]=(NOW-timedelta(hours=delta)).isoformat()
            s,r=self.run_preview()
            self.assertEqual(r["daily"],expected)
            self.assertEqual(r["weekly"],int(delta<168))
    def test_duplicate_review(self):
        self.b["enrichment"]["news_review"]*=2
        with self.assertRaises(sn.Invalid):self.run_preview()
    def test_duplicate_source(self):
        self.b["sections"]["news"]["data"]["sources"]*=2
        with self.assertRaises(sn.Invalid):self.run_preview()
    def test_changed_feature(self):
        self.b["enrichment"]["feature_review"][0]["source"]="claude_plans"
        with self.assertRaises(sn.Invalid):self.run_preview()
    def test_changed_news(self):
        self.b["enrichment"]["news_review"][0]["url"]="https://openai.com/changed"
        with self.assertRaises(sn.Invalid):self.run_preview()
    def test_unsafe_url(self):
        for url in ("https://evil.example/path","http://openai.com/a","https://openai.com:1234/a"):
            for row in (self.b["sections"]["news"]["data"]["records"][0],self.b["enrichment"]["news_review"][0]):
                row["url"]=url
            with self.assertRaises(sn.Invalid):self.run_preview()
    def test_unlicensed(self):
        self.b["sections"]["benchmarks_and_llms"]["data"]["arena_license_verified"]=False
        self.assertEqual(self.run_preview()[1]["benchmark_review_placeholders"],0)
    def test_failed_all(self):
        self.b["sections"]={k:{"status":"failed"} for k in JOBS}
        with self.assertRaises(sn.Invalid):self.run_preview()
    def test_stable_ids(self):
        first=self.run_preview()[0]
        second=self.run_preview()[0]
        self.assertEqual(first,second)
    def test_wrong_bundle(self):
        self.b["publishable"]=True
        with self.assertRaises(sn.Invalid):self.run_preview()
    def test_duplicate_json_keys(self):
        with self.assertRaises(sn.Invalid):sa.no_duplicates([("a",1),("a",2)])

if __name__=="__main__":unittest.main()
