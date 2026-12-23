import contextlib
import io
import json
import unittest
from datetime import date
from urllib.error import HTTPError
from pipeline.collectors.benchmarks.benchmark import DATASET,parse_rows,vote_count,verified_license
from pipeline.collectors.benchmarks.collect import validate_url,FetchBlocked
from pipeline.collectors.benchmarks.repair import muse_candidates,grok_candidates,MUSE_URL,GROK_URL,run
from tests.test_benchmark import make_row,parse

HEADER="### Text API Pricing\n| Model | Context | Input / 1M tokens | Cached input / 1M tokens | Output / 1M tokens |\n|---|---|---|---|---|\n"
ROW="| grok-example (< 200k prompt tokens) | 500k | $2.00 | $0.50 | $6.00 |\n"
ROW2="| grok-example (≥ 200k prompt tokens) | 500k | $4.00 | $1.00 | $12.00 |\n"

class RepairTest(unittest.TestCase):
    def test_float_vote(self):
        for config in ("text","webdev"):
            rows,stats=parse([make_row(votes=5030.0)],config)
            self.assertEqual(rows[0]["vote_count"],5030)
            self.assertIs(type(rows[0]["vote_count"]),int)
            self.assertEqual(stats["vote_json_types"],{"float":1})
            self.assertEqual(stats["rejected_reasons"],{})
    def test_vote_invalid(self):
        for value in (False,True,0,-1,0.0,-1.0,3.5,1e60,float("inf"),float("nan"),"30",None,2**53,10**500):
            with self.subTest(value=str(value)[:20]):
                self.assertIsNone(vote_count(value))
    def test_vote_upper(self):
        self.assertEqual(vote_count(float(2**53-1)),2**53-1)
    def test_rejected_reasons(self):
        rows,stats=parse([make_row(votes=3.5),make_row(published="bad"),make_row(lower=1100),make_row(),make_row()])
        self.assertEqual(len(rows),1)
        self.assertEqual(stats["rejected_reasons"],{"vote_count":1,"date_format":1,"rating_or_ci":1,"duplicate":1})
        self.assertEqual(sum(stats["rejected_reasons"].values()),stats["invalid"])
    def test_muse(self):
        x=muse_candidates(["Introducing Muse Wonder and Muse Wonder Full","Meta Model API and Muse Code subscribers"])
        self.assertEqual(x["models"],["Muse Wonder","Muse Wonder Full"])
        self.assertTrue(x["api_mention"])
        self.assertTrue(x["subscriber_mention"])
        self.assertEqual(x["availability_now"],"unverified")
    def test_muse_wrong_page(self):
        self.assertEqual(muse_candidates(["Muse Wonder is discussed in this page."])["models"],[])
    def test_grok_tiers(self):
        rows=grok_candidates(HEADER+ROW+ROW2+"### Image & Video Pricing\n"+ROW)
        self.assertEqual(len(rows),2)
        self.assertEqual([r["prompt_threshold_operator"] for r in rows],["<","≥"])
        self.assertEqual([r["prompt_threshold_tokens"] for r in rows],[200000,200000])
        self.assertEqual(rows[0]["input_price"],"2.00")
        self.assertEqual(rows[1]["input_price"],"4.00")
        self.assertEqual(rows[0]["free_tier"],"unverified")
    def test_grok_unconditional(self):
        rows=grok_candidates(HEADER+ROW.replace(" (< 200k prompt tokens)",""))
        self.assertEqual(len(rows),1)
        self.assertIsNone(rows[0]["prompt_threshold_tokens"])
    def test_grok_other_header(self):
        self.assertEqual(grok_candidates(HEADER.replace("Text API Pricing","Voice Pricing")+ROW),[])
        self.assertEqual(grok_candidates(HEADER.replace("Cached input / 1M tokens","Other")+ROW),[])
    def test_grok_duplicates(self):
        self.assertEqual(grok_candidates(HEADER+ROW+ROW),[])
    def test_grok_bad_price(self):
        self.assertEqual(grok_candidates(HEADER+ROW.replace("$2.00","free")),[])
    def test_grok_bad_threshold(self):
        self.assertEqual(grok_candidates(HEADER+ROW.replace("200k prompt tokens","region only")),[])
    def test_fixed_urls(self):
        self.assertEqual(validate_url("muse_news",MUSE_URL),MUSE_URL)
        self.assertEqual(validate_url("grok_models",GROK_URL),GROK_URL)
        for sid,url in (("grok_models",GROK_URL+"?other=abc"),("grok_models","https://api.x.ai/v1/chat/completions"),("muse_news","https://about.fb.com/news/other/")):
            with self.assertRaises(FetchBlocked):
                validate_url(sid,url)
    def test_bad_license_tags(self):
        self.assertFalse(verified_license({"id":DATASET,"private":False,"cardData":{"license":"cc-by-4.0"},"tags":"license:cc-by-4.0"}))
    def test_no_rows_without_license(self):
        called=[]
        def fetch(key,url,*_,**kw):
            called.append(key)
            if key=="arena_metadata":
                return json.dumps({"id":DATASET,"private":False,"cardData":{"license":"other"}}).encode(),"application/json",url,0
            raise HTTPError(url,403,"",{},None)
        with contextlib.redirect_stdout(io.StringIO()):
            r=run(fetch=fetch,robots=lambda *_:True,sleep=lambda _:None)
        self.assertNotIn("arena_rows",called)
        self.assertFalse(r["arena_license_verified"])
        self.assertEqual(r["benchmark_candidates"],[])
    def test_all_sources_synthetic(self):
        def fetch(key,url,*_,**kw):
            if key=="arena_metadata":
                return json.dumps({"id":DATASET,"private":False,"cardData":{"license":"cc-by-4.0"}}).encode(),"application/json",url,0
            if key=="arena_rows":
                payload={"rows":[make_row(votes=30.0)],"num_rows_total":100}
                return json.dumps(payload).encode(),"application/json",url,0
            if key=="muse_news":
                return b"<h1>Introducing Muse Wonder and Muse Wonder Full</h1><p>Meta Model API</p>","text/html",url,0
            if key=="grok_models":
                return (HEADER+ROW+ROW2).encode(),"text/markdown",url,0
            self.fail("unexpected fetch")
        with contextlib.redirect_stdout(io.StringIO()):
            r=run(fetch=fetch,robots=lambda *_:True,sleep=lambda _:None)
        self.assertEqual(len(r["benchmark_candidates"]),2)
        self.assertEqual(len(r["documents"]["grok_models"]),2)
        self.assertEqual(len(r["documents"]["muse_news"]["models"]),2)
        self.assertEqual(r["inference_api_calls"],0)
if __name__=="__main__":
    unittest.main()
