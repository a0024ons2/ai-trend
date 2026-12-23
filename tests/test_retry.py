import io
import json
import unittest
import tempfile
from contextlib import redirect_stdout
from datetime import datetime,timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError,URLError
from unittest.mock import patch
from pipeline import enrich

KEY="fake-test-key"
ROWS=[{"id":"n1","category":"gpt","title":"Example","excerpt":"Update","source":"source"}]
MODULE=SimpleNamespace(SYSTEM="Test",SCHEMA={},validate=lambda data,rows:data)
GOOD=json.dumps({"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps([{"id":"n1","summary_ja":"更新"}])}]}}]}).encode()

class Clock:
    def __init__(self):
        self.t=0;self.waits=[]
    def clock(self):return self.t
    def sleep(self,n):
        self.waits.append(n);self.t+=n

def http(code,after=None):
    return HTTPError(enrich.ENDPOINT,code,"test",{} if after is None else {"Retry-After":after},io.BytesIO(b"discarded"))

class Opener:
    def __init__(self,steps,clock):
        self.steps=list(steps);self.times=[];self.payloads=[];self.clock=clock
    def open(self,req,timeout):
        self.times.append(self.clock.t);self.payloads.append(req.data)
        assert req.full_url==enrich.ENDPOINT and timeout==60
        x=self.steps.pop(0)
        if isinstance(x,Exception):raise x
        return io.BytesIO(x)

class RetryTest(unittest.TestCase):
    def setUp(self):
        self.clock=Clock();self.b=enrich.Budget()
    def call(self,steps,b=None,key=KEY):
        self.o=Opener(steps,self.clock)
        return enrich.request_batch(MODULE,ROWS,key,b or self.b,"news",opener=self.o,clock=self.clock.clock,sleep=self.clock.sleep)
    def test_success_without_retry(self):
        self.call([GOOD])
        self.assertEqual((self.b.calls,self.b.retry_attempts,self.b.transient_errors),(1,0,0))
    def test_503_recovery(self):
        r=self.call([http(503),GOOD])
        self.assertEqual(r[0]["id"],"n1")
        self.assertEqual(self.o.times,[0,10])
        self.assertEqual(self.o.payloads[0],self.o.payloads[1])
        self.assertEqual(self.b.input_bytes,2*len(self.o.payloads[0]))
        self.assertEqual((self.b.calls,self.b.retry_attempts,self.b.recovered_batches),(2,1,1))
        self.assertIsNone(self.b.stopped)
    def test_two_retries(self):
        self.call([http(503),http(503),GOOD])
        self.assertEqual(self.o.times,[0,10,40])
        self.assertEqual((self.b.calls,self.b.retry_attempts,self.b.transient_errors),(3,2,2))
    def test_retry_exhaustion(self):
        with self.assertRaises(enrich.StopAPI):self.call([http(503),http(503),http(503)])
        self.assertEqual((self.b.calls,self.b.retry_attempts,self.b.stopped),(3,2,"http_503"))
        self.assertEqual(self.b.recovered_batches,0)
    def test_global_retry_budget(self):
        self.call([http(503),GOOD])
        self.call([http(502),GOOD])
        with self.assertRaises(enrich.StopAPI):self.call([http(504)])
        self.assertEqual((self.b.calls,self.b.retry_attempts,self.b.recovered_batches),(5,2,2))
    def test_call_limit(self):
        self.b.calls=7
        with self.assertRaises(enrich.StopAPI):self.call([http(503)])
        self.assertEqual((self.b.calls,self.b.retry_attempts,self.b.stopped),(8,0,"budget_limit"))
        self.assertEqual(self.clock.waits,[])
    def test_byte_limit(self):
        self.call([GOOD])
        size=len(self.o.payloads[0])
        self.b=enrich.Budget()
        self.b.input_bytes=enrich.MAX_INPUT_BYTES-size
        with self.assertRaises(enrich.StopAPI):self.call([http(503)])
        self.assertEqual(self.b.input_bytes,enrich.MAX_INPUT_BYTES)
        self.assertEqual(self.b.retry_attempts,0)
    def test_429_no_retry(self):
        with self.assertRaises(enrich.StopAPI):self.call([http(429,"10")])
        self.assertEqual((self.b.calls,self.b.stopped,self.b.retry_attempts),(1,"http_429",0))
    def test_no_retry_auth_redirect_bad_request(self):
        for code in (400,401,403,404,302,500):
            self.b=enrich.Budget()
            with self.assertRaises(enrich.StopAPI):self.call([http(code)])
            self.assertEqual((self.b.calls,self.b.retry_attempts,self.b.stopped),(1,0,"http_"+str(code)))
    def test_wait_advisory(self):
        self.call([http(503,"25"),GOOD])
        self.assertEqual(self.o.times,[0,25])
    def test_wait_advisory_too_long(self):
        with self.assertRaises(enrich.StopAPI):self.call([http(503,"120")])
        self.assertEqual(self.clock.waits,[])
        self.assertEqual(self.b.calls,1)
    def test_invalid_advisory(self):
        with self.assertRaises(enrich.StopAPI):self.call([http(503,"invalid")])
        self.assertEqual(self.b.retry_attempts,0)
    def test_http_date(self):
        now=datetime(2026,12,23,0,0,0,tzinfo=timezone.utc)
        self.assertEqual(enrich.retry_after({"Retry-After":"Wed, 23 Dec 2026 00:00:30 GMT"},now),30)
    def test_no_retry_network(self):
        for error in (TimeoutError(),URLError("test")):
            self.b=enrich.Budget()
            with self.assertRaises(enrich.StopAPI):self.call([error])
            self.assertEqual((self.b.calls,self.b.retry_attempts,self.b.stopped),(1,0,"network_or_response_validation"))
    def test_no_retry_invalid_response(self):
        with self.assertRaises(enrich.StopAPI):self.call([b"bad json"])
        self.assertEqual((self.b.calls,self.b.retry_attempts),(1,0))
    def test_no_retry_secret_guard(self):
        with self.assertRaises(enrich.StopAPI):self.call([KEY.encode()])
        self.assertEqual((self.b.calls,self.b.retry_attempts),(1,0))
    def test_missing_secret_no_network(self):
        with self.assertRaises(enrich.StopAPI):self.call([],key="")
        self.assertEqual(self.b.calls,0)
    def test_output_budget(self):
        self.call([http(503),GOOD])
        self.assertTrue(all(json.loads(p)["generationConfig"]["maxOutputTokens"]==1000 for p in self.o.payloads))
        self.assertLessEqual(self.b.calls*enrich.MAX_OUTPUT,8000)

    def test_process_preserves_successful_batch(self):
        from tests.test_enrich import n,bundle,fake_select
        news=[n(i+1,"gpt") for i in range(8)]
        module=SimpleNamespace(SYSTEM="Test",SCHEMA={},validate=lambda data,rows:[dict(r,summary_ja="更新",decision="include",importance="high",relevant=True) for r in rows],select=fake_select)
        o=Opener([GOOD,http(503),http(503),http(503)],self.clock)
        def request(module,records,key,budget,kind):
            return enrich.request_batch(module,records,key,budget,kind,opener=o,clock=self.clock.clock,sleep=self.clock.sleep)
        with patch("pipeline.enrich.load_pinned",return_value=module):
            result=enrich.process(bundle(news,[]),Path("."),KEY,requester=request)
        self.assertEqual(result["coverage"]["news"]["processed"],4)
        self.assertEqual(result["coverage"]["news"]["unprocessed"],4)
        self.assertEqual((result["attempted_api_calls"],result["retry_attempts"],result["stop_reason"]),(4,2,"http_503"))
        self.assertFalse(result["publishable"])
    def test_cli_degraded_vs_auth(self):
        from tests.test_enrich import n,bundle,fake_select
        module=SimpleNamespace(select=fake_select)
        with patch("pipeline.enrich.load_pinned",return_value=module):
            result=enrich.process(bundle([n(1,"gpt")],[]),Path("."),None)
        for code in ("http_503","http_403"):
            result["stop_reason"]=code
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);(root/"review-bundle.json").write_text(json.dumps(bundle([],[])))
                with patch("pipeline.enrich.process",return_value=result),patch("sys.argv",["enrich",tmp]),patch.dict("os.environ",{"GEMINI_API_KEY":KEY}),redirect_stdout(io.StringIO()) as buf:
                    if code=="http_503":enrich.main()
                    else:
                        with self.assertRaises(SystemExit):enrich.main()
                    self.assertEqual("ENRICH_DEGRADED_NO_AI_RESULTS" in buf.getvalue(),code=="http_503")
                saved=json.loads((root/"enriched-review-bundle.json").read_text())
                self.assertEqual(saved["enrichment"]["stop_reason"],code)
                self.assertFalse(saved["enrichment"]["publishable"])

if __name__=="__main__":unittest.main()
