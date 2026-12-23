import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from pipeline import enrich
from pipeline.enrich import Budget,StopAPI,news_plan,feature_plan,numeric_news_guard,process,CATEGORIES,SERVICES

def n(i,cat):
    return {"id":"n"+str(i),"category":cat,"signals":{"tier":2},"published_at":"2026-12-22T12:00:00+00:00","title":"Example 4","excerpt":"release","source":"source"}
def f(i,svc):
    return {"id":"e"+str(i),"service":svc}
def bundle(news,features):
    return {"publishable":False,"integration_schema_version":1,"sections":{
        "news":{"status":"collected","data":{"records":news,"as_of":"2026-12-23T00:00:00+00:00"}},
        "features":{"status":"collected","data":{"records":features}}}}
def fake_request(module,records,key,budget,kind):
    budget.reserve(100,clock=lambda:0,sleep=lambda _:None)
    if kind=="news":
        return [dict(r,summary_ja="更新を発表",decision="include",importance="high",relevant=True) for r in records]
    return [dict(r,summary_ja="機能の記載あり",status="review_required") for r in records]
def fake_select(rows,_):
    return {"daily":rows[:10],"weekly":rows[:5],"widget":{r["category"]:r for r in rows}}
class EnrichTest(unittest.TestCase):
    def test_budget(self):
        b=Budget()
        for _ in range(8): b.reserve(100,clock=lambda:0,sleep=lambda _:None)
        with self.assertRaises(StopAPI): b.reserve(100)
        self.assertEqual(b.calls,8)
    def test_bytes(self):
        b=Budget();b.reserve(29999)
        with self.assertRaises(StopAPI): b.reserve(2)
        self.assertEqual(b.calls,1)
    def test_spacing(self):
        b=Budget();s=[]
        b.reserve(1,clock=lambda:0,sleep=s.append)
        b.reserve(1,clock=lambda:1,sleep=s.append)
        self.assertEqual(s,[4.0])
    def test_news_plan(self):
        rows=[n(i+1,CATEGORIES[i%5]) for i in range(30)]
        batches=news_plan(rows)
        self.assertEqual([len(b) for b in batches],[4]*5)
        self.assertEqual(set(r["category"] for r in batches[0]+batches[1]),set(CATEGORIES))
    def test_features_bounded(self):
        rows=[f(i+1,SERVICES[i%5]) for i in range(35)]
        batches=feature_plan(rows,date(2026,12,23))
        self.assertEqual([len(b) for b in batches],[4]*5)
        self.assertEqual(len({b[0]["service"] for b in batches}),5)
    def test_guard(self):
        r=n(1,"gpt")
        out=numeric_news_guard([{"id":"n1","summary_ja":"5を発表","decision":"include"}],[r])
        self.assertEqual(out[0]["decision"],"review")
    def test_guard_valid(self):
        r=n(1,"gpt")
        out=numeric_news_guard([{"id":"n1","summary_ja":"4を発表","decision":"include"}],[r])
        self.assertEqual(out[0]["decision"],"include")
    @patch("pipeline.enrich.load_pinned",return_value=SimpleNamespace(select=fake_select))
    def test_coverage(self,_):
        news=[n(i+1,CATEGORIES[i%5]) for i in range(25)]
        features=[f(i+1,SERVICES[i%5]) for i in range(30)]
        out=process(bundle(news,features),Path("."),"synth-key",requester=fake_request,clock_date=date(2026,12,23))
        self.assertEqual(out["attempted_api_calls"],8)
        self.assertEqual(out["coverage"]["news"]["processed"],20)
        self.assertEqual(out["coverage"]["features"]["processed"],12)
        self.assertEqual(len(out["selection"]["daily_ids"]),10)
        self.assertEqual(len(out["selection"]["weekly_ids"]),5)
        self.assertFalse(out["publishable"])
    @patch("pipeline.enrich.load_pinned",return_value=SimpleNamespace(select=fake_select))
    def test_failure_preserves(self,_):
        def stop(module,records,key,budget,kind):
            if budget.calls:
                budget.reserve(100,clock=lambda:0,sleep=lambda _:None)
                budget.stopped="http_429";raise StopAPI("http_429")
            return fake_request(module,records,key,budget,kind)
        out=process(bundle([n(i+1,"gpt") for i in range(8)],[f(1,"claude")]),Path("."),"synth-key",requester=stop)
        self.assertEqual(out["attempted_api_calls"],2)
        self.assertEqual(out["coverage"]["news"]["processed"],4)
        self.assertEqual(out["coverage"]["features"]["processed"],0)
    @patch("pipeline.enrich.load_pinned",return_value=SimpleNamespace(select=fake_select))
    def test_no_secret(self,_):
        out=process(bundle([n(1,"gpt")],[]),Path("."),None,requester=lambda *_:self.fail("called"))
        self.assertEqual(out["attempted_api_calls"],0)
    def test_bad_input(self):
        with self.assertRaises(ValueError): process({"publishable":True},Path("."),None)
    def test_model_constant(self):
        self.assertEqual(enrich.MODEL,"gemini-3.5-flash-lite")
        self.assertEqual(enrich.MAX_CALLS*enrich.MAX_OUTPUT,8000)
if __name__=="__main__":
    unittest.main()
