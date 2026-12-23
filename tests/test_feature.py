import unittest
from pipeline.collectors.features.collect import evidence_candidates,sample,parse_html,validate_url,FetchBlocked,FIELDS
from pipeline.collectors.features.summarize import validate,classify,SERVICES,MAX_CALLS,MAX_PER_SERVICE

def rows(blocks,service="chatgpt",source="chatgpt_limits"):
    return evidence_candidates(blocks,source,service)
def chosen(blocks,service="chatgpt",source="chatgpt_limits"):
    return sample(rows(blocks,service,source))
def payload(r,state="mention",summary="機能の記載があります。"):
    return {"items":[{"id":r["id"],"state":state,"summary_ja":summary}]}

class FeatureTest(unittest.TestCase):
    def test_shared_limit_candidate(self):
        r=rows(["ChatGPT Plus and Codex share a usage allowance."])
        self.assertTrue(any(x["field"]=="limits" for x in r))
    def test_plan_not_assigned(self):
        r=rows(["ChatGPT Plus and ChatGPT Pro have different limits."])
        self.assertTrue(all(x["scope"]=="unverified" for x in r))
        self.assertEqual(r[0]["mentioned_plans"],["ChatGPT Plus","ChatGPT Pro"])
    def test_no_inference_across_cells(self):
        r=rows(["ChatGPT Plus","Access to code review is limited."])
        self.assertTrue(r)
        self.assertTrue(all(not x["mentioned_plans"] for x in r))
    def test_numbers_context(self):
        r=rows(["Usage limit resets every 5 hours; up to 40 messages."])
        self.assertEqual(r[-1]["numeric_mentions"],["5 hours","40 messages"])
    def test_model_version_not_limit(self):
        r=rows(["GPT-6.3 supports search with higher usage limits."])
        self.assertTrue(all(not x["numeric_mentions"] for x in r))
    def test_money_not_limit(self):
        r=rows(["The usage allowance costs $20 per month."])
        self.assertTrue(all(not x["numeric_mentions"] for x in r))
    def test_qualifier_retained(self):
        r=rows(["Unlimited text chats subject to abuse safeguards."])
        self.assertTrue(any(x["qualified"] for x in r))
    def test_no_title_only(self):
        self.assertEqual(rows(["Projects","Deep research"]),[])
    def test_clipped(self):
        r=rows(["Access to chat is limited. "+"word "*100])
        self.assertTrue(r[0]["clipped"])
        self.assertLessEqual(len(r[0]["excerpt"]),320)
    def test_sample_limit(self):
        r=rows(["Access to chat, projects, code review, image generation, connectors and usage limits."]*30)
        self.assertLessEqual(len(sample(r)),7)
    def test_numeric_and_variable_sample(self):
        r=chosen(["Usage limits vary by model.","Usage limits reset every 5 hours."])
        self.assertEqual(len([x for x in r if x["field"]=="limits"]),2)
    def test_media(self):
        self.assertTrue(any(r["field"]=="media" for r in rows(["You can generate images and video."])))
    def test_japanese(self):
        self.assertTrue(any(r["field"]=="limits" for r in rows(["利用上限は毎日リセットされます。"])))
    def test_hidden_script(self):
        self.assertEqual(parse_html(b'<script>Unlimited chats</script><p>Visible text.</p>'),["Visible text."])
    def test_safe_url(self):
        with self.assertRaises(FetchBlocked):
            validate_url("chatgpt_limits","https://help.openai.com/en/articles/123-other")
    def test_valid_review(self):
        r=chosen(["ChatGPT Plus offers access to chat."])[0]
        out=validate(payload(r),[r])[0]
        self.assertEqual((out["status"],out["scope"]),("review_required","unverified"))
    def test_new_number_blocked(self):
        r=chosen(["Usage limits vary."])[0]
        out=validate(payload(r,"limited","100回の利用上限があります。"),[r])[0]
        self.assertEqual(out["state"],"unclear")
        self.assertTrue(out["numeric_guard_triggered"])
    def test_wrong_id(self):
        r=chosen(["Usage limits vary."])[0]
        data=payload(r);data["items"][0]["id"]="wrong"
        with self.assertRaises(ValueError):
            validate(data,[r])
    def test_invalid_state(self):
        r=chosen(["Usage limits vary."])[0]
        with self.assertRaises(ValueError):
            validate(payload(r,"confirmed"),[r])
    def test_call_limit(self):
        data=[{"id":str(i),"service":s,"field":"limits"} for i,s in enumerate(SERVICES)]
        _,calls=classify(data,"dummy",lambda records,key:records)
        self.assertEqual(calls,MAX_CALLS)
    def test_per_service_over_limit(self):
        data=[{"id":str(i),"service":SERVICES[0],"field":"limits"} for i in range(MAX_PER_SERVICE+1)]
        with self.assertRaises(ValueError):
            classify(data,"dummy",lambda records,key:self.fail("API called"))
    def test_no_input(self):
        self.assertEqual(classify([],None,lambda *a:self.fail("API called")),([],0))
if __name__=="__main__":
    unittest.main()
