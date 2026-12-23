import unittest
from pipeline.collectors.prices.compare import parse_html, candidates, inspect, SOURCES, validate_url, fetch_chain, FetchBlocked, condition_candidates, help_candidates
from urllib.error import HTTPError

class CompareTest(unittest.TestCase):
    def rows(self, blocks, aliases=("Free","Plus","Pro")):
        return candidates(blocks,aliases)[0]
    def test_explicit_monthly_usd(self):
        r=self.rows(["Plus","$20 USD","/ month"])[0]
        self.assertEqual((r["amount"],r["currency"],r["period"],r["status"]),("20","USD","month","review_required"))
    def test_japanese_currency(self):
        r=self.rows(["Google AI Pro","￥2,900 JPY / 月"],("Google AI Pro",))[0]
        self.assertEqual((r["amount"],r["currency"]),("2900","JPY"))
    def test_yen_unspecified(self):
        self.assertEqual(self.rows(["Plus","¥2,900 / 月"])[0]["currency"],"yen_unspecified")
    def test_dollar_unspecified(self):
        self.assertEqual(self.rows(["Plus","$20 per month"])[0]["currency"],"dollar_unspecified")
    def test_explicit_free(self):
        self.assertEqual(self.rows(["Free","$0 USD / month"])[0]["amount"],"0")
    def test_no_inferred_free(self):
        self.assertEqual(self.rows(["Free","Try now"]),[])
    def test_no_period(self):
        self.assertEqual(self.rows(["Plus","$20 USD"]),[])
    def test_no_annual_conversion(self):
        self.assertEqual(self.rows(["Plus","$200 USD per year"]),[])
    def test_annual_billing(self):
        self.assertEqual(self.rows(["Plus","$20 USD per month billed annually"]),[])
    def test_promotional_price(self):
        self.assertEqual(self.rows(["Plus","First month","$5 USD per month"]),[])
    def test_two_prices_in_block(self):
        self.assertEqual(self.rows(["Plus","$10 USD / month or $20 USD / month"]),[])
    def test_plan_boundary(self):
        r=self.rows(["Free","Plus","$20 USD per month"])
        self.assertEqual([x["plan"] for x in r],["Plus"])
    def test_scope(self):
        self.assertEqual(self.rows(["Pro","$10 USD per user per month"])[0]["billing_scope"],"per_user")
    def test_general_text_not_plan(self):
        self.assertEqual(self.rows(["Upgrade to Plus to get more","$20 USD / month"]),[])
    def test_hidden_content(self):
        html=b'<main><h2>Plus</h2><script>999 USD/month</script><div hidden><div>$100 USD / month</div></div><p><span>$20</span> <span>USD / month</span></p></main>'
        blocks=parse_html(html)
        self.assertNotIn("999 USD/month",blocks)
        self.assertEqual(self.rows(blocks)[0]["amount"],"20")
    def test_currency_conflict(self):
        self.assertEqual(self.rows(["Plus","¥20 USD / month"]),[])
    def test_hash_no_raw_evidence(self):
        r=inspect(b'<h2>Plus</h2><p>$20 USD / month</p>',SOURCES[0])
        self.assertEqual(len(r["visible_sha256"]),64)
        self.assertEqual(len(r["candidates"][0]["evidence_hash"]),64)
        self.assertNotIn("text",r["candidates"][0])
    def test_api_no_consumer_extraction(self):
        r=inspect(b'<h2>Plus</h2><p>$20 USD / month</p>',SOURCES[-1])
        self.assertEqual(r["coverage"],"api_extraction_deferred")
        self.assertEqual(r["candidates"],[])
    def test_ambiguous_plan(self):
        rows=self.rows(["Plus","$20 USD per month","Other information","More information","Plus","$25 USD per month"])
        self.assertEqual(len(rows),2)
        self.assertTrue(all(r["status"]=="ambiguous" for r in rows))
    def test_no_candidates_is_unverified(self):
        r=inspect(b'<p>No plan amount in this page</p>',SOURCES[0])
        self.assertEqual(r["coverage"],"price_unverified")
    def test_no_tax_assumption(self):
        self.assertEqual(self.rows(["Plus","$20 USD / month"])[0]["tax"],"unverified")

class RedirectTests(unittest.TestCase):
    def redirect(self,url,target):
        raise HTTPError(url,302,"redirect",{"Location":target},None)
    def test_allowed_localized_redirect(self):
        calls=[]; robots=[]
        def fetch(url,n):
            calls.append(url)
            if len(calls)==1:
                self.redirect(url,"/pricing/")
            return b"ok","text/html"
        result=fetch_chain("chatgpt","https://chatgpt.com/ja-JP/pricing/",10,requester=fetch,
                           check_robots=lambda source,url: robots.append(url) or True)
        self.assertEqual(result,(b"ok","text/html","https://chatgpt.com/pricing/",1))
        self.assertEqual(calls,robots)
    def test_block_foreign_host(self):
        with self.assertRaises(FetchBlocked):
            fetch_chain("chatgpt","https://chatgpt.com/pricing/",10,
                        requester=lambda url,n:self.redirect(url,"https://evil.example/pricing/"))
    def test_block_login_path(self):
        with self.assertRaises(FetchBlocked):
            validate_url("chatgpt","https://chatgpt.com/auth/login")
    def test_block_non_https(self):
        with self.assertRaises(FetchBlocked):
            validate_url("chatgpt","http://chatgpt.com/pricing/")
    def test_block_credentials(self):
        with self.assertRaises(FetchBlocked):
            validate_url("chatgpt","https://user:pass@chatgpt.com/pricing/")
    def test_block_tracking_query(self):
        with self.assertRaises(FetchBlocked):
            validate_url("chatgpt","https://chatgpt.com/pricing/?next=https://evil.example")
    def test_block_nonstandard_port(self):
        with self.assertRaises(FetchBlocked):
            validate_url("chatgpt","https://chatgpt.com:444/pricing/")
    def test_loop(self):
        with self.assertRaisesRegex(FetchBlocked,"redirect_loop"):
            fetch_chain("chatgpt","https://chatgpt.com/pricing/",10,
                        requester=lambda url,n:self.redirect(url,url))
    def test_redirect_limit(self):
        targets=iter(["https://chatgpt.com/pricing/?hl=ja","https://chatgpt.com/pricing/?hl=en","https://chatgpt.com/pricing/?hl=fr","https://chatgpt.com/pricing/?hl=de"])
        with self.assertRaisesRegex(FetchBlocked,"redirect_limit"):
            fetch_chain("chatgpt","https://chatgpt.com/pricing/",10,
                        requester=lambda url,n:self.redirect(url,next(targets)))
    def test_robots_checked_at_each_hop(self):
        with self.assertRaisesRegex(FetchBlocked,"robots_disallowed"):
            fetch_chain("chatgpt","https://chatgpt.com/ja-JP/pricing/",10,
                        requester=lambda url,n:self.redirect(url,"/pricing/"),
                        check_robots=lambda source,url:"ja-JP" in url)
    def test_robots_path_only(self):
        with self.assertRaises(FetchBlocked):
            validate_url("claude","https://claude.com/pricing",robots=True)
    def test_robots_same_service(self):
        self.assertEqual(validate_url("claude","https://www.claude.com/robots.txt",robots=True),"https://www.claude.com/robots.txt")

class ConditionTests(unittest.TestCase):
    def test_promotion_explicit(self):
        rows=condition_candidates(["Google AI Plus","725 JPY / 月 初月割引"],("Google AI Plus",))
        self.assertEqual(rows[0]["price_type"],"promotion_mentioned")
        self.assertEqual(rows[0]["status"],"review_required")
    def test_standard_mentioned(self):
        rows=condition_candidates(["Google AI Ultra","通常価格 32000 JPY / 月"],("Google AI Ultra",))
        self.assertEqual(rows[0]["price_type"],"standard_or_later_mentioned")
    def test_mixed_annual(self):
        rows=condition_candidates(["Pro","$20 USD per month billed annually"],("Pro",))
        self.assertEqual(rows[0]["price_type"],"annual_or_mixed_context")
    def test_annual_only_not_monthly(self):
        self.assertEqual(condition_candidates(["Pro","$200 USD per year"],("Pro",)),[])
    def test_context_marked(self):
        rows=candidates(["Plus","$20 USD / month","Unlimited chat","Features","First month discount"],("Plus",))[0]
        self.assertTrue(rows)
        self.assertEqual(rows[0]["price_type"],"context_conditional")
    def test_claude_help_us_explicit(self):
        rows=help_candidates(["The Pro plan is available for $20 per month (US), with local prices elsewhere."])
        self.assertEqual((rows[0]["amount"],rows[0]["currency"],rows[0]["region"]),("20","USD","US explicitly stated"))
    def test_claude_help_ambiguous_region(self):
        self.assertEqual(help_candidates(["The Pro plan is available for $20 per month."]),[])
    def test_api_markdown(self):
        src=next(s for s in SOURCES if s[0]=="gemini_api")
        r=inspect(b"# Pricing\nFree tier\nPaid tier\nInput price",src,"text/markdown")
        self.assertEqual(r["api_pricing_signals"],3)
        self.assertEqual(r["coverage"],"api_extraction_deferred")

if __name__=="__main__":
    unittest.main()
