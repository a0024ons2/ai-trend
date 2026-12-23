import json
import unittest
from datetime import datetime, timezone
from urllib.error import HTTPError
from pipeline.collectors.oss.sources import MODELS,DOCUMENTS
from pipeline.collectors.oss.collect import validate_url,FetchBlocked,fetch_chain,parse_html
from pipeline.collectors.oss.oss import model_candidate,license_metadata,document_candidate,iso_timestamp,probe

REPO=MODELS[0][2]
KEY=MODELS[0][0]
URL="https://huggingface.co/api/models/"+REPO
def metadata(**updates):
    base={"id":REPO,"private":False,"gated":False,"cardData":{"license":"llama4"},"tags":["license:llama4"],"pipeline_tag":"image-text-to-text",
          "library_name":"transformers","siblings":[{"rfilename":"model-00001.safetensors"},{"rfilename":"LICENSE"}],
          "createdAt":"2025-04-05T00:00:00Z","lastModified":"2025-05-22T00:00:00Z"}
    base.update(updates);return base
def parse(**updates):
    return model_candidate(metadata(**updates),"Meta Llama",REPO)
class ModelTest(unittest.TestCase):
    def test_metadata(self):
        r=parse()
        self.assertEqual((r["license_declared"],r["license_metadata_status"]),("llama4","card_metadata"))
        self.assertEqual(r["weight_filename_count"],1)
        self.assertTrue(r["license_document_listed"])
        self.assertEqual(r["weight_access_metadata"],"public_ungated")
    def test_no_inference(self):
        r=parse()
        for k in ("commercial_use","oss_definition","local_execution","free_service","api_access"):
            self.assertEqual(r[k],"unverified")
        self.assertIsNone(r["release_date"])
        self.assertFalse(r["latest_version_verified"])
    def test_gated(self):
        self.assertEqual(parse(gated="auto")["weight_access_metadata"],"approval_or_terms_required")
    def test_unknown_gate(self):
        self.assertEqual(parse(gated=None)["weight_access_metadata"],"unknown")
    def test_private(self):
        with self.assertRaises(ValueError): parse(private=True)
    def test_missing_private(self):
        with self.assertRaises(ValueError): parse(private=None)
    def test_wrong_identity(self):
        with self.assertRaises(ValueError): parse(id="third-party/model")
    def test_conflict(self):
        self.assertEqual(license_metadata(metadata(tags=["license:mit"])),(None,"conflicting"))
    def test_multi(self):
        self.assertEqual(license_metadata(metadata(cardData={"license":["mit","apache-2.0"]})),(None,"invalid"))
    def test_tag_only(self):
        self.assertEqual(license_metadata(metadata(cardData={})),("llama4","tag_only"))
    def test_missing(self):
        self.assertEqual(license_metadata(metadata(cardData={},tags=[])),(None,"not_declared"))
    def test_tag_conflict(self):
        self.assertEqual(license_metadata(metadata(cardData={},tags=["license:mit","license:apache-2.0"])),(None,"conflicting"))
    def test_malformed(self):
        self.assertEqual(license_metadata(metadata(tags="license:mit")),(None,"invalid"))
    def test_unknown_files(self):
        self.assertIsNone(parse(siblings=None)["weight_filename_count"])
        self.assertIsNone(parse(siblings=[{}])["weight_filename_count"])
    def test_no_weight(self):
        self.assertEqual(parse(siblings=[{"rfilename":"README.md"}])["distribution_signal"],"unconfirmed")
    def test_no_fake_benchmark(self):
        r=parse(cardData={"license":"llama4","model-index":[{"results":[{"metric":999}]}]})
        self.assertTrue(r["benchmark_metadata_present"])
        self.assertEqual(r["benchmark_scores"],[])
    def test_future_date(self):
        self.assertIsNone(iso_timestamp("2999-01-01T00:00:00Z"))
        self.assertIsNone(iso_timestamp("2025-01-01"))
    def test_timestamps_not_release(self):
        r=parse()
        self.assertIsNotNone(r["repository_modified_at"])
        self.assertIsNone(r["release_date"])
class DocumentTest(unittest.TestCase):
    def test_markers(self):
        r=document_candidate(["Muse Wonder Full","Free app in some regions; API info"],"Meta Muse","url",("Muse Wonder Full","Muse"))
        self.assertEqual(r["matched_names"],["Muse Wonder Full","Muse"])
        self.assertIn("free_mention",r["page_condition_signals"])
        self.assertIn("region_mention",r["page_condition_signals"])
        self.assertEqual(r["free_service"],"unverified")
        self.assertEqual(r["scope"],"page_only_not_model_or_plan_specific")
    def test_no_partial_model(self):
        r=document_candidate(["qwen4-35b-a3b-extra model API pricing"],"Qwen","url",("qwen4-35b-a3b",))
        self.assertEqual(r["matched_names"],[])
    def test_hidden(self):
        blocks=parse_html(b'<main>General product information and documentation.<script>Grok API</script><div hidden>Grok</div></main>')
        r=document_candidate(blocks,"Grok","url",("Grok",))
        self.assertEqual(r["matched_names"],[])
    def test_empty(self):
        with self.assertRaises(ValueError): document_candidate([],"Grok","url",("Grok",))
class TransportTest(unittest.TestCase):
    def test_fixed(self):
        self.assertEqual(validate_url(KEY,URL),URL)
        for key,_,url,_,_ in DOCUMENTS:
            self.assertEqual(validate_url(key,url),url)
    def test_reject(self):
        for url in ("https://evil.example/api/models/"+REPO,URL+"?token=foo",URL+"/weights",URL+"#foo","http://huggingface.co/api/models/"+REPO,URL.lower()):
            with self.subTest(url=url):
                with self.assertRaises(FetchBlocked): validate_url(KEY,url)
    def test_robots(self):
        self.assertEqual(validate_url(KEY,"https://huggingface.co/robots.txt",True),"https://huggingface.co/robots.txt")
        with self.assertRaises(FetchBlocked): fetch_chain(KEY,URL,100,check_robots=lambda *_:False,requester=lambda *_: self.fail("network attempted"))
    def test_redirect_blocked_before_request(self):
        def requester(url,_):
            if url!=URL: self.fail("unexpected request")
            raise HTTPError(url,302,"",{"Location":"https://evil.example/"},None)
        with self.assertRaises(FetchBlocked): fetch_chain(KEY,URL,100,requester=requester)
    def test_partial_source_failures(self):
        def fetch(key,url,*_,**kw):
            if key==KEY:
                return json.dumps(metadata()).encode(),"application/json",url,0
            raise HTTPError(url,403,"",{},None)
        import contextlib,io
        with contextlib.redirect_stdout(io.StringIO()):
            r=probe(fetch=fetch,robots=lambda *_:True,sleep=lambda _:None)
        self.assertEqual(len(r["models"]),1)
        self.assertEqual(len(r["sources"]),len(MODELS)+len(DOCUMENTS))
        self.assertEqual(r["inference_api_calls"],0)
        self.assertEqual(sum(x["status"]=="unavailable" for x in r["sources"]),len(r["sources"])-1)
if __name__=="__main__":
    unittest.main()
