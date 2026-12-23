import unittest
from pipeline.collectors.api.extract import openai_prices,claude_prices,gemini_prices,condition_signals,inspect,amount
from pipeline.collectors.api.collect import SOURCES,validate_url,FetchBlocked

OAI="""# Pricing
Prices per 1M tokens.
### Standard pricing data
| Model | Short context input | Short context output | Short context cached input | Long context input | Long context output |
| --- | --- | --- | --- | --- | --- |
| gpt-6.2-sol | $2.03 | $9.99 | $0.12 | $4.03 | $15.01 |
### Fast pricing data
| Model | Short context input | Short context output | Short context cached input | Long context input | Long context output |
| --- | --- | --- | --- | --- | --- |
| gpt-6.2-sol | $99 | $99 | $99 | $99 | $99 |
"""
CLAUDE="""All prices are in USD.
## Model pricing
| Model | Base input tokens | 5m cache writes | Cache hits and refreshes | Output tokens |
| :--- | :--- | :--- | :--- | :--- |
| Claude Opus 5.6 | $3.33 / MTok | $4 / MTok | $0.2 / MTok<sup>1</sup> | $9.99 / MTok |
"""
GEMINI="""## Gemini 3.5 Flash-Lite {#gemini-3.5-flash-lite}
Standard
<table><thead><tr><th>Feature</th><th>Free Tier</th><th>Paid Tier, per 1M tokens in USD</th></tr></thead>
<tbody><tr><th>Input price</th><th>Free of charge</th><th>$0.31 (text / image / video / audio)</th></tr>
<tr><td>Output price (including thinking tokens)</td><td>Free of charge</td><td>$2.51</td></tr>
<tr><td>Context caching price</td><td>Not available</td><td>$0.03</td></tr></tbody></table>
Batch
<table><tr><th>Feature</th><th>Free Tier</th><th>Paid Tier, per 1M tokens in USD</th></tr>
<tr><td>Input price</td><td>Not available</td><td>$0.15</td></tr></table>
"""
class APITest(unittest.TestCase):
    def test_openai_standard(self):
        rows=openai_prices(OAI)
        self.assertEqual(len(rows),5)
        self.assertNotIn("99",[r["amount"] for r in rows])
        self.assertTrue(all(r["service_tier"]=="standard" for r in rows))
    def test_openai_context(self):
        rows=openai_prices(OAI)
        self.assertEqual([r["amount"] for r in rows if r["metric"]=="input"],["2.03","4.03"])
    def test_openai_units_required(self):
        self.assertEqual(openai_prices(OAI.replace("Prices per 1M tokens.","Prices per 1000 tokens.")),[])
    def test_openai_currency_unknown(self):
        self.assertEqual(openai_prices(OAI)[0]["currency"],"dollar_unspecified")
    def test_openai_model_selection(self):
        self.assertEqual(openai_prices(OAI.replace("gpt-6.2-sol","other")),[])
    def test_claude_base_table(self):
        rows=claude_prices(CLAUDE)
        self.assertEqual([(r["metric"],r["amount"]) for r in rows],[("input","3.33"),("output","9.99")])
        self.assertTrue(all(r["currency"]=="USD" for r in rows))
    def test_claude_mtok_required(self):
        self.assertEqual(claude_prices(CLAUDE.replace("/ MTok","/ 1000 tokens")),[])
    def test_claude_cached_footnote_held(self):
        self.assertNotIn("cached_input",[r["metric"] for r in claude_prices(CLAUDE)])
    def test_gemini_paid_and_free(self):
        rows=gemini_prices(GEMINI)
        self.assertEqual(len(rows),4)
        self.assertEqual([r["amount"] for r in rows if "amount" in r],["0.31","2.51"])
        self.assertTrue(all(r["account_quota"]=="unverified" for r in rows if "free_state" in r))
    def test_gemini_thinking(self):
        self.assertEqual([r["qualifier"] for r in gemini_prices(GEMINI) if r.get("metric")=="output" and "amount" in r],["thinking_tokens_included"])
    def test_gemini_free_unavailable(self):
        self.assertIn("not_available",[r.get("free_state") for r in gemini_prices(GEMINI.replace("Free of charge","Not available"))])
    def test_gemini_ambiguous_paid(self):
        rows=gemini_prices(GEMINI.replace("$2.51","$2.51 below threshold / $5.01 above threshold"))
        self.assertFalse(any(r.get("metric")=="output" and "amount" in r for r in rows))
    def test_gemini_unit_required(self):
        self.assertEqual(gemini_prices(GEMINI.replace("per 1M tokens","per 1000 tokens")),[])
    def test_no_implicit_zero(self):
        self.assertIsNone(amount("Free of charge"))
        self.assertIsNone(amount("-"))
    def test_conditions_do_not_infer_quota(self):
        r=condition_signals(["Free tier example: 20 requests per minute (RPM) per project."])
        self.assertEqual({x["kind"] for x in r},{"free_tier","rpm","account_specific"})
        self.assertTrue(all("amount" not in x for x in r))
    def test_microsoft_license(self):
        self.assertIn("license_required",[r["kind"] for r in condition_signals(["A Microsoft 365 Copilot license is required."])])
    def test_github_retired_separate(self):
        self.assertIn("retired_service",[r["kind"] for r in condition_signals(["GitHub Models has been retired."])])
    def test_html_not_table_guessed(self):
        src=SOURCES[0]
        r=inspect(b"<p>Input $10 output $30</p>","text/html",src,src[3],0)
        self.assertEqual(r["coverage"],"price_unverified")
        self.assertEqual(r["price_candidates"],[])
    def test_markdown_candidate(self):
        src=SOURCES[0]
        r=inspect(OAI.encode(),"text/markdown",src,src[3],0)
        self.assertEqual(r["coverage"],"price_candidates")
        self.assertEqual(r["account_quota"],"unverified")
    def test_safe_source_path(self):
        with self.assertRaises(FetchBlocked):
            validate_url("gemini_pricing","https://aistudio.google.com/api-keys")
    def test_source_no_personal_account(self):
        self.assertTrue(all("api-keys" not in s[3] for s in SOURCES))
if __name__=="__main__":
    unittest.main()
