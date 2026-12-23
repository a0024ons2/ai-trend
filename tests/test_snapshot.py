import unittest,tempfile
from pathlib import Path
from datetime import timedelta
from pipeline.snapshot import *
from tests.fixtures import *

class SnapshotTest(unittest.TestCase):
    def setUp(self):self.s=make_fixture();self.now=BASE+timedelta(days=2)
    def invalid(self,change):
        change(self.s)
        with self.assertRaises(Invalid):validate(self.s,self.now)
    def test_ok(self):self.assertEqual(validate(self.s,self.now),self.s)
    def test_counts(self):self.assertEqual((len(self.s["daily_ids"]),len(self.s["weekly_ids"]),len(self.s["widget"])),(10,5,5))
    def test_unknown_key(self):self.invalid(lambda s:s.update(extra=1))
    def test_schema_version(self):self.invalid(lambda s:s.update(schema_version=True))
    def test_duplicate_daily(self):self.invalid(lambda s:s["daily_ids"].__setitem__(0,s["daily_ids"][1]))
    def test_missing_reference(self):self.invalid(lambda s:s["weekly_ids"].__setitem__(0,"a_"+"1"*24))
    def test_wrong_widget(self):self.invalid(lambda s:s["widget"]["gpt"].update(article_id=s["widget"]["claude"]["article_id"]))
    def test_missing_category(self):self.invalid(lambda s:s["widget"].pop("gpt"))
    def test_wrong_source(self):self.invalid(lambda s:next(iter(s["articles"].values())).update(source_ids=["cmp:seed"]))
    def test_future(self):self.invalid(lambda s:s.update(generated_at=stamp(self.now+timedelta(seconds=1))))
    def test_bad_date(self):self.invalid(lambda s:s.update(window_end="2026-02-30T00:00:00Z"))
    def test_boundary_7d(self):self.invalid(lambda s:next(iter(s["articles"].values())).update(published_at=stamp(BASE-timedelta(days=7))))
    def test_boundary_24h(self):
        a=next(iter(self.s["articles"].values()))
        a["published_at"]=stamp(BASE-timedelta(hours=24))
        d,w,widget=select(self.s["articles"],BASE,{c:"complete" for c in CATEGORIES})
        self.assertNotIn(a["id"],d)
        self.assertIn(a["id"],w)
    def test_unsafe_url(self):
        for url in ("http://example.com/x","https://user@example.com/x","https://127.0.0.1/x","https://127.0.0.1:443/x","https://server.local/x","https://example.com/x#frag"):
            with self.assertRaises(Invalid):safe_url(url)
    def test_missing_fact(self):self.invalid(lambda s:s["comparison"][0]["facts"].pop("CMP-04"))
    def test_unknown_non_null(self):self.invalid(lambda s:s["comparison"][0]["facts"]["CMP-04"].update(value=3))
    def test_verified_no_source(self):self.invalid(lambda s:s["comparison"][0]["facts"]["CMP-01"].update(source_ids=[]))
    def test_verified_failed_source(self):self.invalid(lambda s:s["sources"]["cmp:seed"].update(status="failed"))
    def test_price_type(self):self.invalid(lambda s:s["comparison"][0]["plans"][0]["amount"].update(value=True))
    def test_price_currency(self):self.invalid(lambda s:s["comparison"][0]["plans"][0].update(currency=None))
    def test_duplicate_model(self):self.invalid(lambda s:s["llm_oss"].append(copy.deepcopy(s["llm_oss"][0])))
    def test_duplicate_service(self):self.invalid(lambda s:s["comparison"][0].update(service_id="claude"))
    def test_missing_measurement(self):
        b={"model":"synthetic","version":"v1","task":"test","metric":"score","value":fact(100,"verified",["bench:seed"],stamp(BASE)),"unit":"points","dataset":"synthetic","evaluation_conditions":"same","measurement_date":None,"publication_date":"2026-12-23","data_license":"CC-BY-4.0","attribution":"synthetic"}
        self.invalid(lambda s:s["comparison"][0]["benchmarks"].append(b))
    def test_size(self):
        with self.assertRaises(Invalid):encode({"x":"x"*MAX_BYTES})
    def test_nonfinite(self):
        with self.assertRaises(Invalid):encode({"x":float("nan")})
    def test_no_initial_mode(self):
        with self.assertRaises(Invalid):merge(None,self.s,now=self.now)
    def test_seed_requires_review(self):
        with self.assertRaises(Invalid):merge(None,self.s,initial=True,now=self.now)
    def test_seed_unverified(self):
        self.s["comparison"][0]["facts"]["CMP-01"]=fact()
        with self.assertRaises(Invalid):merge(None,self.s,initial=True,reviewed=True,now=self.now)
    def test_partial(self):
        n=partial_fixture(BASE+timedelta(days=1))
        r,mode=merge(self.s,n,now=self.now)
        self.assertEqual(mode,"partial_update")
        old=self.s["comparison"][0]["facts"]["CMP-01"]
        fresh=r["comparison"][0]["facts"]["CMP-01"]
        self.assertEqual((fresh["value"],fresh["checked_at"],fresh["status"]),(old["value"],old["checked_at"],"stale"))
        self.assertEqual(r["sources"]["cmp:seed"]["last_success_at"],stamp(BASE))
        self.assertEqual(r["comparison"][0]["plans"][0]["amount"]["status"],"stale")
    def test_unreviewed_new_value(self):
        n=make_fixture(BASE+timedelta(days=1))
        n["comparison"][0]["facts"]["CMP-01"]["value"]="未確認候補"
        r,_=merge(self.s,n,now=self.now)
        self.assertEqual(r["comparison"][0]["facts"]["CMP-01"]["value"],"合成基準値")
        self.assertEqual(r["comparison"][0]["facts"]["CMP-01"]["status"],"needs_review")
    def test_verified_update(self):
        n=make_fixture(BASE+timedelta(days=1))
        n["comparison"][0]["facts"]["CMP-01"]["value"]="レビュー済み合成更新"
        r,_=merge(self.s,n,reviewed=True,now=self.now)
        self.assertEqual(r["comparison"][0]["facts"]["CMP-01"]["value"],"レビュー済み合成更新")
    def test_non_newer(self):
        with self.assertRaises(Invalid):merge(self.s,self.s,now=self.now)
    def test_all_failure(self):
        n=partial_fixture(BASE+timedelta(days=1));n["status"]="failed"
        r,mode=merge(self.s,n,now=self.now)
        self.assertEqual(mode,"retain_previous");self.assertEqual(encode(r),encode(self.s))
    def test_atomic_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"snapshot.json";write_atomic(p,self.s,self.now);old=p.read_bytes()
            self.s["daily_ids"]=["a_"+"f"*24]
            with self.assertRaises(Invalid):write_atomic(p,self.s,self.now)
            self.assertEqual(p.read_bytes(),old)
    def test_missing_news_not_no_update(self):
        self.s["sources"]["news:gpt"]["status"]="failed"
        with self.assertRaises(Invalid):validate(self.s,self.now)
    def test_zero_news(self):
        self.s["articles"]={};self.s["daily_ids"]=[];self.s["weekly_ids"]=[]
        self.s["widget"]={c:{"article_id":None,"status":"no_update"} for c in CATEGORIES}
        self.assertEqual(validate(self.s,self.now),self.s)
if __name__=="__main__":unittest.main()
