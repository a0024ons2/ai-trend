import unittest
from datetime import datetime, timedelta, timezone
from pipeline.collectors.news.collect import canonical, dedupe, parse, MAX_RECORDS, rank_candidates, signals
from pipeline.collectors.news.summarize import select, classify, validate, MAX_CALLS
from copy import deepcopy

NOW=datetime(2026,12,23,12,tzinfo=timezone.utc)

def record(i, age=1, importance="medium", relevant=True, category="gpt"):
    return {"id":f"n{i}", "category":category, "source":"fixture", "url":f"https://example.com/{i}", "title":f"Unique announcement {i}", "excerpt":"fixture", "published_at":(NOW-timedelta(hours=age)).isoformat(), "importance":importance, "relevant":relevant, "summary_ja":"新機能です。"}

class TestSelection(unittest.TestCase):
    def test_canonical(self):
        self.assertEqual(canonical("https://EXAMPLE.com/a/?utm_source=a&edition=2#f"),"https://example.com/a?edition=2")
    def test_url_dedupe(self):
        a,b=record(1),record(2)
        b["url"]=a["url"]+"?utm_campaign=x"
        self.assertEqual(dedupe([a,b]),[a])
    def test_title_dedupe(self):
        a,b=record(1),record(2)
        b["title"]="  UNIQUE announcement 1 "
        self.assertEqual(dedupe([a,b]),[a])
    def test_distinct_queries(self):
        a,b=record(1),record(2)
        a["url"]="https://example.com/a?edition=1"
        b["url"]="https://example.com/a?edition=2"
        self.assertEqual(len(dedupe([a,b])),2)
    def test_rss_dates(self):
        raw=b'<rss><channel><item><title>New</title><link>https://example.com/new</link><pubDate>Wed, 23 Dec 2026 11:00:00 GMT</pubDate></item><item><title>Unknown</title><link>https://example.com/unknown</link></item><item><title>Old</title><link>https://example.com/old</link><pubDate>Wed, 16 Dec 2026 12:00:00 GMT</pubDate></item><item><title>Wrong host</title><link>https://elsewhere.com/</link></item></channel></rss>'
        found,undated,invalid=parse(raw,"gpt",{"example.com"},NOW)
        self.assertEqual((len(found),undated,invalid),(1,1,1))
    def test_atom_published_only(self):
        raw=b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>New</title><link href="https://example.com/a"/><published>2026-12-23T11:00:00Z</published></entry><entry><title>Updated</title><link href="https://example.com/b"/><updated>2026-12-23T11:00:00Z</updated></entry></feed>'
        self.assertEqual(len(parse(raw,"gpt",{"example.com"},NOW)[0]),1)
    def test_xml_entity_rejected(self):
        with self.assertRaises(ValueError):
            parse(b'<!DOCTYPE rss [<!ENTITY x "no">]><rss/>',"gpt",{"example.com"},NOW)
    def test_limits(self):
        out=select([record(i) for i in range(14)],NOW)
        self.assertEqual((len(out["daily"]),len(out["weekly"])),(10,5))
    def test_time_windows(self):
        out=select([record(1,0),record(2,24),record(3,168),record(4,-1),record(5,167)],NOW)
        self.assertEqual([r["id"] for r in out["daily"]],["n1"])
        self.assertEqual([r["id"] for r in out["weekly"]],["n1","n2","n5"])
    def test_priority_then_recency(self):
        out=select([record(1,1),record(2,10,"high"),record(3,2,"high")],NOW)
        self.assertEqual([r["id"] for r in out["daily"]],["n3","n2","n1"])
    def test_no_padding(self):
        out=select([record(1,1,"low"),record(2,1,"medium",False)],NOW)
        self.assertEqual(out,{"daily":[],"weekly":[],"widget":{}})
    def test_widget_independent(self):
        data=[record(i,1,"high") for i in range(11)]+[record(12,2,"medium",category="llm_oss")]
        out=select(data,NOW)
        self.assertNotIn("n12",[r["id"] for r in out["daily"]])
        self.assertEqual(out["widget"]["llm_oss"]["id"],"n12")
    def test_max_calls(self):
        batches=[]
        def mock(rows,key):
            batches.append(len(rows))
            return rows
        output,calls=classify([record(i) for i in range(MAX_RECORDS)],"mock",mock)
        self.assertEqual((len(output),calls),(MAX_RECORDS,MAX_CALLS))
        self.assertEqual(batches,[4,4,4,4,4,4,4,2])
    def test_zero_calls(self):
        self.assertEqual(classify([],None,lambda *args:self.fail("API called")),([],0))
    def test_over_limit(self):
        with self.assertRaises(ValueError):
            classify([record(i) for i in range(MAX_RECORDS+1)],None,lambda *args:self.fail("API called"))
    def test_json_validation(self):
        src=record(1)
        src["signals"]=signals(src)
        item={"id":"n1","decision":"include","kind":"feature","summary_ja":"更新です。"}
        self.assertEqual(validate({"items":[item]},[src])[0]["source"],"fixture")
        for field,value in [("id","bad"),("summary_ja","English"),("kind","x"),("decision","true")]:
            bad=deepcopy(item); bad[field]=value
            with self.assertRaises(ValueError):
                validate({"items":[bad]},[src])

def headline(i, title, category, source, excerpt="", age=1):
    r=record(i,age=age,category=category)
    r.update(title=title,source=source,excerpt=excerpt)
    r["signals"]=signals(r)
    return r

def judge(r,decision,kind):
    return validate({"items":[{"id":r["id"],"decision":decision,"kind":kind,"summary_ja":"公開情報を確認。"}]},[r])[0]

class QualityRegression(unittest.TestCase):
    def test_muse_network_protected(self):
        r=headline(1,"Muse Network: Connect your Muses and get more done together","llm_oss","meta")
        self.assertTrue(r["signals"]["protected"])
        out=judge(r,"exclude","general")
        self.assertEqual((out["decision"],out["review_reason"]),("review","protected_candidate"))
        self.assertFalse(out["relevant"])
    def test_official_new_gpt_unknown_model_not_silently_excluded(self):
        r=headline(1,"ChatGPT financial services updates","gpt","openai","A new model is announced.")
        self.assertEqual(judge(r,"exclude","general")["decision"],"review")
    def test_claude_title_only_improvement(self):
        r=headline(1,"Better time estimates","claude","claude_changelog")
        self.assertTrue(r["signals"]["protected"])
        out=judge(r,"include","improvement")
        self.assertEqual((out["decision"],out["importance"],out["evidence"]),("include","medium","title_only"))
    def test_claude_projects(self):
        r=headline(1,"Projects can message each other","claude","claude_changelog")
        self.assertEqual(judge(r,"exclude","general")["decision"],"review")
    def test_safety_evaluation(self):
        r=headline(1,"OpenAI safety cases update","gpt","openai","New safety evaluation methodology.")
        self.assertEqual(judge(r,"include","safety")["importance"],"medium")
        self.assertEqual(judge(r,"exclude","general")["decision"],"review")
    def test_generic_github(self):
        r=headline(1,"Secret scanning adds a detector for Confluent","copilot","github_changelog")
        self.assertFalse(r["signals"]["protected"])
        self.assertEqual(judge(r,"exclude","general")["decision"],"exclude")
    def test_priority_over_newer_unrelated(self):
        r=headline(1,"GitHub Copilot introduces a new feature","copilot","github_changelog",age=20)
        others=[headline(i,"Email notification fixes "+str(i),"copilot","github_changelog",age=i) for i in range(2,9)]
        self.assertIn("n1",[x["id"] for x in rank_candidates(others+[r])])
        self.assertEqual(len(rank_candidates(others+[r])),5)
    def test_ambiguous_reserve(self):
        dedicated=[headline(i,"Gemini "+str(i),"gemini","google",age=i) for i in range(1,7)]
        uncertain=headline(9,"An unexpected development","gemini","google",age=10)
        self.assertIn("n9",[r["id"] for r in rank_candidates(dedicated+[uncertain])])
    def test_uncertain_is_review(self):
        r=headline(1,"Upcoming changes","gpt","openai")
        self.assertEqual(judge(r,"exclude","uncertain")["decision"],"review")
    def test_kind_determines_importance(self):
        r=headline(1,"GPT introduces a new model","gpt","openai","An official new model release.")
        self.assertEqual(judge(r,"include","new_model")["importance"],"high")
        self.assertEqual(judge(r,"include","feature")["importance"],"medium")
    def test_hold_title_only_high(self):
        r=headline(1,"Introducing GPT 7","gpt","openai")
        self.assertEqual(judge(r,"include","new_model")["review_reason"],"title_only_high")
    def test_inconsistent_kind(self):
        r=headline(1,"Product new feature","gpt","openai")
        self.assertEqual(judge(r,"exclude","feature")["decision"],"review")
    def test_use_case_not_padded(self):
        r=headline(1,"GM uses Gemini","gemini","google","A customer example.")
        out=judge(r,"include","use_case")
        self.assertEqual(out["importance"],"low")
        self.assertEqual(select([out],NOW)["daily"],[])
    def test_review_not_published(self):
        r=headline(1,"Muse Network connects services","llm_oss","meta")
        self.assertEqual(select([judge(r,"review","uncertain")],NOW)["daily"],[])
    def test_protected_use_case_held(self):
        r=headline(1,"Muse Network connects Muses","llm_oss","meta","A new capability.")
        self.assertEqual(judge(r,"include","use_case")["decision"],"review")

if __name__=="__main__":
    unittest.main()
