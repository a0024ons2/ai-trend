"""Snapshot v1 contract PoC. No network or publication."""
import copy
import hashlib
import json
import math
import os
import re
import tempfile
from datetime import datetime,timedelta,timezone,date
from pathlib import Path
from urllib.parse import urlsplit

CATEGORIES=("gpt","claude","gemini","copilot","llm_oss")
SERVICES=("chatgpt","claude","gemini","microsoft_copilot","github_copilot")
CMP=tuple("CMP-%02d"%i for i in range(1,12))
OSS=tuple("OSS-%02d"%i for i in range(1,9))
from .configuration import LIMITS
MAX_BYTES=LIMITS['snapshot_max_bytes']
FACT_STATES=("verified","unknown","needs_review","stale","not_applicable")
class Invalid(ValueError): pass

def string(n=300): return {"type":"string","minLength":1,"maxLength":n}
def nullable(s): return {"anyOf":[s,{"type":"null"}]}
def enum(*v): return {"enum":list(v)}
def obj(props): return {"type":"object","properties":props,"required":list(props),"additionalProperties":False}
def arr(item,n=100): return {"type":"array","items":item,"maxItems":n}
def mapping(item,n=1000): return {"type":"object","additionalProperties":item,"maxProperties":n}
def ref(name): return {"$ref":"#/$defs/"+name}
ID={"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$"}
ARTICLE_ID={"type":"string","pattern":"^a_[a-f0-9]{24}$"}
TIME={"type":"string","pattern":"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"}
DAY={"type":"string","pattern":"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"}
URL={"type":"string","minLength":9,"maxLength":1500,"pattern":"^https://"}
SOURCE=obj({"url":URL,"kind":enum("news","comparison","model","benchmark"),"category":nullable(enum(*CATEGORIES)),
            "status":enum("ok","partial","failed"),"checked_at":TIME,"last_success_at":nullable(TIME),
            "document_hash":nullable({"type":"string","pattern":"^[a-f0-9]{64}$"})})
FACT=obj({"value":{"type":["string","number","boolean","null"],"maxLength":500},
          "status":enum(*FACT_STATES),"source_ids":arr(ID,20),"checked_at":nullable(TIME),
          "conditions":nullable(string(400))})
ARTICLE=obj({"id":ARTICLE_ID,"category":enum(*CATEGORIES),"title_ja":string(150),"summary_ja":string(240),
             "published_at":TIME,"date_precision":enum("timestamp"),"importance":enum("high","medium"),
             "source_ids":arr(ID,10),"url":URL,"summary_origin":enum("ai","manual")})
PLAN=obj({"plan_id":ID,"region":nullable(string(100)),"currency":nullable({"type":"string","pattern":"^[A-Z]{3}$"}),
          "tax":enum("included","excluded","unknown","not_applicable"),"billing_cycle":enum("monthly","yearly","usage","free","unknown"),
          "amount":ref("fact"),"conditions":nullable(string(400))})
BENCH=obj({"model":string(120),"version":nullable(string(100)),"task":string(120),"metric":string(100),
           "value":ref("fact"),"unit":string(80),"dataset":string(100),"evaluation_conditions":nullable(string(400)),
           "measurement_date":nullable(DAY),"publication_date":nullable(DAY),"data_license":nullable(string(80)),
           "attribution":nullable(string(200))})
COMPARISON=obj({"service_id":enum(*SERVICES),"name":string(100),"plans":arr(ref("plan"),30),
                "facts":obj({k:ref("fact") for k in CMP}),"benchmarks":arr(ref("benchmark"),100)})
LLM=obj({"model_id":ID,"family":string(100),"version":nullable(string(100)),"release_date":nullable(DAY),
         "facts":obj({k:ref("fact") for k in OSS}),"license_id":ref("fact"),"license_url":nullable(URL),
         "local_execution":ref("fact"),"api":ref("fact"),"benchmarks":arr(ref("benchmark"),100)})
WIDGET=obj({"article_id":nullable(ARTICLE_ID),"status":enum("ok","no_update","partial","unconfirmed")})
SCHEMA={"$schema":"https://json-schema.org/draft/2020-12/schema",
        "$defs":{"source":SOURCE,"fact":FACT,"article":ARTICLE,"plan":PLAN,"benchmark":BENCH,"comparison":COMPARISON,"llm":LLM,"widget":WIDGET},
        **obj({"schema_version":{"const":1},"generated_at":TIME,"window_end":TIME,"status":enum("ok","partial","failed"),
               "sources":mapping(ref("source"),200),"articles":mapping(ref("article"),200),
               "daily_ids":arr(ARTICLE_ID,LIMITS["daily_max"]),"weekly_ids":arr(ARTICLE_ID,LIMITS["weekly_max"]),
               "widget":obj({c:ref("widget") for c in CATEGORIES}),"comparison":arr(ref("comparison"),5),"llm_oss":arr(ref("llm"),100)})}

def shape(v,s):
    # Implements only the closed schema subset used above; unknown rules never silently ignored.
    if "$ref" in s: return shape(v,SCHEMA["$defs"][s["$ref"].split("/")[-1]])
    if "anyOf" in s:
        for branch in s["anyOf"]:
            try: shape(v,branch);return
            except Invalid: pass
        raise Invalid("anyOf")
    if "const" in s and (type(v)!=type(s["const"]) or v!=s["const"]): raise Invalid("const")
    if "enum" in s and not any(type(v)==type(e) and v==e for e in s["enum"]): raise Invalid("enum")
    t=s.get("type")
    types=t if isinstance(t,list) else [t] if t else []
    checks={"object":lambda:type(v) is dict,"array":lambda:type(v) is list,"string":lambda:type(v) is str,
            "number":lambda:type(v) in (int,float) and math.isfinite(v),"boolean":lambda:type(v) is bool,"null":lambda:v is None}
    if types and not any(checks[k]() for k in types): raise Invalid("type")
    if isinstance(v,str):
        if not s.get("minLength",0)<=len(v)<=s.get("maxLength",10**9): raise Invalid("string bounds")
        if "pattern" in s and not re.search(s["pattern"],v): raise Invalid("pattern")
        if any(ord(c)<32 or ord(c)==127 for c in v): raise Invalid("control character")
    if isinstance(v,list):
        if len(v)>s.get("maxItems",10**9): raise Invalid("array bounds")
        if "items" in s:
            for row in v: shape(row,s["items"])
    if isinstance(v,dict):
        if len(v)>s.get("maxProperties",10**9): raise Invalid("object bounds")
        p=s.get("properties",{})
        if not set(s.get("required",[]))<=set(v): raise Invalid("required fields")
        for k,item in v.items():
            if k in p: shape(item,p[k])
            elif s.get("additionalProperties") is False: raise Invalid("unexpected field")
            elif isinstance(s.get("additionalProperties"),dict): shape(item,s["additionalProperties"])

def ts(v):
    try:
        t=datetime.strptime(v,"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        if stamp(t)!=v: raise ValueError()
        return t
    except (ValueError,TypeError): raise Invalid("timestamp")
def stamp(t): return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def valid_day(v,limit):
    if v is None:return
    try:
        d=date.fromisoformat(v)
        if d.isoformat()!=v or d>limit.date(): raise ValueError()
    except (ValueError,TypeError): raise Invalid("date")
def safe_url(v):
    try:
        p=urlsplit(v)
        if p.scheme!="https" or not p.hostname or p.username or p.password or p.port not in (None,443) or p.fragment or "\\" in v or any(c.isspace() for c in v):
            raise Invalid("URL")
    except ValueError: raise Invalid("URL")
    # Only public-looking DNS links; real publisher allowlists are upstream.
    if "." not in p.hostname or re.fullmatch(r"[0-9.]+",p.hostname) or ":" in p.hostname or p.hostname.endswith((".local",".internal",".localhost")):
        raise Invalid("URL host")
    return v

def article_id(url): return "a_"+hashlib.sha256(safe_url(url).encode()).hexdigest()[:24]
def source_refs(ids,sources):
    if len(set(ids))!=len(ids) or any(i not in sources for i in ids): raise Invalid("source reference")
def fact_check(f,sources,limit):
    source_refs(f["source_ids"],sources)
    if f["checked_at"] and ts(f["checked_at"])>limit: raise Invalid("fact future")
    if f["status"] in ("unknown","not_applicable") and f["value"] is not None: raise Invalid("unknown value")
    if f["status"] in ("verified","stale") and (f["value"] is None or not f["source_ids"] or not f["checked_at"]):
        raise Invalid("fact evidence missing")
    if f["status"]=="verified" and any(sources[i]["status"]!="ok" for i in f["source_ids"]):
        raise Invalid("unavailable verified source")

def metrics_check(rows,sources,limit):
    for b in rows:
        fact_check(b["value"],sources,limit)
        valid_day(b["measurement_date"],limit);valid_day(b["publication_date"],limit)
        if b["value"]["status"]=="verified" and (not b["version"] or not b["measurement_date"] or not b["evaluation_conditions"] or not b["data_license"] or not b["attribution"]):
            raise Invalid("benchmark comparison conditions")
        if b["value"]["value"] is not None and type(b["value"]["value"]) not in (int,float):
            raise Invalid("benchmark number")

def encode(v):
    try: raw=json.dumps(v,ensure_ascii=False,allow_nan=False,separators=(",",":"),sort_keys=True).encode("utf-8")
    except (ValueError,TypeError,UnicodeError): raise Invalid("JSON encoding")
    if len(raw)>MAX_BYTES: raise Invalid("snapshot size")
    return raw

def select(articles,window,coverage):
    ordered=sorted(articles.values(),key=lambda r:(r["importance"]=="high",r["published_at"],r["id"]),reverse=True)
    daily=[r for r in ordered if window-timedelta(hours=24)<ts(r["published_at"])<=window]
    weekly=[r for r in ordered if window-timedelta(days=7)<ts(r["published_at"])<=window]
    widget={}
    for cat in CATEGORIES:
        rep=next((r["id"] for r in daily if r["category"]==cat),None)
        c=coverage[cat]
        widget[cat]={"article_id":rep,"status":("ok" if rep else "no_update") if c=="complete" else ("partial" if rep or c=="partial" else "unconfirmed")}
    return [r["id"] for r in daily[:LIMITS['daily_max']]],[r["id"] for r in weekly[:LIMITS['weekly_max']]],widget

def validate(s,now=None):
    encode(s);shape(s,SCHEMA)
    now=now or datetime.now(timezone.utc)
    generated=ts(s["generated_at"]);window=ts(s["window_end"])
    if not window<=generated<=now: raise Invalid("future/order")
    sources=s["sources"]
    for sid,src in sources.items():
        shape(sid,ID);safe_url(src["url"])
        checked=ts(src["checked_at"])
        if checked>generated: raise Invalid("source future")
        if src["last_success_at"] and ts(src["last_success_at"])>checked: raise Invalid("source chronology")
        if src["status"]=="ok" and not src["last_success_at"]: raise Invalid("source success missing")
    if s["status"]=="ok" and any(src["status"]!="ok" for src in sources.values()): raise Invalid("overall status")
    articles=s["articles"]
    for k,a in articles.items():
        source_refs(a["source_ids"],sources)
        if not a["source_ids"] or a["id"]!=k or article_id(a["url"])!=k: raise Invalid("article identity")
        if not window-timedelta(days=7)<ts(a["published_at"])<=window: raise Invalid("article window")
        if any(sources[i]["kind"]!="news" or sources[i]["category"]!=a["category"] for i in a["source_ids"]):
            raise Invalid("article source category")
    for key,hours in (("daily_ids",24),("weekly_ids",168)):
        ids=s[key]
        if len(set(ids))!=len(ids) or any(i not in articles or not window-timedelta(hours=hours)<ts(articles[i]["published_at"])<=window for i in ids):
            raise Invalid("selected IDs")
    for cat,w in s["widget"].items():
        i=w["article_id"]
        if i is not None and (i not in articles or articles[i]["category"]!=cat or ts(articles[i]["published_at"])<=window-timedelta(hours=24)):
            raise Invalid("widget reference")
        if (w["status"]=="ok" and i is None) or (w["status"] in ("no_update","unconfirmed") and i is not None):
            raise Invalid("widget status")
        if w["status"] in ("ok","no_update") and (not any(x["kind"]=="news" and x["category"]==cat for x in sources.values()) or any(x["status"]!="ok" for x in sources.values() if x["kind"]=="news" and x["category"]==cat)):
            raise Invalid("widget completeness")
    coverage={c:("complete" if w["status"] in ("ok","no_update") else "partial" if w["status"]=="partial" else "unconfirmed") for c,w in s["widget"].items()}
    if select(articles,window,coverage)!=(s["daily_ids"],s["weekly_ids"],s["widget"]):
        raise Invalid("selection determinism")
    if {x["service_id"] for x in s["comparison"]}!=set(SERVICES) or len(s["comparison"])!=len(SERVICES): raise Invalid("service coverage")
    for x in s["comparison"]:
        for f in x["facts"].values(): fact_check(f,sources,generated)
        if len({p["plan_id"] for p in x["plans"]})!=len(x["plans"]):raise Invalid("duplicate plans")
        for p in x["plans"]:
            f=p["amount"];fact_check(f,sources,generated)
            if f["value"] is not None and (type(f["value"]) not in (int,float) or f["value"]<0):raise Invalid("price")
            if f["status"]=="verified" and (not p["region"] or not p["currency"] or p["billing_cycle"]=="unknown"):raise Invalid("price conditions")
        metrics_check(x["benchmarks"],sources,generated)
    if len({x["model_id"] for x in s["llm_oss"]})!=len(s["llm_oss"]):raise Invalid("model duplicate")
    for x in s["llm_oss"]:
        for f in [*x["facts"].values(),x["license_id"],x["local_execution"],x["api"]]:fact_check(f,sources,generated)
        valid_day(x["release_date"],generated)
        if x["license_url"]:safe_url(x["license_url"])
        metrics_check(x["benchmarks"],sources,generated)
    return s

def fact(value=None,status="unknown",source_ids=None,checked_at=None,conditions=None):
    return {"value":value,"status":status,"source_ids":source_ids or [],"checked_at":checked_at,"conditions":conditions}

def merge_fact(old,new,sources,reviewed):
    if new and new["status"]=="verified" and reviewed:
        return copy.deepcopy(new)
    if old and old["value"] is not None and old["status"] in ("verified","stale","needs_review"):
        saved=copy.deepcopy(old)
        if any(sources[i]["status"]!="ok" for i in old["source_ids"]):
            saved["status"]="stale"
        elif saved["status"]=="verified" or (new and new["status"] in ("needs_review","verified")):
            saved["status"]="needs_review"
        return saved
    # Never copy an unreviewed candidate value into a new fact.
    return fact(status="needs_review" if new and new["status"] in ("needs_review","verified") else "unknown",
                source_ids=copy.deepcopy(new["source_ids"]) if new else [],
                checked_at=new["checked_at"] if new else None)

def bench_key(b):
    return tuple(b[k] for k in ("model","version","task","metric","unit","dataset","evaluation_conditions","measurement_date","publication_date","data_license"))
def merge_rows(old,new,key,fact_key,sources,reviewed):
    # Keep old rows if a new incomplete or unreviewed row cannot replace them.
    a={key(x):x for x in old};b={key(x):x for x in new};out=[]
    for k in dict.fromkeys([*a,*b]):
        prev=a.get(k);fresh=b.get(k)
        use_new=fresh and (not prev or (reviewed and fresh[fact_key]["status"]=="verified"))
        row=copy.deepcopy(fresh if use_new else prev)
        row[fact_key]=merge_fact(prev[fact_key] if prev else None,fresh[fact_key] if fresh else None,sources,reviewed)
        out.append(row)
    return out

def merge(previous,incoming,*,initial=False,reviewed=False,now=None):
    now=now or datetime.now(timezone.utc)
    validate(incoming,now)
    if previous is None:
        if not initial or not reviewed: raise Invalid("explicit reviewed seed required")
        if not any(f["status"]=="verified" for x in incoming["comparison"] for f in x["facts"].values()):
            raise Invalid("seed empty or unverified")
        if incoming["status"]=="failed" or not any(x["status"]=="ok" for x in incoming["sources"].values()):
            raise Invalid("seed failed")
        return copy.deepcopy(incoming),"initial"
    validate(previous,now)
    if initial: raise Invalid("initial with previous")
    if ts(incoming["window_end"])<=ts(previous["window_end"]) or ts(incoming["generated_at"])<ts(previous["generated_at"]):
        raise Invalid("non newer generation")
    if incoming["status"]=="failed" or not any(x["status"]=="ok" for x in incoming["sources"].values()):
        return copy.deepcopy(previous),"retain_previous"
    r=copy.deepcopy(incoming)
    sources=copy.deepcopy(previous["sources"])
    for sid,src in incoming["sources"].items():
        prior=sources.get(sid)
        s=copy.deepcopy(src)
        if prior and prior["url"]!=src["url"]: raise Invalid("source identity change")
        if prior and src["status"]!="ok":
            s["last_success_at"]=prior["last_success_at"];s["document_hash"]=prior["document_hash"]
        sources[sid]=s
    for sid in set(sources)-set(incoming["sources"]):
        sources[sid]["status"]="failed"
    r["sources"]=sources
    window=ts(r["window_end"])
    combined={**previous["articles"],**incoming["articles"]}
    r["articles"]={k:copy.deepcopy(v) for k,v in combined.items() if window-timedelta(days=7)<ts(v["published_at"])<=window}
    coverage={}
    for c,w in incoming["widget"].items():
        relevant=[s for s in sources.values() if s["kind"]=="news" and s["category"]==c]
        coverage[c]="complete" if w["status"] in ("ok","no_update") and relevant and all(s["status"]=="ok" for s in relevant) else "partial" if any(s["status"]=="ok" for s in relevant) else "unconfirmed"
    r["daily_ids"],r["weekly_ids"],r["widget"]=select(r["articles"],window,coverage)
    old_cmp={x["service_id"]:x for x in previous["comparison"]}
    for x in r["comparison"]:
        old=old_cmp[x["service_id"]]
        x["facts"]={k:merge_fact(old["facts"][k],x["facts"][k],sources,reviewed) for k in CMP}
        x["plans"]=merge_rows(old["plans"],x["plans"],lambda p:p["plan_id"],"amount",sources,reviewed)
        x["benchmarks"]=merge_rows(old["benchmarks"],x["benchmarks"],bench_key,"value",sources,reviewed)
    old_models={x["model_id"]:x for x in previous["llm_oss"]}
    new_models={x["model_id"]:x for x in r["llm_oss"]}
    models=[]
    for k in dict.fromkeys([*old_models,*new_models]):
        old=old_models.get(k);fresh=new_models.get(k)
        x=copy.deepcopy(fresh if reviewed or not old else old) if fresh else copy.deepcopy(old)
        if not old and not reviewed:
            x["version"]=None;x["release_date"]=None;x["license_url"]=None
        x["facts"]={f:merge_fact(old["facts"][f] if old else None,fresh["facts"][f] if fresh else None,sources,reviewed) for f in OSS}
        for f in ("license_id","local_execution","api"):
            x[f]=merge_fact(old[f] if old else None,fresh[f] if fresh else None,sources,reviewed)
        x["benchmarks"]=merge_rows(old["benchmarks"] if old else [],fresh["benchmarks"] if fresh else [],bench_key,"value",sources,reviewed)
        models.append(x)
    r["llm_oss"]=models
    # A partial update and review-required values are never advertised as fully verified.
    r["status"]="partial"
    return validate(r,now),"partial_update"

def write_atomic(path,s,now=None):
    validate(s,now);raw=encode(s);p=Path(path)
    fd,tmp=tempfile.mkstemp(prefix=".snapshot-",dir=p.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
