import json
import hashlib
import math
from collections import Counter
import re
import time
from datetime import date,datetime,timezone,timedelta
from urllib.parse import urlencode
from urllib.error import HTTPError,URLError
from .collect import SOURCES,DATASET,ARENA_CONFIGS,MAX_BYTES,fetch_chain,allowed,FetchBlocked,norm

DATASET_URL="https://huggingface.co/datasets/"+DATASET
LICENSE_URL="https://creativecommons.org/licenses/by/4.0/"
META_URL="https://huggingface.co/api/datasets/"+DATASET
# Third-party results are link-only unless the applicable score-data licence is validated.
LINK_ONLY=(
    ("Artificial Analysis","https://artificialanalysis.ai/data-api","free_api_internal_use_only"),
    ("Epoch AI","https://epoch.ai/benchmarks/use-this-data","source_specific_license_and_export_pending"),
    ("SWE-bench","https://www.swebench.com/verified","result_license_and_harness_conditions_pending"),
)
def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()

def model_candidates(provider,text):
    found=[]
    if provider=="openai":
        # Vendor-selected flagship list only; don't treat document read date as release date.
        section=re.search(r"(?ms)^## Flagship models\s*$(.*?)(?=^## |\Z)",text)
        if section:
            for name,ident in re.findall(r"(?m)^-\s+\[([^\]\n]+)\]\(/api/docs/models/([a-z0-9.-]+)\.md\)",section.group(1)):
                found.append((ident,name,"vendor_flagship"))
    elif provider=="claude":
        # Use the model API-ID row only, not Bedrock or Foundry aliases.
        for line in text.splitlines():
            if re.match(r"^\|\s*(?:\*\*)?Claude API ID(?:\*\*)?\s*\|",line,re.I):
                for ident in re.findall(r"`(claude-[a-z0-9.-]+)`",line):
                    found.append((ident,ident,"vendor_api_id"))
    elif provider=="gemini":
        for ident in re.findall(r"(?im)^\s*[-*]\s+\*Model code\*\s+`(gemini-[a-z0-9.-]+)`",text):
            found.append((ident,ident,"vendor_catalog"))
    seen=set();out=[]
    for ident,name,kind in found:
        if ident in seen or len(ident)>100 or len(name)>100:
            continue
        seen.add(ident)
        out.append({"provider":provider,"model_id":ident,"display_name":name,
                    "catalog_kind":kind,"release_date":None,"account_access":"unverified",
                    "status":"review_required"})
    return out[:15],len(out)>15

def verified_license(meta):
    if not isinstance(meta,dict) or meta.get("id")!=DATASET or meta.get("private") is not False or meta.get("gated") not in (False,None):
        return False
    card=meta.get("cardData") or {}
    if not isinstance(card,dict):
        return False
    declared=card.get("license")
    tags=meta.get("tags") or []
    if not isinstance(tags,list):
        return False
    tagged={t for t in tags if isinstance(t,str) and t.startswith("license:")}
    if declared is not None:
        return declared=="cc-by-4.0" and (not tagged or tagged=={"license:cc-by-4.0"})
    return tagged=={"license:cc-by-4.0"}

def rows_url(config):
    if config not in ARENA_CONFIGS:
        raise ValueError("config")
    return "https://datasets-server.huggingface.co/rows?"+urlencode({"dataset":DATASET,"config":config,"split":"latest","offset":"0","length":"100"})

def numeric(value):
    if type(value) not in (float,int):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False

def vote_count(value):
    # HF text uses float64 counts whereas webdev uses int64.
    # Only exactly integral, positive, safely representable values can become int.
    if not numeric(value) or value<=0 or value>2**53-1:
        return None
    if type(value) is float and not value.is_integer():
        return None
    return int(value)

def plain_id(v,limit=120):
    return isinstance(v,str) and 0<len(v)<=limit and not any(ord(c)<32 or ord(c)==127 for c in v)

def parse_rows(payload,config,today):
    if config not in ARENA_CONFIGS or not isinstance(payload,dict):
        raise ValueError("shape")
    rows=payload.get("rows")
    if not isinstance(rows,list) or len(rows)>100:
        raise ValueError("row bounds")
    result=[];rejected=Counter();seen=set()
    vote_types=Counter()
    for wrapper in rows:
        r=wrapper.get("row") if isinstance(wrapper,dict) else None
        if not isinstance(r,dict):
            rejected["row_shape"]+=1;continue
        model,org,category,published=(r.get(k) for k in ("model_name","organization","category","leaderboard_publish_date"))
        rating,lower,upper,votes=(r.get(k) for k in ("rating","rating_lower","rating_upper","vote_count"))
        vote_types[type(votes).__name__ if type(votes) in (int,float,str,bool,type(None)) else "other"]+=1
        try:
            dt=date.fromisoformat(published)
        except (TypeError,ValueError):
            rejected["date_format"]+=1;continue
        if dt.isoformat()!=published or dt>today:
            rejected["date_bounds"]+=1;continue
        if not all(plain_id(x) for x in (model,org,category)):
            rejected["identity"]+=1;continue
        if not all(numeric(x) for x in (rating,lower,upper)) or not 0<lower<=rating<=upper:
            rejected["rating_or_ci"]+=1;continue
        votes=vote_count(votes)
        if votes is None:
            rejected["vote_count"]+=1;continue
        key=(config,category,published,model,org)
        if key in seen:
            rejected["duplicate"]+=1;continue
        seen.add(key)
        result.append({"benchmark":"Arena","subset":config,"category":category,"published_date":published,
                       "measurement_date":None,"model_name":model,"organization":org,
                       "metric":"arena_rating","unit":"rating_points","rating":rating,"rating_lower":lower,
                       "rating_upper":upper,"vote_count":votes,"source":DATASET_URL,
                       "data_license":"CC-BY-4.0","license_url":LICENSE_URL,"attribution":"Arena Team / Arena.ai",
                       "status":"review_required","conditions":"same_subset_category_publication_only"})
    total=payload.get("num_rows_total")
    invalid=sum(rejected.values())
    complete=type(total) is int and total==len(rows) and invalid==0
    return result,{"sampled":len(rows),"valid":len(result),"invalid":invalid,"reported_total":total if type(total) is int else None,"complete":complete,"rejected_reasons":dict(rejected),"vote_json_types":dict(vote_types)}

def groups(records):
    out={}
    for r in records:
        # No merging dates, variants, categories, benchmark families or metric types.
        key=tuple(r[k] for k in ("benchmark","subset","category","published_date","metric","unit","conditions"))
        out.setdefault(key,[]).append(r)
    return out

def read_json(raw,mime):
    if mime not in ("application/json","text/json"):
        raise ValueError("json MIME")
    return json.loads(raw)

def main():
    catalog=[];statuses=[]
    for sid,provider,url in SOURCES:
        state={"source":sid,"url":url,"status":"unavailable"}
        try:
            time.sleep(1)
            raw,mime,final,hops=fetch_chain(sid,url,MAX_BYTES,check_robots=allowed)
            if mime not in ("text/plain","text/markdown","text/x-markdown"):
                raise FetchBlocked("markdown_unavailable")
            text=raw.decode("utf-8-sig")
            rows,capped=model_candidates(provider,text)
            catalog.extend(rows)
            state.update(status="fetched",final_url=final,models=len(rows),capped=capped,
                         checked_at=datetime.now(timezone.utc).isoformat(),document_hash=digest(text))
        except FetchBlocked as exc:
            state["status"]=str(exc)
        except HTTPError as exc:
            state["status"]="http_"+str(exc.code)
        except (URLError,TimeoutError,ValueError,UnicodeError):
            pass
        statuses.append(state)
        print("MODEL_SOURCE "+json.dumps(state,ensure_ascii=False))
    for r in catalog:
        print("MODEL_CANDIDATE "+json.dumps(r,ensure_ascii=False))
    approved=False
    try:
        raw,mime,_,_=fetch_chain("arena_metadata",META_URL,MAX_BYTES,check_robots=allowed)
        approved=verified_license(read_json(raw,mime))
    except (HTTPError,URLError,TimeoutError,ValueError,UnicodeError):
        pass
    print("ARENA_LICENSE_CHECK", "cc-by-4.0" if approved else "unverified_no_scores")
    arena_rows=[];arena_status=[]
    if approved:
        for config in ARENA_CONFIGS:
            state={"subset":config,"status":"unavailable","source":DATASET_URL}
            try:
                time.sleep(1)
                raw,mime,_,_=fetch_chain("arena_rows",rows_url(config),MAX_BYTES,check_robots=allowed)
                parsed,stats=parse_rows(read_json(raw,mime),config,datetime.now(timezone.utc).date())
                state.update(status="fetched",**stats)
                arena_rows.extend(parsed)
            except FetchBlocked as exc:
                state["status"]=str(exc)
            except HTTPError as exc:
                state["status"]="http_"+str(exc.code)
            except (URLError,TimeoutError,ValueError,UnicodeError):
                pass
            arena_status.append(state)
            print("ARENA_SOURCE "+json.dumps(state,ensure_ascii=False))
    for key,rows in groups(arena_rows).items():
        if len({(r["model_name"],r["organization"]) for r in rows})<2:
            continue
        print("BENCHMARK_GROUP "+json.dumps({"subset":key[1],"category":key[2],"published_date":key[3],
             "metric":key[4],"rows":len(rows),"status":"review_required","measurement_date":None},ensure_ascii=False))
        # Only show a small, deterministic sample for review, not a new leaderboard or rank.
        overall=[r for r in rows if r["category"]=="overall"]
        if overall:
            for r in sorted(overall,key=lambda r:(r["organization"],r["model_name"]))[:5]:
                print("BENCHMARK_CANDIDATE "+json.dumps(r,ensure_ascii=False))
    for name,url,reason in LINK_ONLY:
        print("LINK_ONLY "+json.dumps({"name":name,"url":url,"reason":reason}))
    if not any(s["status"]=="fetched" for s in statuses) and not any(s["status"]=="fetched" for s in arena_status):
        raise SystemExit("FAIL: no model or benchmark sources fetched")
    with open("benchmark-probe-result.json","w",encoding="utf-8") as f:
        json.dump({"status":"review_required","catalog":catalog,"sources":statuses,"arena_sources":arena_status,
                   "arena_license_verified":approved,"benchmark_candidates":arena_rows,
                   "attribution":"Arena Team / Arena.ai, CC BY 4.0","link_only":LINK_ONLY},f,ensure_ascii=False)
    print("BENCHMARK_POC_PASS",len(catalog),len(arena_rows),len(groups(arena_rows)))
    print("INFERENCE_API_CALLS 0")
if __name__=="__main__":
    main()
