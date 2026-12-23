import hashlib
import json
import re
import time
from datetime import datetime,timezone
from urllib.error import HTTPError, URLError
from .sources import MODELS,DOCUMENTS
from .collect import MAX_BYTES,fetch_chain,allowed,FetchBlocked,parse_html,norm

def iso_timestamp(value):
    if not isinstance(value,str) or len(value)>40:
        return None
    try:
        dt=datetime.fromisoformat(value.replace("Z","+00:00"))
        if dt.tzinfo is None or dt>datetime.now(timezone.utc):
            return None
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None

def safe_token(value):
    return value if isinstance(value,str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,79}",value) else None

def license_metadata(meta):
    card=meta.get("cardData")
    tags=meta.get("tags")
    if card is not None and not isinstance(card,dict):
        return None,"invalid"
    if tags is not None and not isinstance(tags,list):
        return None,"invalid"
    declared=(card or {}).get("license")
    tagged={t[8:] for t in (tags or []) if isinstance(t,str) and t.startswith("license:")}
    if declared is not None and safe_token(declared) is None:
        return None,"invalid"
    if any(safe_token(t) is None for t in tagged):
        return None,"invalid"
    if len(tagged)>1 or (declared and tagged and tagged!={declared}):
        return None,"conflicting"
    if declared:
        return declared,"card_metadata"
    if tagged:
        return next(iter(tagged)),"tag_only"
    return None,"not_declared"

WEIGHT_EXTENSIONS=(".safetensors",".gguf",".bin",".pth",".pt")
def model_candidate(meta,provider,repo):
    if not isinstance(meta,dict) or meta.get("id")!=repo or meta.get("private") is not False:
        raise ValueError("unexpected_model_or_visibility")
    gated=meta.get("gated")
    access=("public_ungated" if gated is False else "approval_or_terms_required" if gated in ("auto","manual") else "unknown")
    files=meta.get("siblings")
    valid_files=isinstance(files,list) and len(files)<=10000
    names=[x.get("rfilename") for x in files if isinstance(x,dict) and isinstance(x.get("rfilename"),str)] if valid_files else []
    valid_files=valid_files and len(names)==len(files)
    # A file-name signal alone does not prove download access, full weights or runnability.
    count=sum(n.lower().endswith(WEIGHT_EXTENSIONS) for n in names) if valid_files else None
    license_id,license_status=license_metadata(meta)
    card=meta.get("cardData") if isinstance(meta.get("cardData"),dict) else {}
    index=card.get("model-index")
    task=safe_token(meta.get("pipeline_tag"))
    library=safe_token(meta.get("library_name"))
    return {
        "provider":provider,"model_id":repo,"source":"https://huggingface.co/"+repo,
        "metadata_source":"https://huggingface.co/api/models/"+repo,
        "release_date":None,"repository_created_at":iso_timestamp(meta.get("createdAt")),
        "repository_modified_at":iso_timestamp(meta.get("lastModified")),
        "latest_version_verified":False,
        "task_metadata":task,"library_metadata":library,
        "weight_filename_count":count,"weight_access_metadata":access,
        "distribution_signal":"weight_files_listed" if count else "unconfirmed",
        "license_declared":license_id,"license_metadata_status":license_status,
        "license_document_listed":any(n.lower().split("/")[-1] in ("license","license.md","license.txt","license-llama4") for n in names) if valid_files else None,
        "commercial_use":"unverified","oss_definition":"unverified",
        "local_execution":"unverified","free_service":"unverified","api_access":"unverified",
        "benchmark_metadata_present":bool(index) if isinstance(index,list) else None,
        "benchmark_scores":[],"status":"review_required"
    }

CONDITIONS={
    "free_mention":r"\bfree\b",
    "pricing_mention":r"\b(?:pricing|price|billing|billed)\b",
    "quota_mention":r"\b(?:quota|limit|credits)\b",
    "region_mention":r"\b(?:regions?|regional|singapore|beijing)\b",
    "api_mention":r"\bapi\b",
    "preview_mention":r"\bpreview\b",
    "license_mention":r"\blicen[cs]e\b",
    "local_mention":r"\b(?:local|self-hosted|on-device)\b",
}
def document_candidate(blocks,provider,url,markers):
    visible=norm(" ".join(blocks))
    if not visible or len(visible)<30:
        raise ValueError("empty_or_short_document")
    matched=[m for m in markers if re.search(r"(?<![\w.-])"+re.escape(m)+r"(?![\w.-])",visible,re.I)]
    conditions=[key for key,pattern in CONDITIONS.items() if re.search(pattern,visible,re.I)]
    return {"provider":provider,"source":url,"matched_names":matched,
            "page_condition_signals":conditions,"scope":"page_only_not_model_or_plan_specific",
            "free_service":"unverified","api_access":"unverified","commercial_use":"unverified",
            "local_execution":"unverified","latest_version_verified":False,
            "release_date":None,"status":"review_required"}

def log(marker,obj):
    print(marker+" "+json.dumps(obj,ensure_ascii=True,sort_keys=True))

def probe(fetch=fetch_chain,robots=allowed,sleep=time.sleep):
    reports=[];models=[];docs=[]
    for key,provider,repo in MODELS:
        url="https://huggingface.co/api/models/"+repo
        entry={"source_id":key,"provider":provider,"url":url}
        try:
            raw,mime,final,_=fetch(key,url,MAX_BYTES,check_robots=robots)
            if mime!="application/json":
                raise ValueError("non_json")
            item=model_candidate(json.loads(raw),provider,repo)
            models.append(item)
            entry.update(status="fetched",document_hash=hashlib.sha256(raw).hexdigest())
            log("OSS_MODEL_CANDIDATE",item)
        except (HTTPError,URLError,TimeoutError,ValueError,OSError) as exc:
            entry.update(status="unavailable",error_type=type(exc).__name__)
            if isinstance(exc,HTTPError): entry["http_status"]=exc.code
        entry["checked_at"]=datetime.now(timezone.utc).isoformat()
        reports.append(entry);log("OSS_SOURCE",entry);sleep(0.6)
    for key,provider,url,hosts,markers in DOCUMENTS:
        entry={"source_id":key,"provider":provider,"url":url}
        try:
            raw,mime,final,_=fetch(key,url,MAX_BYTES,check_robots=robots)
            if mime=="text/html":
                blocks=parse_html(raw)
            elif mime in ("text/plain","text/markdown"):
                blocks=raw.decode("utf-8-sig").splitlines()
            else:
                raise ValueError("unexpected_mime")
            item=document_candidate(blocks,provider,url,markers)
            docs.append(item)
            entry.update(status="fetched" if item["matched_names"] else "fetched_no_target_marker",
                         document_hash=hashlib.sha256(raw).hexdigest())
            log("LLM_DOCUMENT_CANDIDATE",item)
        except (HTTPError,URLError,TimeoutError,ValueError,OSError) as exc:
            entry.update(status="unavailable",error_type=type(exc).__name__)
            if isinstance(exc,HTTPError): entry["http_status"]=exc.code
        entry["checked_at"]=datetime.now(timezone.utc).isoformat()
        reports.append(entry);log("OSS_SOURCE",entry);sleep(0.6)
    return {"sources":reports,"models":models,"documents":docs,"scope":"bounded_probe_not_publication",
            "inference_api_calls":0}

def main():
    result=probe()
    with open("oss-probe-result.json","w",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=True,indent=2)
    m=result["models"];d=result["documents"]
    statuses={x["source_id"]:x["status"] for x in result["sources"]}
    log("OSS_COVERAGE",{"model_candidates":len(m),"document_candidates":len(d),
        "documents_with_target":sum(bool(x["matched_names"]) for x in d),
        "sources_fetched":sum(v.startswith("fetched") for v in statuses.values()),
        "sources_total":len(statuses),"providers_with_model_metadata":sorted({x["provider"] for x in m}),
        "providers_with_document_markers":sorted({x["provider"] for x in d if x["matched_names"]}),
        "license_declarations":sum(x["license_declared"] is not None for x in m),
        "fully_verified_commercial_conditions":0,"fully_verified_benchmarks":0})
    print("INFERENCE_API_CALLS 0")
    if not m:
        raise SystemExit("OSS_POC_NO_MODEL_METADATA")
    print("OSS_POC_PASS",len(m),sum(bool(x["matched_names"]) for x in d))

if __name__=="__main__":
    main()
