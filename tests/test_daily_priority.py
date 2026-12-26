import unittest
from datetime import datetime, timedelta, timezone
from pipeline.collectors.news.collect import rank_candidates, in_daily
from pipeline.enrich import news_plan, daily_coverage, CATEGORIES
from pipeline.configuration import LIMITS

NOW=datetime(2026,12,26,1,tzinfo=timezone.utc)

def record(i, age, category="gpt", tier=2):
    return {"id":f"n{i}","published_at":(NOW-timedelta(hours=age)).isoformat(),
            "category":category,"source":"openai" if category=="gpt" else "google",
            "title":"ChatGPT announces a new model" if tier==3 else "ChatGPT",
            "excerpt":"Release information","signals":{"tier":tier}}

class DailyPriorityTest(unittest.TestCase):
    def test_window(self):
        self.assertTrue(in_daily(record(1,0),NOW))
        self.assertTrue(in_daily(record(1,23.99),NOW))
        self.assertFalse(in_daily(record(1,24),NOW))
        self.assertFalse(in_daily(record(1,-1),NOW))

    def test_recent_before_older_high_at_source(self):
        old=[record(i,25+i,tier=3) for i in range(1,7)]
        recent=record(7,3)
        result=rank_candidates(old+[recent],as_of=NOW)
        self.assertEqual(len(result),5)
        self.assertEqual(result[0]["id"],"n7")

    def test_old_uncertain_cannot_replace_daily(self):
        recent=[record(i,i) for i in range(1,6)]
        older=dict(record(9,30),title="Unexpected event",excerpt="")
        self.assertNotIn("n9",[r["id"] for r in rank_candidates(recent+[older],as_of=NOW)])

    def test_all_daily_before_weekly_global(self):
        old=[record(i,30+i,CATEGORIES[i%5],3) for i in range(1,23)]
        recent=[record(i,3,"copilot",2) for i in range(23,26)]
        chosen=[r for b in news_plan(old+recent,NOW) for r in b]
        self.assertEqual(len(chosen),LIMITS["news_candidates_for_ai"])
        self.assertEqual({r["id"] for r in chosen[:3]},{"n23","n24","n25"})
        self.assertEqual(set(r["category"] for r in chosen),set(CATEGORIES))

    def test_daily_category_fairness_and_budget(self):
        records=[record(i,i%20,CATEGORIES[i%5]) for i in range(1,31)]
        chosen=[r for b in news_plan(records,NOW) for r in b]
        self.assertEqual(len(chosen),20)
        self.assertEqual(len({r["category"] for r in chosen[:5]}),5)

    def test_daily_diagnostics(self):
        rows=[record(1,1),record(2,2),record(3,3),record(4,4),record(5,25)]
        reviewed=[dict(rows[0],decision="include"),dict(rows[1],decision="review"),
                  dict(rows[2],decision="exclude"),dict(rows[4],decision="include")]
        result=daily_coverage(rows,reviewed,NOW)["gpt"]
        self.assertEqual(result,{"input":4,"processed":3,"unprocessed":1,"include":1,"exclude":1,"review":1})
