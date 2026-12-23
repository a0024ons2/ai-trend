"""Convert a review bundle to a non-publishable snapshot preview."""
import hashlib
import json
import re
import sys
from datetime import datetime,timedelta,timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from . import snapshot as sn
from .source_inventory import inventory
from .collect import JOBS
from .collectors.news.collect import SOURCES as NEWS_SOURCES,canonical
from .collectors.oss.sources import MODELS
from .collectors.features.collect import SOURCES as FEATURE_SOURCES

NEWS_MAP={sid:(category,hosts) for sid,category,url,hosts in NEWS_SOURCES}
SECTION_GROUP={name:("benchmarks" if name=="benchmarks_and_llms" else name) for name in JOBS}
PRODUCT_NAMES={"chatgpt":"ChatGPT","claude":"Claude","gemini":"Gemini","microsoft_copilot":"Microsoft Copilot","github_copilot":"GitHub Copilot"}
FIELDS={"chat":"CMP-04","projects":"CMP-05","code":"CMP-06","media":"CMP-07","integrations":"CMP-08","limits":"CMP-03"}
PROVIDER_SERVICE={"openai":"chatgpt","anthropic":"claude","claude":"claude","google":"gemini","gemini":"gemini","microsoft_copilot":"microsoft_copilot","github_copilot":"github_copilot"}
def require(condition,reason):
    if not condition:raise sn.Invalid(reason)
def time_value(value):
    require(isinstance(value,str),"missing timestamp")
    try:
        t=datetime.fromisoformat(value.replace("Z","+00:00"))
        require(t.tzinfo is not None,"timestamp timezone")
        return t.astimezone(timezone.utc)
    except (ValueError,TypeError,OverflowError):raise sn.Invalid("timestamp")
def norm_time(value,limit):
    t=time_value(value)
    require(t<=limit,"future source")
    return sn.stamp(t)
def data_for(bundle,section):
    s=bundle["sections"][section]
    require(isinstance(s,dict) and s.get("status") in ("collected","partial","failed"),"section status")
    if s["status"]=="failed":return {}
    d=s.get("data")
    require(isinstance(d,dict),"section data")
    return d
def rows(obj,key):
    v=obj.get(key,[])
    require(isinstance(v,list) and len(v)<=2000 and all(isinstance(x,dict) for x in v),"record list")
    return v
def source_key(group,sid):return group+":"+sid

def source_records(bundle,generated,window):
    result={}
    expected={(r["group"],r["source_id"]):r["url"] for r in inventory()}
    for section,group in SECTION_GROUP.items():
        d=data_for(bundle,section)
        actual={}
        for row in rows(d,"results" if section in ("prices","api") else "sources"):
            sid=row.get("source_id",row.get("source"))
            require(isinstance(sid,str) and (group,sid) in expected and sid not in actual,"source identity")
            actual[sid]=row
        for (g,sid),url in expected.items():
            if g!=group:continue
            raw=actual.get(sid,{})
            state=raw.get("status")
            status="ok" if state in ("ok","fetched","license_verified") else "partial" if state in ("fetched_no_target_marker","fetched_no_target","fetched_no_valid_rows") else "failed"
            # URLs are the fixed original source URLs, not untrusted redirects.
            checked=norm_time(raw["checked_at"],generated) if raw.get("checked_at") else sn.stamp(window if group=="news" else time_value(bundle["generated_at"]))
            doc_hash=raw.get("document_hash",raw.get("visible_sha256"))
            if not isinstance(doc_hash,str) or not re.fullmatch(r"[a-f0-9]{64}",doc_hash):doc_hash=None
            category=NEWS_MAP[sid][0] if group=="news" else None
            kind="news" if group=="news" else "model" if group in ("oss","model_catalog") else "benchmark" if group=="benchmarks" and sid.startswith("arena_") else "model" if group=="benchmarks" else "comparison"
            result[source_key(group,sid)]={"url":url,"kind":kind,"category":category,"status":status,
                "checked_at":checked,"last_success_at":checked if status=="ok" else None,"document_hash":doc_hash if status=="ok" else None}
    return result

def review_fact(sids,sources):
    ids=sorted({i for i in sids if i in sources and sources[i]["status"]=="ok"})
    return sn.fact(status="needs_review",source_ids=ids,checked_at=max(sources[i]["checked_at"] for i in ids)) if ids else sn.fact()

def news_articles(bundle,sources,window):
    news=data_for(bundle,"news")
    records=rows(news,"records")
    raw={}
    for r in records:
        i=r.get("id")
        require(isinstance(i,str) and i not in raw,"duplicate news input")
        require(r.get("source") in NEWS_MAP and NEWS_MAP[r["source"]][0]==r.get("category"),"news input category")
        raw[i]=r
    enr=bundle.get("enrichment",{})
    require(isinstance(enr,dict) and enr.get("publishable") is False and enr.get("status")=="review_required","review enrichment required")
    articles={};seen=set();complete={c:True for c in sn.CATEGORIES}
    for cat in sn.CATEGORIES:
        relevant=[r for r in rows(news,"sources") if r.get("category")==cat]
        if not relevant or any(s["status"]!="ok" for s in sources.values() if s["category"]==cat) or any(r.get("status")!="ok" or r.get("truncated") or r.get("invalid") or r.get("undated") or r.get("selected",0)<r.get("unique",0) for r in relevant):
            complete[cat]=False
    for r in rows(enr,"news_review"):
        ident=r.get("id")
        require(isinstance(ident,str) and ident in raw and ident not in seen,"news review ID")
        seen.add(ident);original=raw[ident]
        for k in ("source","category","url","published_at"):
            require(r.get(k)==original.get(k),"news review evidence changed")
        cat=original["category"];sid=original["source"]
        require(sid in NEWS_MAP and NEWS_MAP[sid][0]==cat,"news category")
        key=source_key("news",sid)
        if r.get("decision")=="review":complete[cat]=False
        if r.get("decision")!="include" or r.get("relevant") is not True or r.get("importance") not in ("high","medium"):continue
        require(sources[key]["status"]=="ok","news source unavailable")
        url=original["url"];parsed=urlsplit(url)
        sn.safe_url(urlunsplit(parsed._replace(fragment="")))
        require(parsed.hostname in NEWS_MAP[sid][1],"news host")
        url=canonical(url);sn.safe_url(url)
        t=time_value(original["published_at"]).replace(microsecond=0)
        if not window-timedelta(days=7)<t<=window:
            complete[cat]=False
            continue
        summary=r.get("summary_ja")
        require(isinstance(summary,str) and 1<=len(summary)<=180 and re.search(r"[ぁ-ゖァ-ヺ一-龯]",summary),"summary format")
        # The enrichment result does not contain a separate title translation.
        # Label a short display title as a summary, not a translated headline.
        a_id=sn.article_id(url)
        article={"id":a_id,"category":cat,"title_ja":"要約："+summary[:130],"summary_ja":summary,
                 "published_at":sn.stamp(t),"date_precision":"timestamp","importance":r["importance"],
                 "source_ids":[key],"url":url,"summary_origin":"ai"}
        if a_id in articles:
            require(articles[a_id]["category"]==cat,"cross-category duplicate")
            continue
        articles[a_id]=article
    for i,r in raw.items():
        if i not in seen:complete[r["category"]]=False
    coverage={c:("complete" if complete[c] else "partial" if any(x["status"]=="ok" and x["category"]==c for x in sources.values()) else "unconfirmed") for c in sn.CATEGORIES}
    return articles,coverage

def comparisons(bundle,sources):
    result={s:{"service_id":s,"name":PRODUCT_NAMES[s],"facts":{k:sn.fact() for k in sn.CMP},"plans":[],"benchmarks":[]} for s in sn.SERVICES}
    refs={s:{k:[] for k in sn.CMP} for s in sn.SERVICES}
    for row in rows(data_for(bundle,"prices"),"results"):
        sid=row.get("source")
        service="claude" if sid=="claude_pro_help" else sid
        if service in result and (row.get("candidates") or row.get("conditional_candidates")):
            refs[service]["CMP-02"].append(source_key("prices",sid))
    feature_sources={sid:service for sid,service,url in FEATURE_SOURCES}
    original={}
    for row in rows(data_for(bundle,"features"),"records"):
        ident=row.get("id")
        require(isinstance(ident,str) and ident not in original,"feature input ID")
        require(row.get("source") in feature_sources and feature_sources[row["source"]]==row.get("service") and row.get("field") in FIELDS,"feature input evidence")
        require(isinstance(row.get("excerpt"),str) and hashlib.sha256(row["excerpt"].encode()).hexdigest()==row.get("evidence_hash"),"feature hash")
        original[ident]=row
    seen=set()
    for row in rows(bundle["enrichment"],"feature_review"):
        ident=row.get("id")
        require(isinstance(ident,str) and ident in original and ident not in seen,"feature review ID")
        seen.add(ident)
        require(all(row.get(k)==original[ident].get(k) for k in ("source","service","field","evidence_hash")),"feature review evidence changed")
        service=row["service"];field=FIELDS[row["field"]]
        refs[service][field].append(source_key("features",row["source"]))
    for row in rows(data_for(bundle,"api"),"results"):
        service=PROVIDER_SERVICE.get(row.get("provider"))
        if service in result and (row.get("price_candidates") or row.get("condition_candidates")):
            refs[service]["CMP-09"].append(source_key("api",row["source"]))
    for row in rows(data_for(bundle,"model_catalog"),"sources"):
        service=PROVIDER_SERVICE.get(row.get("provider"))
        if service in result and row.get("models",0)>0:
            refs[service]["CMP-01"].append(source_key("model_catalog",row["source"]))
    bench=data_for(bundle,"benchmarks_and_llms");count=0
    if bench.get("arena_license_verified") is True:
        for row in rows(bench,"benchmark_candidates"):
            service=PROVIDER_SERVICE.get(str(row.get("organization","")).lower())
            if service not in result or len(result[service]["benchmarks"])>=10:continue
            if row.get("subset") not in ("text","webdev") or row.get("data_license")!="CC-BY-4.0":continue
            key=source_key("benchmarks","arena_"+row["subset"])
            f=review_fact([key],sources)
            if f["status"]=="unknown":continue
            # No measured date in this data; do not show a numeric comparison.
            b={"model":row["model_name"],"version":None,"task":row["subset"]+"/"+row["category"],
                "metric":"arena_rating","value":f,"unit":"rating_points","dataset":"Arena leaderboard",
                "evaluation_conditions":"同じサブセット・カテゴリ・公開日のみ。測定日未確認。",
                "measurement_date":None,"publication_date":row.get("published_date"),
                "data_license":"CC-BY-4.0","attribution":"Arena Team / Arena.ai"}
            result[service]["benchmarks"].append(b);count+=1;refs[service]["CMP-10"].append(key)
    for service,x in result.items():
        x["facts"]={k:review_fact(v,sources) for k,v in refs[service].items()}
    return list(result.values()),count

def models(bundle,sources):
    result={}
    def add(provider,name,key,license_candidate=False):
        require(isinstance(provider,str) and 0<len(provider)<=100 and isinstance(name,str) and 0<len(name)<=100,"model identity")
        require(key in sources and sources[key]["status"]=="ok","model source")
        ident="m_"+hashlib.sha256((provider+"\0"+name).encode()).hexdigest()[:24]
        f=review_fact([key],sources)
        if ident not in result:
            facts={k:sn.fact() for k in sn.OSS}
            facts["OSS-01"]=f;facts["OSS-02"]=f
            if license_candidate:facts["OSS-07"]=f
            result[ident]={"model_id":ident,"family":provider,"version":name,"release_date":None,"facts":facts,
                           "license_id":f if license_candidate else sn.fact(),"license_url":None,
                           "local_execution":sn.fact(),"api":sn.fact(),"benchmarks":[]}
    expected={repo:(sid,provider) for sid,provider,repo in MODELS}
    for row in rows(data_for(bundle,"oss"),"models"):
        repo=row.get("model_id")
        require(repo in expected,"unregistered model")
        sid,provider=expected[repo]
        require(row.get("provider")==provider,"model provider")
        add(provider,repo.split("/",1)[1],source_key("oss",sid),bool(row.get("license_declared")))
    docs=data_for(bundle,"benchmarks_and_llms").get("documents",{})
    require(isinstance(docs,dict),"documents")
    muse=docs.get("muse_news",{});grok=docs.get("grok_models",[])
    require(isinstance(muse,dict) and isinstance(grok,list),"model documents")
    require(isinstance(muse.get("models",[]),list),"Muse records")
    for name in muse.get("models",[]):
        require(name in ("Muse Wonder","Muse Wonder Full"),"Muse identity")
        add("Meta Muse",name,"benchmarks:muse_news")
    for row in grok:
        require(isinstance(row,dict),"Grok record")
        name=row.get("model_id")
        require(isinstance(name,str) and re.fullmatch(r"grok-[a-z0-9][a-z0-9.-]{0,60}",name),"Grok identity")
        add("Grok",name,"benchmarks:grok_models")
    return list(result.values())

def preview(bundle,now=None):
    generated=now or datetime.now(timezone.utc)
    require(bundle.get("integration_schema_version")==1 and bundle.get("publishable") is False,"review bundle only")
    require(bundle.get("status")=="review_only" and set(bundle.get("sections",{}))==set(JOBS),"bundle coverage")
    require(time_value(bundle["generated_at"])<=generated,"bundle future")
    news=data_for(bundle,"news")
    window=time_value(news.get("as_of",bundle["generated_at"]))
    require(window<=generated,"future window")
    window=window.replace(microsecond=0)
    sources=source_records(bundle,generated,window)
    require(any(s["status"]=="ok" for s in sources.values()),"no successful sources")
    articles,coverage=news_articles(bundle,sources,window)
    daily,weekly,widget=sn.select(articles,window,coverage)
    comparison,bench_count=comparisons(bundle,sources)
    s={"schema_version":1,"generated_at":sn.stamp(generated),"window_end":sn.stamp(window),"status":"partial",
       "sources":sources,"articles":articles,"daily_ids":daily,"weekly_ids":weekly,"widget":widget,
       "comparison":comparison,"llm_oss":models(bundle,sources)}
    sn.validate(s,generated)
    report={"publishable":False,"reason":"reviewed_initial_baseline_missing","articles":len(articles),"daily":len(daily),"weekly":len(weekly),
            "widget_count":sum(w["article_id"] is not None for w in widget.values()),"services":len(comparison),"models":len(s["llm_oss"]),
            "benchmark_review_placeholders":bench_count,"verified_comparison_values":0,"source_count":len(sources),"bytes":len(sn.encode(s))}
    return s,report

def no_duplicates(items):
    out={}
    for k,v in items:
        require(k not in out,"duplicate JSON key")
        out[k]=v
    return out
def main():
    if len(sys.argv)!=2:raise SystemExit("usage: python -m pipeline.snapshot_adapter REVIEW_DIRECTORY")
    root=Path(sys.argv[1]).resolve()
    p=root/"enriched-review-bundle.json";dest=root/"snapshot-preview.json"
    require(not dest.exists() and p.stat().st_size<=20_000_000,"preview file bounds")
    bundle=json.loads(p.read_text(encoding="utf-8"),object_pairs_hook=no_duplicates,parse_constant=lambda _: (_ for _ in ()).throw(sn.Invalid("nonfinite")))
    s,report=preview(bundle)
    sn.write_atomic(dest,s)
    print("SNAPSHOT_ADAPTER_REPORT "+json.dumps(report,sort_keys=True))
    print("SNAPSHOT_ADAPTER_PASS")
    print("PUBLISHABLE false")
if __name__=="__main__":main()
