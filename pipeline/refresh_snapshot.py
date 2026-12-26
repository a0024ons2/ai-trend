"""Production refresh: existing validated snapshot required, no implicit initialization."""
import hashlib
import json
import re
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import URLError

from . import snapshot as sn, snapshot_adapter as sa, diff_update as du, publish_snapshot as ps
from .configuration import LIMITS
from . import review_ledger as rl
from .source_inventory import inventory

require = du.require

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def utcnow():
    return datetime.now(timezone.utc)

def existing(raw, now=None):
    require(raw is not None and len(raw)<=sn.MAX_BYTES, "previous snapshot absent or oversized")
    s=sn.validate(ps.decode(raw),now)
    require(s["status"]!="failed", "previous snapshot failed")
    require(s["llm_oss"] and all(any(f["value"] is not None for f in x["facts"].values())
                                 for x in s["comparison"]), "previous reviewed data absent")
    return s

def fetch_previous(path, now=None):
    raw=ps.fetch("snapshot.json",sn.MAX_BYTES)
    s=existing(raw,now)
    require(ps.fetch("health.json",4096) is None,"connectivity marker present")
    with Path(path).open("xb") as dest: dest.write(raw)
    return {"sha256":digest(raw),"bytes":len(raw),"generated_at":s["generated_at"]}

def assert_unchanged(path,now=None):
    saved=Path(path).read_bytes()
    existing(saved,now)
    current=ps.fetch("snapshot.json",sn.MAX_BYTES)
    existing(current,now)
    require(saved==current,"public generation changed during build")

def check_enrichment(bundle,incoming):
    r=bundle["enrichment"]
    require(r["model"]==LIMITS["model"],"unapproved model")
    for k,limit in (("attempted_api_calls",LIMITS["max_api_calls"]),
                    ("request_bytes",LIMITS["max_input_request_bytes"]),
                    ("retry_attempts",2)):
        require(type(r[k]) is int and 0<=r[k]<=limit,"enrichment budget")
    require(r["max_output_tokens_per_request"]==LIMITS["max_output_tokens_per_request"],"output budget")
    # Quota, credentials, invalid response and unsupported model errors stop
    # publication even if some earlier requests happened to succeed.
    require(r["stop_reason"] in (None,"budget_limit","http_502","http_503","http_504"),"unsafe API stop; keep previous")
    n=r["coverage"]["news"]
    reviews=r["news_review"]
    require(type(n["input"]) is int and type(n["processed"]) is int and
            0<=n["processed"]<=n["input"] and n["processed"]==len(reviews) and
            n["unprocessed"]==n["input"]-n["processed"],"news coverage mismatch")
    # Distinguish valid empty collection from no usable AI response.
    if n["input"]:
        require(any(x["decision"] in ("include","exclude") for x in reviews),
                "no conclusive news reviews; keep previous")
    else:
        require(any(w["status"]=="no_update" for w in incoming["widget"].values()),
                "no confirmed news collection; keep previous")
    if r["stop_reason"] in ("http_502","http_503","http_504"):
        require(bool(reviews),"API unavailable; keep previous")

def preserve_values(previous,result):
    # Defense in depth: no new comparison/model values or plan/model identities.
    a,b=list(du.input_facts(previous)),list(du.input_facts(result))
    require(len(a)==len(b),"reviewed fact inventory changed")
    for old,new in zip(a,b):
        require(old["value"]==new["value"],"reviewed value changed")
        if old["value"] is not None:
            require(all(old[k]==new[k] for k in ("source_ids","checked_at","conditions")),"review evidence changed")
    require([x["model_id"] for x in previous["llm_oss"]]==[x["model_id"] for x in result["llm_oss"]],"model identity changed")
    require([[p["plan_id"] for p in x["plans"]] for x in previous["comparison"]]==
            [[p["plan_id"] for p in x["plans"]] for x in result["comparison"]],"plan identity changed")

def bound_articles(s):
    if len(s["articles"])<=40:return
    keep=set(s["daily_ids"]+s["weekly_ids"])
    keep.update(w["article_id"] for w in s["widget"].values() if w["article_id"])
    ranked=sorted(s["articles"].values(),key=lambda a:(a["importance"]=="high",a["published_at"],a["id"]),reverse=True)
    for a in ranked:
        if len(keep)>=40:break
        keep.add(a["id"])
    s["articles"]={i:a for i,a in s["articles"].items() if i in keep}
    coverage={c:"partial" if w["status"]!="unconfirmed" else "unconfirmed" for c,w in s["widget"].items()}
    s["daily_ids"],s["weekly_ids"],s["widget"]=sn.select(s["articles"],sn.ts(s["window_end"]),coverage)

def refresh(previous,bundle,now=None,approvals=None):
    now=now or utcnow()
    existing(sn.encode(previous),now)
    incoming,_=sa.preview(bundle,now)
    require(now-sn.ts(incoming["window_end"])<=timedelta(hours=2),"collection too old")
    expected={r["group"]+":"+r["source_id"]:r["url"] for r in inventory()}
    require(set(incoming["sources"])==set(expected) and all(incoming["sources"][i]["url"]==u for i,u in expected.items()),"source inventory")
    check_enrichment(bundle,incoming)
    updated,delta=du.update(previous,incoming,now)
    require(delta["mode"]=="partial_update" and not delta["preserved_previous"],"no usable update; keep previous")
    preserve_values(previous,updated)
    delta["review_approvals"]=rl.apply(previous,updated,approvals or [])
    bound_articles(updated)
    sn.validate(updated,now)
    return updated,delta

def prepare(previous_path,review_dir,site_dir,now=None):
    now=now or utcnow()
    require(Path(previous_path).stat().st_size<=sn.MAX_BYTES,"previous too large")
    previous=existing(Path(previous_path).read_bytes(),now)
    bundle=du.read_json(Path(review_dir)/"enriched-review-bundle.json",20_000_000)
    s,d=refresh(previous,bundle,now,approvals=rl.load())
    dest=Path(site_dir)
    dest.mkdir(exist_ok=False)
    sn.write_atomic(dest/"snapshot.json",s,now)
    (dest/"index.html").write_text(ps.INDEX,encoding="utf-8")
    require(sorted(x.name for x in dest.iterdir())==["index.html","snapshot.json"] and
            all(x.is_file() and not x.is_symlink() for x in dest.iterdir()),"public artifact allowlist")
    raw=(dest/"snapshot.json").read_bytes()
    return {"sha256":digest(raw),"bytes":len(raw),"status":s["status"],"generated_at":s["generated_at"],
            "previous_generated_at":previous["generated_at"],"articles":len(s["articles"]),
            "daily":len(s["daily_ids"]),"weekly":len(s["weekly_ids"]),
            "widgets":sum(w["article_id"] is not None for w in s["widget"].values()),
            "comparison_values":sum(f["value"] is not None for x in s["comparison"] for f in x["facts"].values()),
            "verified_fields":sum(f["status"]=="verified" for x in s["comparison"] for f in x["facts"].values()),
            "comparison_states":dict(Counter(f["status"] for x in s["comparison"] for f in x["facts"].values())),
            "prices":sum(p["amount"]["value"] is not None for x in s["comparison"] for p in x["plans"]),
            "models":len(s["llm_oss"]),"source_changes":dict(Counter(d["source_changes"].values())),
            "candidate_models":len(d["candidate_review"]["models"]),"candidate_benchmarks":d["candidate_review"]["benchmarks"],
            "article_conflicts":d["article_conflicts"],"review_approvals":d["review_approvals"]}

def verify_once(expected_hash,expected_size,now=None):
    require(re.fullmatch("[a-f0-9]{64}",expected_hash) and type(expected_size) is int and
            0<expected_size<=sn.MAX_BYTES,"expected metadata")
    raw=ps.fetch("snapshot.json",sn.MAX_BYTES)
    existing(raw,now)
    require(len(raw)==expected_size and digest(raw)==expected_hash,"deployed bytes mismatch")
    require(ps.fetch("health.json",4096) is None,"unexpected connectivity marker")

def main():
    args=sys.argv[1:]
    if len(args)==2 and args[0]=="fetch":
        print("REFRESH_PREVIOUS "+json.dumps(fetch_previous(args[1]),sort_keys=True))
    elif len(args)==2 and args[0]=="unchanged":
        assert_unchanged(args[1])
        print("REFRESH_PREDEPLOY_PASS previous_unchanged")
    elif len(args)==4 and args[0]=="prepare":
        print("REFRESH_REPORT "+json.dumps(prepare(*args[1:]),sort_keys=True))
        print("REFRESH_READY")
    elif len(args)==3 and args[0]=="verify":
        for attempt in range(8):
            try:
                verify_once(args[1],int(args[2]))
                print("REFRESH_PUBLISH_PASS status=200 checksum=matched")
                break
            except (ValueError,URLError,TimeoutError,UnicodeError,TypeError,KeyError):
                if attempt==7:raise SystemExit("REFRESH_VERIFY_TIMEOUT: inspect deployment before any retry") from None
                time.sleep(20)
    else:raise SystemExit("usage: fetch PREVIOUS | unchanged PREVIOUS | prepare PREVIOUS REVIEW SITE | verify SHA256 SIZE")

if __name__=="__main__":main()
