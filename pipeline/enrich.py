import hashlib
import importlib
import json
import os
import re
import sys
import time
from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError,URLError

from .configuration import LIMITS
from .collectors.news.collect import in_daily

MODEL=LIMITS["model"]
ENDPOINT="https://generativelanguage.googleapis.com/v1beta/models/"+MODEL+":generateContent"
MAX_CALLS=LIMITS['max_api_calls']
MAX_OUTPUT=LIMITS['max_output_tokens_per_request']
MAX_INPUT_BYTES=LIMITS['max_input_request_bytes']
MIN_INTERVAL=float(LIMITS['minimum_request_interval_seconds'])
# Retries consume exactly the same run budget as first attempts.
RETRYABLE_HTTP=frozenset((502,503,504))
RETRY_DELAYS=(10,30)
MAX_RETRY_AFTER=60
CATEGORIES=("gpt","claude","gemini","copilot","llm_oss")
SERVICES=("chatgpt","claude","gemini","microsoft_copilot","github_copilot")
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None
class StopAPI(Exception):
    pass

class Budget:
    def __init__(self):
        self.calls=0;self.input_bytes=0;self.last=None;self.stopped=None
        self.retry_attempts=0;self.transient_errors=0;self.recovered_batches=0
        self.last_transient_error=None
    def can_reserve(self,n):
        return not self.stopped and self.calls<MAX_CALLS and self.input_bytes+n<=MAX_INPUT_BYTES
    def reserve(self,n,clock=time.monotonic,sleep=time.sleep):
        if self.stopped:
            raise StopAPI(self.stopped)
        if not self.can_reserve(n):
            self.stopped="budget_limit"
            raise StopAPI(self.stopped)
        if self.last is not None:
            sleep(max(0,MIN_INTERVAL-(clock()-self.last)))
        self.last=clock();self.calls+=1;self.input_bytes+=n

def load_pinned(root,group):
    # Name retained for compatibility with the tested enrichment controller.
    if group not in ("news","features"):
        raise ValueError("unknown enrichment group")
    module=importlib.import_module("pipeline.collectors."+group+".summarize")
    if module.MODEL!=MODEL:
        raise ValueError("model mismatch")
    return module

def retry_after(headers,now=None):
    """Respect a server advisory only up to our bounded wait; invalid advises stop."""
    if headers is None:return 0
    raw=headers.get("Retry-After")
    if raw is None:return 0
    try:
        if re.fullmatch(r"[0-9]{1,10}",raw.strip()):
            return int(raw)
        t=parsedate_to_datetime(raw)
        if t.tzinfo is None:return None
        return max(0,(t-(now or datetime.now(timezone.utc))).total_seconds())
    except (ValueError,TypeError,OverflowError,AttributeError):
        return None

def request_batch(module,records,key,budget,kind,*,opener=None,clock=None,sleep=None):
    keys=("id","category","title","excerpt","source") if kind=="news" else ("id","field","excerpt","mentioned_plans","clipped")
    evidence=[{k:r[k] for k in keys} for r in records]
    body={"systemInstruction":{"parts":[{"text":module.SYSTEM+" 要約は可能な範囲で80〜100文字に収め、簡潔にする。"}]},
          "contents":[{"role":"user","parts":[{"text":json.dumps(evidence,ensure_ascii=False)}]}],
          "generationConfig":{"maxOutputTokens":MAX_OUTPUT,"responseMimeType":"application/json","responseJsonSchema":module.SCHEMA}}
    payload=json.dumps(body,ensure_ascii=False).encode("utf-8")
    if not key or key.encode() in payload:
        budget.stopped="secret_missing_or_guard"
        raise StopAPI(budget.stopped)
    clock=clock or time.monotonic
    sleep=sleep or time.sleep
    opener=opener or build_opener(NoRedirect())
    retried=False
    while True:
        budget.reserve(len(payload),clock=clock,sleep=sleep)
        if retried:budget.retry_attempts+=1
        try:
            req=Request(ENDPOINT,data=payload,headers={"Content-Type":"application/json","x-goog-api-key":key},method="POST")
            with opener.open(req,timeout=60) as response:
                raw=response.read(131073)
            if len(raw)>131072 or key.encode() in raw:
                raise ValueError("response guard")
            candidates=json.loads(raw).get("candidates",[])
            if len(candidates)!=1 or candidates[0].get("finishReason")!="STOP":
                raise ValueError("completion")
            text="".join(p.get("text","") for p in candidates[0].get("content",{}).get("parts",[]) if not p.get("thought",False))
            validated=module.validate(json.loads(text),records)
            if key in json.dumps(validated,ensure_ascii=False):
                raise ValueError("secret guard")
            if retried:budget.recovered_batches+=1
            return validated
        except HTTPError as exc:
            reason="http_"+str(exc.code)
            advisory=retry_after(exc.headers) if exc.code in RETRYABLE_HTTP else None
            exc.close()
            if exc.code not in RETRYABLE_HTTP:
                budget.stopped=reason
                raise StopAPI(reason) from None
            budget.transient_errors+=1
            budget.last_transient_error=reason
            # No retries for quota errors, malformed results, authentication,
            # redirects, timeouts, or ambiguous failures. Never change model/tier.
            if budget.retry_attempts>=len(RETRY_DELAYS) or advisory is None or advisory>MAX_RETRY_AFTER:
                budget.stopped=reason
                raise StopAPI(reason) from None
            if not budget.can_reserve(len(payload)):
                budget.stopped="budget_limit"
                raise StopAPI("budget_limit") from None
            sleep(max(RETRY_DELAYS[budget.retry_attempts],advisory))
            retried=True
        except (URLError,TimeoutError,OSError,ValueError,TypeError,KeyError,AttributeError):
            budget.stopped="network_or_response_validation"
            raise StopAPI(budget.stopped) from None

def records_from(bundle,kind):
    section=bundle["sections"][kind]
    if section.get("status") not in ("collected","partial"):
        return []
    records=section["data"]["records"]
    if not isinstance(records,list) or len(records)>35 or not all(isinstance(r,dict) for r in records):
        raise ValueError("record bounds")
    ids=[r.get("id") for r in records]
    if not all(isinstance(i,str) and re.fullmatch(r"[ne][1-9][0-9]{0,2}",i) for i in ids) or len(set(ids))!=len(ids):
        raise ValueError("record IDs")
    return records

def news_plan(records, as_of=None):
    groups={daily:{c:[] for c in CATEGORIES} for daily in (True,False)}
    for r in records:
        if r["category"] not in CATEGORIES: raise ValueError("category")
        groups[in_daily(r,as_of)][r["category"]].append(r)
    chosen=[]
    # Exhaust the current 24-hour window before older weekly candidates.
    # Preserve category round-robin and the same total candidate budget.
    for daily in (True,False):
        for values in groups[daily].values():
            values.sort(key=lambda r:(r["signals"]["tier"],r["published_at"]),reverse=True)
        while len(chosen)<LIMITS['news_candidates_for_ai'] and any(groups[daily].values()):
            for cat in CATEGORIES:
                if groups[daily][cat] and len(chosen)<LIMITS['news_candidates_for_ai']:
                    chosen.append(groups[daily][cat].pop(0))
    return [chosen[n:n+LIMITS['news_batch_size']] for n in range(0,len(chosen),LIMITS['news_batch_size'])]

def daily_coverage(records, reviewed, as_of):
    by_id={r["id"]:r for r in reviewed}
    counts={}
    for c in CATEGORIES:
        recent=[r for r in records if r["category"]==c and in_daily(r,as_of)]
        results=[by_id[r["id"]] for r in recent if r["id"] in by_id]
        counts[c]={"input":len(recent),"processed":len(results),
                   "unprocessed":len(recent)-len(results),
                   "include":sum(r["decision"]=="include" for r in results),
                   "exclude":sum(r["decision"]=="exclude" for r in results),
                   "review":sum(r["decision"]=="review" for r in results)}
    return counts

def feature_plan(records,day):
    if any(r["service"] not in SERVICES for r in records): raise ValueError("service")
    start=day.toordinal()%len(SERVICES)
    order=SERVICES[start:]+SERVICES[:start]
    batches=[[r for r in records if r["service"]==service] for service in order]
    if any(len(b)>7 for b in batches): raise ValueError("feature bounds")
    return [b[:LIMITS['feature_batch_size']] for b in batches if b]

def numeric_news_guard(output,records):
    lookup={r["id"]:r for r in records}
    for row in output:
        src=lookup[row["id"]]
        nums=lambda s:set(re.findall(r"\d+(?:[.,]\d+)*",s))
        if nums(row["summary_ja"])-nums(src["title"]+" "+src["excerpt"]):
            row.update(decision="review",kind="uncertain",importance="low",relevant=False,
                       review_reason="numeric_guard",summary_ja="数値の裏付けを確認できないため、原文の確認が必要です。")
    return output

def process(bundle,root,key,requester=request_batch,clock_date=None):
    if bundle.get("publishable") is not False or bundle.get("integration_schema_version")!=1:
        raise ValueError("review-only bundle expected")
    news=records_from(bundle,"news");features=records_from(bundle,"features")
    news_module=load_pinned(root,"news");feature_module=load_pinned(root,"features")
    budget=Budget();out={"news":[],"features":[]}
    if not key:
        budget.stopped="secret_missing"
    day=clock_date or datetime.now(timezone.utc).date()
    as_of_raw=bundle["sections"]["news"].get("data",{}).get("as_of")
    as_of=datetime.fromisoformat(as_of_raw) if as_of_raw else None
    plans=(("news",news_module,news_plan(news,as_of)),("features",feature_module,feature_plan(features,day)))
    for kind,module,batches in plans:
        for batch in batches:
            if budget.stopped: break
            try:
                rows=requester(module,batch,key,budget,kind)
                if kind=="news": rows=numeric_news_guard(rows,batch)
                out[kind].extend(rows)
            except StopAPI: break
            except (ValueError,TypeError,KeyError,AttributeError):
                budget.stopped="batch_input_or_validation"
                break
    # Use existing tested 24h/7d selector. All entries remain review candidates.
    selection={"daily":[],"weekly":[],"widget":{}}
    if as_of and out["news"]:
        selection=news_module.select(out["news"],as_of)
    processed={k:{r["id"] for r in v} for k,v in out.items()}
    coverage={k:{"input":len(v),"processed":len(processed[k]),"unprocessed":len(v)-len(processed[k]),
                 "pending_ids":[r["id"] for r in v if r["id"] not in processed[k]]}
              for k,v in (("news",news),("features",features))}
    widget={c:selection["widget"].get(c,{}).get("id") for c in CATEGORIES}
    selection_ids={"daily_ids":[r["id"] for r in selection["daily"]],
                   "weekly_ids":[r["id"] for r in selection["weekly"]],"widget_ids":widget}
    result={"status":"review_required","publishable":False,"model":MODEL,
            "attempted_api_calls":budget.calls,"request_bytes":budget.input_bytes,
            "max_output_tokens_per_request":MAX_OUTPUT,"stop_reason":budget.stopped,
            "retry_attempts":budget.retry_attempts,"transient_errors":budget.transient_errors,
            "recovered_batches":budget.recovered_batches,"last_transient_error":budget.last_transient_error,
            "coverage":coverage,"news_review":out["news"],"feature_review":out["features"],"selection":selection_ids,
            "news_daily_coverage":daily_coverage(news,out["news"],as_of),
            "news_category_coverage":{c:{"input":sum(r["category"]==c for r in news),
                                         "processed":sum(r["category"]==c for r in out["news"])} for c in CATEGORIES},
            "feature_service_coverage":{s:{"input":sum(r["service"]==s for r in features),
                                          "processed":sum(r["service"]==s for r in out["features"])} for s in SERVICES}}
    if key and key in json.dumps(result,ensure_ascii=False):
        raise ValueError("secret guard")
    return result

def main():
    root=Path(sys.argv[1]).resolve()
    key=os.environ.pop("GEMINI_API_KEY",None)
    p=root/"review-bundle.json"
    if p.stat().st_size>20_000_000: raise SystemExit("ENRICH_INPUT_BOUNDS")
    bundle=json.loads(p.read_text(encoding="utf-8"))
    r=process(bundle,root,key)
    # Keep collected candidates intact even when inference is stopped or deferred.
    bundle["enrichment"]=r
    (root/"enriched-review-bundle.json").write_text(json.dumps(bundle,ensure_ascii=True,allow_nan=False),encoding="utf-8")
    print("ENRICH_COVERAGE "+json.dumps(r["coverage"],sort_keys=True))
    print("ENRICH_NEWS_CATEGORIES "+json.dumps(r["news_category_coverage"],sort_keys=True))
    print("ENRICH_DAILY_COVERAGE "+json.dumps(r["news_daily_coverage"],sort_keys=True))
    print("ENRICH_FEATURE_SERVICES "+json.dumps(r["feature_service_coverage"],sort_keys=True))
    print("ENRICH_SELECTION_COUNTS "+json.dumps({"daily":len(r["selection"]["daily_ids"]),"weekly":len(r["selection"]["weekly_ids"]),"widget":sum(v is not None for v in r["selection"]["widget_ids"].values()),"review_pending":sum(x["decision"]=="review" for x in r["news_review"])}))
    print("ENRICH_API_USAGE "+json.dumps({"attempts":r["attempted_api_calls"],"request_bytes":r["request_bytes"],"stop_reason":r["stop_reason"],"max_output_tokens_per_request":MAX_OUTPUT}))
    print("ENRICH_RETRY_REPORT "+json.dumps({k:r[k] for k in ("retry_attempts","transient_errors","recovered_batches","last_transient_error","stop_reason")},sort_keys=True))
    print("PUBLISHABLE false")
    print("ENRICH_POC_PASS" if all(c["unprocessed"]==0 for c in r["coverage"].values()) and not r["stop_reason"] else "ENRICH_POC_PARTIAL")
    if not r["news_review"] and not r["feature_review"] and r["stop_reason"] not in (None,"budget_limit"):
        if r["stop_reason"] in {"http_"+str(c) for c in RETRYABLE_HTTP}:
            print("ENRICH_DEGRADED_NO_AI_RESULTS")
        else:
            raise SystemExit("ENRICH_NO_VALID_AI_RESULTS")

if __name__=="__main__":
    main()
