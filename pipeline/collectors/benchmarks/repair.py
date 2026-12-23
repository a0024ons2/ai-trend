import hashlib
import json
import re
import time
from datetime import datetime,timezone
from urllib.error import HTTPError,URLError
from .collect import MAX_BYTES,fetch_chain,allowed,FetchBlocked,parse_html,norm
from .benchmark import META_URL,DATASET_URL,ARENA_CONFIGS,verified_license,read_json,rows_url,parse_rows,groups,LINK_ONLY

MUSE_URL="https://about.fb.com/news/2026/10/introducing-muse-wonder-models/"
GROK_URL="https://docs.grok.com/developers/models.md"

def output(marker,data):
    print(marker+" "+json.dumps(data,ensure_ascii=True,sort_keys=True))
def timestamp():
    return datetime.now(timezone.utc).isoformat()

def muse_candidates(blocks):
    if not isinstance(blocks,list):
        raise ValueError("blocks")
    # Match specific model names and phrases in the announcement. No extrapolation
    # to the current account, region, latest model or commercial terms.
    visible=norm(" ".join(blocks))
    names=[n for n in ("Muse Wonder","Muse Wonder Full")
           if re.search(r"(?<![\w.-])"+re.escape(n)+r"(?![\w.-])",visible,re.I)]
    headline=bool(re.search(r"introducing Muse Wonder and Muse Wonder Full",visible,re.I))
    if not headline:
        return {"models":[],"announcement_detected":False,"api_mention":False,"subscriber_mention":False,
                "status":"review_required"}
    return {"models":names,"announcement_detected":True,
            "api_mention":bool(re.search(r"\bMeta Model API\b",visible,re.I)),
            "subscriber_mention":bool(re.search(r"\bMuse Code subscribers\b",visible,re.I)),
            "scope":"dated_announcement_not_current_entitlement",
            "availability_now":"unverified","free_tier":"unverified","license":"unverified",
            "latest_model":"unverified","status":"review_required"}

def grok_candidates(text):
    # Parse only the Text API Pricing table, preserving original context-tier label.
    # The documents may change: don't parse other tables or invent missing tiers.
    match=re.search(r"(?ms)^### Text API Pricing\s*$(.*?)(?=^#{1,6} |\Z)",text)
    if not match:
        return []
    lines=match.group(1).splitlines()
    expected=["Model","Context","Input / 1M tokens","Cached input / 1M tokens","Output / 1M tokens"]
    header_seen=False;seen=set();out=[]
    for line in lines:
        if not line.strip().startswith("|") or not line.strip().endswith("|"):
            continue
        cells=[c.strip() for c in line.strip()[1:-1].split("|")]
        if cells==expected:
            header_seen=True;continue
        if not header_seen or len(cells)!=5:
            continue
        m=re.fullmatch(r"(grok-[a-z0-9][a-z0-9.-]{0,60})(?: \((<|≥) ([1-9][0-9]{0,5})k prompt tokens\))?",cells[0])
        if not m or not re.fullmatch(r"[1-9][0-9]{0,5}[kM]",cells[1]):
            continue
        if not all(re.fullmatch(r"\$[0-9]{1,5}\.\d{2,4}",v) for v in cells[2:]):
            continue
        ident,op,threshold=m.groups()
        key=(ident,op,threshold)
        if key in seen:
            # Ambiguous duplicate rows are not resolved by picking a price.
            return []
        seen.add(key)
        out.append({"model_id":ident,"prompt_threshold_operator":op,"prompt_threshold_tokens":int(threshold)*1000 if threshold else None,
                    "context_label":cells[1],"currency":"USD","unit":"per_million_tokens",
                    "input_price":cells[2][1:],"cached_input_price":cells[3][1:],"output_price":cells[4][1:],
                    "account_availability":"unverified","free_tier":"unverified","status":"review_required",
                    "source":GROK_URL})
        if len(out)>50:
            return []
    return out

def error_status(exc):
    if isinstance(exc,FetchBlocked):
        # FetchBlocked messages are fixed internal reasons, never server responses.
        return str(exc)
    if isinstance(exc,HTTPError):
        return "http_"+str(exc.code)
    return type(exc).__name__

def run(fetch=fetch_chain,robots=allowed,sleep=time.sleep):
    states=[];rows=[];documents={};license_ok=False
    state={"source_id":"arena_metadata","status":"unavailable"}
    try:
        raw,mime,_,_=fetch("arena_metadata",META_URL,MAX_BYTES,check_robots=robots)
        license_ok=verified_license(read_json(raw,mime))
        state["status"]="license_verified" if license_ok else "license_unverified"
    except (HTTPError,URLError,TimeoutError,ValueError,OSError) as exc:
        state["status"]=error_status(exc)
    states.append(state);output("REPAIR_SOURCE",state)
    for config in ARENA_CONFIGS:
        state={"source_id":"arena_"+config,"subset":config,"status":"not_fetched_license_unverified","source":DATASET_URL}
        if license_ok:
            try:
                sleep(0.6)
                raw,mime,_,_=fetch("arena_rows",rows_url(config),MAX_BYTES,check_robots=robots)
                parsed,stats=parse_rows(read_json(raw,mime),config,datetime.now(timezone.utc).date())
                rows.extend(parsed)
                state.update(status="fetched" if parsed else "fetched_no_valid_rows",**stats)
            except (HTTPError,URLError,TimeoutError,ValueError,OSError) as exc:
                state["status"]=error_status(exc)
        state["checked_at"]=timestamp()
        states.append(state);output("REPAIR_SOURCE",state)
    for key,group in groups(rows).items():
        output("REPAIR_BENCHMARK_GROUP",{"subset":key[1],"category":key[2],"published_date":key[3],
                                         "metric":key[4],"rows":len(group),"measurement_date":None})
    for sid,url in (("muse_news",MUSE_URL),("grok_models",GROK_URL)):
        state={"source_id":sid,"source":url,"status":"unavailable"}
        try:
            sleep(0.6)
            raw,mime,final,_=fetch(sid,url,MAX_BYTES,check_robots=robots)
            if sid=="muse_news":
                if mime!="text/html":
                    raise ValueError("HTML expected")
                result=muse_candidates(parse_html(raw))
                count=len(result["models"])
            else:
                if mime not in ("text/plain","text/markdown","text/x-markdown"):
                    raise ValueError("markdown expected")
                result=grok_candidates(raw.decode("utf-8-sig"))
                count=len(result)
            state.update(status="fetched" if count else "fetched_no_target",
                         candidates=count,document_hash=hashlib.sha256(raw).hexdigest(),final_url=final)
            documents[sid]=result
            output("REPAIR_DOCUMENT_CANDIDATE",{"source_id":sid,"result":result})
        except (HTTPError,URLError,TimeoutError,ValueError,OSError) as exc:
            state["status"]=error_status(exc)
        state["checked_at"]=timestamp();states.append(state);output("REPAIR_SOURCE",state)
    return {"sources":states,"arena_license_verified":license_ok,"benchmark_candidates":rows,
            "documents":documents,"status":"review_required","link_only":LINK_ONLY,"inference_api_calls":0}

def main():
    r=run()
    with open("repair-probe-result.json","w",encoding="utf-8") as f:
        json.dump(r,f,ensure_ascii=True,indent=2)
    counts={s["source_id"]:s.get("valid",s.get("candidates",0)) for s in r["sources"]}
    output("REPAIR_COVERAGE",counts)
    print("INFERENCE_API_CALLS 0")
    if all(counts.get(k,0)>0 for k in ("arena_text","arena_webdev","muse_news","grok_models")):
        print("REPAIR_POC_PASS")
    else:
        # Partial data is evidence but not success for all targeted repairs.
        print("REPAIR_POC_PARTIAL")
if __name__=="__main__":
    main()
