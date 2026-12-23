"""Non-public differential update. No automatic approval of comparison/model candidates."""
import copy
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from . import snapshot as sn
from . import snapshot_adapter as adapter
from . import reviewed_baseline as baseline

def require(ok,reason):
    if not ok:raise sn.Invalid(reason)

def input_facts(s):
    for x in s["comparison"]:
        yield from x["facts"].values()
        for p in x["plans"]:yield p["amount"]
        for b in x["benchmarks"]:yield b["value"]
    for x in s["llm_oss"]:
        yield from x["facts"].values()
        for k in ("license_id","local_execution","api"):yield x[k]
        for b in x["benchmarks"]:yield b["value"]

def source_changes(old,new):
    changes={}
    for sid in sorted(set(old)|set(new)):
        a,b=old.get(sid),new.get(sid)
        if a and b:
            require(a["url"]==b["url"] and a["kind"]==b["kind"] and a["category"]==b["category"],"source identity changed")
            require(sn.ts(b["checked_at"])>=sn.ts(a["checked_at"]),"source check rollback")
        if not b:state="not_monitored"
        elif b["status"]!="ok":state="unavailable"
        elif not a:state="new_source"
        elif not b["document_hash"]:state="hash_unavailable"
        elif not a["document_hash"]:state="baseline_hash_missing"
        elif a["document_hash"]!=b["document_hash"]:state="document_changed"
        elif a["status"]!="ok":state="recovered_same_hash"
        else:state="unchanged"
        changes[sid]=state
    return changes

def fact_after(old,candidate,changes):
    # A candidate cannot change a reviewed value, evidence, or confirmation date.
    if old["value"] is not None:
        result=copy.deepcopy(old)
        refs=old["source_ids"]
        states={changes.get(i,"not_monitored") for i in refs}
        if states & {"unavailable","not_monitored"}:result["status"]="stale"
        elif old["status"]=="verified" and refs and states=={"unchanged"} and not (set(candidate["source_ids"])-set(refs)):
            # The same hash on all original sources is a document-level check.
            # No new confirmation date and no revival of an earlier stale/needs-review fact.
            result["status"]="verified"
        else:result["status"]="needs_review"
        return result
    if old["status"] in ("needs_review","not_applicable") and old["source_ids"]:
        return copy.deepcopy(old)
    if candidate["status"]=="needs_review":
        return sn.fact(status="needs_review",source_ids=copy.deepcopy(candidate["source_ids"]),checked_at=candidate["checked_at"],conditions=candidate["conditions"])
    return copy.deepcopy(old)

def update(previous,incoming,now=None):
    now=now or datetime.now(timezone.utc)
    sn.validate(previous,now);sn.validate(incoming,now)
    require(sn.ts(incoming["window_end"])>sn.ts(previous["window_end"]) and sn.ts(incoming["generated_at"])>=sn.ts(previous["generated_at"]),"non newer generation")
    require(all(f["value"] is None and f["status"] not in ("verified","stale") for f in input_facts(incoming)),"automatic values forbidden")
    changes=source_changes(previous["sources"],incoming["sources"])
    # Keep a private candidate report instead of promoting any plan/benchmark/model
    # identity or metadata from the collectors. Existing plans/models stay bounded
    # across arbitrarily many refreshes. New news may be admitted by the adapter.
    old_models={m["model_id"]:m for m in previous["llm_oss"]}
    candidates={m["model_id"]:m for m in incoming["llm_oss"]}
    pending={"models":sorted(set(candidates)-set(old_models)),
             "comparison_fields":[{"service_id":x["service_id"],"field":k,"source_ids":f["source_ids"]} for x in incoming["comparison"] for k,f in x["facts"].items() if f["status"]=="needs_review"],
             "plans":sorted([{"service_id":x["service_id"],"plan_id":p["plan_id"]} for x in incoming["comparison"] for p in x["plans"]],key=lambda x:(x["service_id"],x["plan_id"])),
             "benchmarks":sum(len(x["benchmarks"]) for x in incoming["comparison"])+sum(len(m["benchmarks"]) for m in incoming["llm_oss"])}
    if incoming["status"]=="failed" or not any(s["status"]=="ok" for s in incoming["sources"].values()):
        return copy.deepcopy(previous),{"publishable":False,"mode":"retain_previous","source_changes":changes,"candidate_review":pending,"preserved_previous":True,"article_conflicts":0}
    safe=copy.deepcopy(incoming)
    for x in safe["comparison"]:x["plans"]=[];x["benchmarks"]=[]
    safe["llm_oss"]=[]
    conflicts=0
    for ident,article in list(safe["articles"].items()):
        if ident in previous["articles"]:
            prior=previous["articles"][ident]
            if (prior["category"],prior["published_at"],prior["url"])!=(article["category"],article["published_at"],article["url"]):
                del safe["articles"][ident];conflicts+=1
    if conflicts:
        coverage={c:("partial" if any(s["status"]=="ok" and s["category"]==c for s in safe["sources"].values()) else "unconfirmed") for c in sn.CATEGORIES}
        safe["daily_ids"],safe["weekly_ids"],safe["widget"]=sn.select(safe["articles"],sn.ts(safe["window_end"]),coverage)
    result,mode=sn.merge(previous,safe,reviewed=False,now=now)
    # A missing supplemental source was NOT attempted; preserve its last check
    # time and represent it as partial rather than as a network failure.
    for sid,kind in changes.items():
        if kind=="not_monitored":result["sources"][sid]["status"]="partial"
    newcmp={x["service_id"]:x for x in incoming["comparison"]}
    oldcmp={x["service_id"]:x for x in previous["comparison"]}
    transitions=Counter()
    def restore(a,b):
        f=fact_after(a,b,changes)
        transitions[f["status"]]+=1
        return f
    for x in result["comparison"]:
        a=oldcmp[x["service_id"]];b=newcmp[x["service_id"]]
        x["facts"]={k:restore(a["facts"][k],b["facts"][k]) for k in sn.CMP}
        x["plans"]=copy.deepcopy(a["plans"])
        for p in x["plans"]:p["amount"]=restore(p["amount"],sn.fact())
        x["benchmarks"]=copy.deepcopy(a["benchmarks"])
        for item in x["benchmarks"]:item["value"]=restore(item["value"],sn.fact())
    for x in result["llm_oss"]:
        a=old_models[x["model_id"]];b=candidates.get(x["model_id"])
        x["facts"]={k:restore(a["facts"][k],b["facts"][k] if b else sn.fact()) for k in sn.OSS}
        for k in ("license_id","local_execution","api"):
            x[k]=restore(a[k],b[k] if b else sn.fact())
        for item in x["benchmarks"]:item["value"]=restore(item["value"],sn.fact())
    sn.validate(result,now)
    return result,{"publishable":False,"mode":mode,"source_changes":changes,"candidate_review":pending,"preserved_previous":False,"article_conflicts":conflicts,"fact_status_counts":dict(transitions)}

def read_json(path,limit):
    require(path.is_file() and path.stat().st_size<=limit,"input file bound")
    return json.loads(path.read_text(encoding="utf-8"),object_pairs_hook=adapter.no_duplicates,parse_constant=lambda _: (_ for _ in ()).throw(sn.Invalid("nonfinite")))

def collection_only(bundle):
    """No inference performed. Explicitly unprocessed news/features, not a fake success."""
    require(bundle.get("publishable") is False and "enrichment" not in bundle,"collection-only review bundle")
    b=copy.deepcopy(bundle)
    b["enrichment"]={"status":"review_required","publishable":False,"news_review":[],"feature_review":[]}
    return b

def main():
    if len(sys.argv)!=3:raise SystemExit("usage: python -m pipeline.diff_update REVIEW_DIRECTORY BASELINE_OR_PREVIOUS_JSON")
    root=Path(sys.argv[1]).resolve()
    prior=read_json(Path(sys.argv[2]).resolve(),1_000_000)
    if prior.get("baseline_version")==1:
        require(prior.get("publishable") is False,"private baseline expected")
        previous=prior["snapshot"]
    else:previous=prior
    collected=read_json(root/"review-bundle.json",20_000_000)
    b=collection_only(collected)
    now=datetime.now(timezone.utc)
    incoming,report=adapter.preview(b,now)
    result,delta=update(previous,incoming,now)
    dest=root/"updated-preview.json";rdest=root/"delta-review.json"
    require(not dest.exists() and not rdest.exists(),"output already exists")
    sn.write_atomic(dest,result,now)
    with rdest.open("x",encoding="utf-8") as f:json.dump(delta,f,ensure_ascii=False,allow_nan=False)
    counts={"mode":delta["mode"],"source_changes":dict(Counter(delta["source_changes"].values())),
            "candidate_models":len(delta["candidate_review"]["models"]),"candidate_benchmarks":delta["candidate_review"]["benchmarks"],
            "comparison_values_retained":sum(f["value"] is not None for x in result["comparison"] for f in x["facts"].values()),
            "prices_retained":sum(p["amount"]["value"] is not None for x in result["comparison"] for p in x["plans"]),
            "models_retained":len(result["llm_oss"]),"fact_status_counts":delta.get("fact_status_counts",{}),
            "bytes":len(sn.encode(result)),"inference_api_calls":0,"publishable":False}
    print("DIFF_UPDATE_REPORT "+json.dumps(counts,sort_keys=True))
    print("DIFF_UPDATE_PASS")
    print("PUBLISHABLE false")
if __name__=="__main__":main()
