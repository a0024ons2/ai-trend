import unittest
from datetime import date
from pipeline.collectors.benchmarks.benchmark import model_candidates,verified_license,rows_url,parse_rows,groups,DATASET
from pipeline.collectors.benchmarks.collect import validate_url,FetchBlocked

TODAY=date(2026,12,23)
def make_row(name="model-a",org="lab-a",category="overall",published="2026-12-22",rating=1000,lower=980,upper=1020,votes=30):
    return {"row":{"model_name":name,"organization":org,"category":category,
                   "leaderboard_publish_date":published,"rating":rating,"rating_lower":lower,"rating_upper":upper,"vote_count":votes}}
def parse(rows,config="text",total=None):
    return parse_rows({"rows":rows,"num_rows_total":len(rows) if total is None else total},config,TODAY)
class BenchmarkTest(unittest.TestCase):
    def test_openai_catalog_not_other(self):
        text="# All models\n## Flagship models\n- [Model A](/api/docs/models/gpt-a.md): Test\n## Other\n- [Model B](/api/docs/models/gpt-b.md): Test"
        r,_=model_candidates("openai",text)
        self.assertEqual([i["model_id"] for i in r],["gpt-a"])
        self.assertIsNone(r[0]["release_date"])
    def test_claude_api_id_only(self):
        r,_=model_candidates("claude","| Claude API ID | `claude-a` |\n| Claude API alias | `claude-b` |")
        self.assertEqual([i["model_id"] for i in r],["claude-a"])
    def test_gemini_code(self):
        r,_=model_candidates("gemini","* *Model code* `gemini-a`\n* *Model code* `gemini-a`")
        self.assertEqual(len(r),1)
    def test_approved_license(self):
        self.assertTrue(verified_license({"id":DATASET,"private":False,"gated":False,"cardData":{"license":"cc-by-4.0"},"tags":["license:cc-by-4.0"]}))
    def test_license_conflict(self):
        self.assertFalse(verified_license({"id":DATASET,"private":False,"cardData":{"license":"cc-by-4.0"},"tags":["license:other"]}))
    def test_missing_license(self):
        self.assertFalse(verified_license({"id":DATASET,"private":False}))
    def test_private_or_gated(self):
        self.assertFalse(verified_license({"id":DATASET,"private":True,"tags":["license:cc-by-4.0"]}))
        self.assertFalse(verified_license({"id":DATASET,"private":False,"gated":"manual","tags":["license:cc-by-4.0"]}))
    def test_fixed_query(self):
        self.assertEqual(validate_url("arena_rows",rows_url("text")),rows_url("text"))
        with self.assertRaises(FetchBlocked):
            validate_url("arena_rows",rows_url("text").replace("length=100","length=10000"))
    def test_valid_row(self):
        rows,stats=parse([make_row()])
        self.assertEqual((rows[0]["unit"],rows[0]["data_license"],rows[0]["measurement_date"]),("rating_points","CC-BY-4.0",None))
        self.assertTrue(stats["complete"])
    def test_incomplete_sample(self):
        _,stats=parse([make_row()],total=200)
        self.assertFalse(stats["complete"])
    def test_unknown_total(self):
        _,stats=parse_rows({"rows":[make_row()]},"text",TODAY)
        self.assertFalse(stats["complete"])
    def test_bad_date(self):
        r,s=parse([make_row(published="2027-01-01")])
        self.assertEqual((len(r),s["invalid"]),(0,1))
    def test_wrong_ci(self):
        self.assertEqual(parse([make_row(lower=1100)])[1]["invalid"],1)
    def test_nan(self):
        self.assertEqual(parse([make_row(rating=float("nan"))])[1]["invalid"],1)
    def test_bool_rating(self):
        self.assertEqual(parse([make_row(rating=True)])[1]["invalid"],1)
    def test_missing_vote(self):
        self.assertEqual(parse([make_row(votes=None)])[1]["invalid"],1)
    def test_duplicate(self):
        r,s=parse([make_row(),make_row()])
        self.assertEqual((len(r),s["invalid"]),(1,1))
    def test_no_mixed_dates(self):
        r,_=parse([make_row(),make_row("model-b",published="2026-12-21")])
        self.assertEqual(len(groups(r)),2)
    def test_no_mixed_categories(self):
        r,_=parse([make_row(),make_row("model-b",category="coding")])
        self.assertEqual(len(groups(r)),2)
    def test_no_mixed_subsets(self):
        a,_=parse([make_row()])
        b,_=parse([make_row("model-b")],"webdev")
        self.assertEqual(len(groups(a+b)),2)
    def test_same_group(self):
        r,_=parse([make_row(),make_row("model-b")])
        g=groups(r)
        self.assertEqual((len(g),len(next(iter(g.values())))),(1,2))
    def test_metric_no_mixing(self):
        r,_=parse([make_row(),make_row("model-b")])
        r[1]["metric"]="different_metric"
        self.assertEqual(len(groups(r)),2)
    def test_no_ips_substitution(self):
        row=make_row()
        row["row"]["score"]=row["row"].pop("rating")
        self.assertEqual(parse([row])[1]["invalid"],1)
if __name__=="__main__":
    unittest.main()
