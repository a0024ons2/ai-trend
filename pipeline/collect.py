import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime,timezone
from pathlib import Path

from .configuration import ROOT,LIMITS
JOBS={
 "news":("news","collect","probe-input.json"),
 "prices":("prices","compare","comparison-probe-result.json"),
 "features":("features","collect","feature-input.json"),
 "api":("api","extract","api-probe-result.json"),
 "oss":("oss","oss","oss-probe-result.json"),
 "benchmarks_and_llms":("benchmarks","repair","repair-probe-result.json"),
 "model_catalog":("benchmarks","catalog_adapter","catalog-result.json"),
}
BACKLOG=[{"id":"oss-platform-watch","status":"deferred",
          "scope":"LibreChat and related AI integration platforms, local runtimes and agent frameworks"}]

def now():
    return datetime.now(timezone.utc).isoformat()
def list_of_dicts(obj,key):
    v=obj.get(key)
    if not isinstance(v,list) or len(v)>2000 or not all(isinstance(r,dict) for r in v):
        raise ValueError("list schema")
    return v
def sources_for(job,obj):
    return list_of_dicts(obj,"results" if job in ("prices","api") else "sources")
def count_for(job,obj):
    if job in ("news","features"):
        return len(list_of_dicts(obj,"records"))
    if job in ("prices","api"):
        keys=("candidates","conditional_candidates") if job=="prices" else ("price_candidates","condition_candidates")
        return sum(len(list_of_dicts(r,k)) for r in sources_for(job,obj) for k in keys if k in r)
    if job=="oss":
        return len(list_of_dicts(obj,"models"))+len(list_of_dicts(obj,"documents"))
    if job=="model_catalog":
        return len(list_of_dicts(obj,"catalog"))
    if job=="benchmarks_and_llms":
        d=obj.get("documents")
        if not isinstance(d,dict):
            raise ValueError("documents schema")
        muse=d.get("muse_news",{"models":[]})
        grok=d.get("grok_models",[])
        if not isinstance(muse,dict) or not isinstance(muse.get("models"),list) or not isinstance(grok,list):
            raise ValueError("document shape")
        rows=list_of_dicts(obj,"benchmark_candidates")
        if rows and obj.get("arena_license_verified") is not True:
            raise ValueError("unlicensed benchmark")
        return len(rows)+len(muse["models"])+len(grok)
    raise ValueError("unknown job")

def section(job,obj):
    if not isinstance(obj,dict):
        raise ValueError("object expected")
    rows=sources_for(job,obj)
    if not rows or any(not isinstance(r.get("status"),str) for r in rows):
        raise ValueError("source status schema")
    successful=sum(r["status"] in ("ok","fetched","license_verified") for r in rows)
    n=count_for(job,obj)
    # "collected" refers to acquisition only, never to fact verification.
    status="collected" if successful==len(rows) else "partial" if successful else "failed"
    if successful and not n and job!="news":
        status="partial"
    return {"status":status,"sources_total":len(rows),"sources_successful":successful,
            "candidate_count":n,"review_required":True,"data":obj}

def read_result(path):
    if not path.is_file() or path.stat().st_size>5_000_000:
        raise ValueError("result bounds")
    return json.loads(path.read_text(encoding="utf-8"),parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite")))

def execute(job,root):
    group,script,result=JOBS[job]
    cwd=root/job
    cwd.mkdir(exist_ok=False)
    # No inference API or secrets passed in this integration run.
    env={k:v for k,v in os.environ.items() if k in ("PATH","LANG","LC_ALL","HOME","TZ","SYSTEMROOT")}
    env["PYTHONDONTWRITEBYTECODE"]="1"
    env["PYTHONPATH"]=str(ROOT)
    try:
        p=subprocess.run([sys.executable,"-m","pipeline.collectors."+group+"."+script],cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=240)
        if p.returncode:
            return {"status":"failed","reason":"collector_exit","returncode":p.returncode,"review_required":True}
        return section(job,read_result(cwd/result))
    except (ValueError,OSError,subprocess.TimeoutExpired):
        return {"status":"failed","reason":"collector_result_or_timeout","review_required":True}

def bundle(sections):
    if set(sections)!=set(JOBS):
        raise ValueError("stage coverage")
    usable=sum(s.get("status") in ("collected","partial") for s in sections.values())
    return {"integration_schema_version":1,"generated_at":now(),"status":"review_only" if usable else "failed",
            "publishable":False,"inference_api_calls":0,"sections":sections,"deferred":BACKLOG}

def collect_review(root):
    root=Path(root).resolve()
    root.mkdir(exist_ok=False)
    sections={}
    for job in JOBS:
        sections[job]=execute(job,root)
        result=sections[job]
        print("COLLECTION_SECTION "+json.dumps({"section":job,**{k:v for k,v in result.items() if k!="data"}}),flush=True)
        if job=="news":
            counts=[{k:s.get(k) for k in ("source","category","status","daily_unique","daily_selected")}
                    for s in result.get("data",{}).get("sources",[])]
            print("NEWS_DAILY_SOURCE_COUNTS "+json.dumps(counts,sort_keys=True),flush=True)
    r=bundle(sections)
    (root/"review-bundle.json").write_text(json.dumps(r,ensure_ascii=True,allow_nan=False),encoding="utf-8")
    if r["status"]=="failed": raise SystemExit("NO_USABLE_SECTIONS")
    return r

def main():
    if len(sys.argv)!=2: raise SystemExit("usage: python -m pipeline.collect NEW_OUTPUT_DIRECTORY")
    collect_review(sys.argv[1])
    print("PUBLISHABLE false")

if __name__=="__main__":main()
