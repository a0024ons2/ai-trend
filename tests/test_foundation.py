import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pipeline.configuration import ROOT,LIMITS
from pipeline import collect,snapshot,source_inventory
class FoundationTest(unittest.TestCase):
    def test_inventory(self):
        expected=json.loads((ROOT/"config/source-inventory.json").read_text(encoding="utf-8"))
        self.assertEqual(expected,source_inventory.inventory())
        self.assertEqual(len(expected),55)
        self.assertEqual(len({(x["group"],x["source_id"]) for x in expected}),55)
    def test_schema(self):
        self.assertEqual(json.loads((ROOT/"schemas/snapshot-v1.schema.json").read_text()),snapshot.SCHEMA)
    def test_disabled_publication(self):
        self.assertFalse(LIMITS["allow_publication"])
        self.assertFalse(collect.bundle({k:{"status":"collected"} for k in collect.JOBS})["publishable"])
    def test_partial(self):
        x=collect.section("prices",{"results":[{"status":"fetched","candidates":[{}]},{"status":"unavailable"}]})
        self.assertEqual((x["status"],x["candidate_count"]),("partial",1))
    def test_zero_news(self):
        self.assertEqual(collect.section("news",{"sources":[{"status":"ok"}],"records":[]})["status"],"collected")
    def test_bad_result(self):
        with self.assertRaises(ValueError):collect.section("features",{"sources":[],"records":[]})
    def test_unlicensed(self):
        with self.assertRaises(ValueError):collect.section("benchmarks_and_llms",{"sources":[{"status":"fetched"}],"benchmark_candidates":[{}],"documents":{},"arena_license_verified":False})
    def test_isolated_execution(self):
        with tempfile.TemporaryDirectory() as d,patch("pipeline.collect.os.environ",{"PATH":"/usr/bin","GEMINI_API_KEY":"synthetic","GITHUB_TOKEN":"synthetic"}),patch("pipeline.collect.subprocess.run") as invoke:
            def fake(args,**kwargs):
                self.assertEqual(args[1:],["-m","pipeline.collectors.news.collect"])
                self.assertNotIn("GEMINI_API_KEY",kwargs["env"])
                self.assertNotIn("GITHUB_TOKEN",kwargs["env"])
                p=kwargs["cwd"]/"probe-input.json"
                p.write_text(json.dumps({"sources":[{"status":"ok"}],"records":[]}))
                return type("Result",(),{"returncode":0})()
            invoke.side_effect=fake
            self.assertEqual(collect.execute("news",Path(d))["status"],"collected")
    def test_bundle_failed(self):
        self.assertEqual(collect.bundle({k:{"status":"failed"} for k in collect.JOBS})["status"],"failed")
    def test_bundle_missing(self):
        with self.assertRaises(ValueError):collect.bundle({})
if __name__=="__main__":unittest.main()
