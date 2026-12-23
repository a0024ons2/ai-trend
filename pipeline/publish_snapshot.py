"""Explicit one-time production publication; never used by review-only probes."""
import copy
import hashlib
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler
from uuid import uuid4
from . import snapshot as sn, reviewed_baseline as rb, diff_update as du
from .snapshot_adapter import no_duplicates
from .source_inventory import inventory

BASE = "https://a0024ons2.github.io/ai-trend/"
PROBE_RUN = "51288698704"
PROBE_SHA = "4199763df27a5a35eb56f2500763006132d955dc"
INDEX = """<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>生成AIトレンド調査</title></head>
<body style="font-family:system-ui,sans-serif;max-width:42rem;margin:3rem auto;padding:0 1rem;line-height:1.7">
<h1>生成AIトレンド調査</h1>
<p>アプリ用の最新データを配信しています。</p>
<p><a href="snapshot.json">配信用JSON（schema v1）</a></p>
<p>ニュースはAIによる要約を含みます。比較情報は項目ごとの確認日時・状態をご確認ください。未確認、部分取得、取得失敗があり得るため、詳細は公式情報を参照してください。</p>
</body></html>"""

def require(ok, reason):
    if not ok:
        raise sn.Invalid(reason)

def initial_snapshot(incoming, *, confirmed=False, now=None):
    now = now or datetime.now(timezone.utc)
    require(confirmed is True, "explicit initial authorization required")
    sn.validate(incoming, now)
    baseline = rb.build(now)
    old = baseline["snapshot"]
    checked = sn.ts(baseline["reviewed_at"])
    require(now - checked <= timedelta(hours=24), "reviewed seed too old")
    window = sn.ts(incoming["window_end"])
    require(checked < window <= now and now - window <= timedelta(hours=2), "fresh collection required")
    require(incoming["status"] != "failed", "failed collection")
    expected = {r["group"]+":"+r["source_id"]:r["url"] for r in inventory()}
    require(set(incoming["sources"]) == set(expected), "inventory coverage")
    require(all(incoming["sources"][k]["url"]==v for k,v in expected.items()), "inventory URL")
    require(all(f["value"] is None and f["status"] in ("unknown","needs_review","not_applicable")
                for f in du.input_facts(incoming)), "unreviewed candidate value")
    require(incoming["articles"] and all(a["summary_origin"]=="ai" and
            all(incoming["sources"][i]["status"]=="ok" for i in a["source_ids"])
            for a in incoming["articles"].values()), "no accepted current news")
    r = copy.deepcopy(incoming)
    changes = du.source_changes(old["sources"],incoming["sources"])
    # Keep the actual manual review timestamp and null hash. A successful
    # automatic fetch is not evidence that the reviewed value is still current.
    for sid, source in old["sources"].items():
        current = incoming["sources"].get(sid)
        preserved = copy.deepcopy(source)
        if current and current["status"] != "ok":
            preserved["status"] = current["status"]
            preserved["checked_at"] = current["checked_at"]
        r["sources"][sid] = preserved
    r["comparison"] = copy.deepcopy(old["comparison"])
    r["llm_oss"] = copy.deepcopy(old["llm_oss"])
    for f in du.input_facts(r):
        if f["status"]=="verified" and any(changes[i]=="unavailable" for i in f["source_ids"]):
            f["status"]="stale"
    require(all(any(f["status"]=="verified" for f in x["facts"].values())
                for x in r["comparison"]), "at least one verified field per service required")
    # Retain all selected articles, including category-specific widget items,
    # then fill the remaining slots with the highest ranked weekly candidates.
    if len(r["articles"]) > 40:
        keep = set(r["daily_ids"] + r["weekly_ids"])
        keep.update(w["article_id"] for w in r["widget"].values() if w["article_id"])
        ranked = sorted(r["articles"].values(),key=lambda a:(a["importance"]=="high",a["published_at"],a["id"]),reverse=True)
        for a in ranked:
            if len(keep)>=40: break
            keep.add(a["id"])
        r["articles"] = {i:a for i,a in r["articles"].items() if i in keep}
        coverage = {c:"partial" if w["status"]!="unconfirmed" else "unconfirmed" for c,w in r["widget"].items()}
        r["daily_ids"],r["weekly_ids"],r["widget"]=sn.select(r["articles"],window,coverage)
    r["status"]="partial"
    return sn.merge(None,r,initial=True,reviewed=True,now=now)[0]

def prepare(review_dir, output_dir, *, confirmed=False, now=None):
    now = now or datetime.now(timezone.utc)
    incoming=du.read_json(Path(review_dir)/"snapshot-preview.json",sn.MAX_BYTES)
    s=initial_snapshot(incoming,confirmed=confirmed,now=now)
    dest=Path(output_dir)
    dest.mkdir(exist_ok=False)
    sn.write_atomic(dest/"snapshot.json",s,now)
    (dest/"index.html").write_text(INDEX,encoding="utf-8")
    require(sorted(p.name for p in dest.iterdir())==["index.html","snapshot.json"] and
            all(p.is_file() and not p.is_symlink() for p in dest.iterdir()),"public artifact allowlist")
    raw=(dest/"snapshot.json").read_bytes()
    return {"sha256":hashlib.sha256(raw).hexdigest(),"bytes":len(raw),"status":s["status"],
            "articles":len(s["articles"]),"daily":len(s["daily_ids"]),"weekly":len(s["weekly_ids"]),
            "widgets":sum(w["article_id"] is not None for w in s["widget"].values()),
            "sources":len(s["sources"]),"services":len(s["comparison"]),"models":len(s["llm_oss"]),
            "verified_fields":sum(f["status"]=="verified" for x in s["comparison"] for f in x["facts"].values()),
            "stale_fields":sum(f["status"]=="stale" for x in s["comparison"] for f in x["facts"].values())}

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args): return None

def fetch(path, limit):
    require(path in ("health.json","snapshot.json"),"public path")
    req=Request(BASE+path+"?check="+uuid4().hex,headers={"Cache-Control":"no-cache","Accept":"application/json"})
    try:
        with build_opener(NoRedirect()).open(req,timeout=15) as response:
            require(response.status==200 and response.headers.get_content_type()=="application/json","unexpected Pages response")
            raw=response.read(limit+1)
            require(len(raw)<=limit,"Pages response too large")
            return raw
    except HTTPError as e:
        if e.code==404:return None
        raise sn.Invalid("Pages HTTP "+str(e.code)) from None

def decode(raw):
    return json.loads(raw.decode("utf-8"),object_pairs_hook=no_duplicates,
                      parse_constant=lambda _: (_ for _ in ()).throw(sn.Invalid("nonfinite")))

def preflight(now=None):
    now=now or datetime.now(timezone.utc)
    require(fetch("snapshot.json",sn.MAX_BYTES) is None,"existing snapshot: initial overwrite prohibited")
    raw=fetch("health.json",4096)
    require(raw is not None,"verified connectivity marker absent")
    h=decode(raw)
    require(isinstance(h,dict) and set(h)=={"mode","production_data","run_id","revision","checked_at"} and
            h["mode"]=="connection_probe" and h["production_data"] is False and
            h["run_id"]==PROBE_RUN and h["revision"]==PROBE_SHA,"unexpected connectivity marker")
    require(sn.ts(h["checked_at"])<=now,"marker future")

def verify_once(expected_hash,expected_size,now=None):
    require(re.fullmatch("[a-f0-9]{64}",expected_hash) is not None and
            type(expected_size) is int and 0<expected_size<=sn.MAX_BYTES,"invalid expected metadata")
    raw=fetch("snapshot.json",sn.MAX_BYTES)
    require(raw is not None and len(raw)==expected_size and hashlib.sha256(raw).hexdigest()==expected_hash,
            "published bytes do not match")
    s=sn.validate(decode(raw),now)
    require(s["status"]!="failed" and s["articles"] and
            all(any(f["status"]=="verified" for f in x["facts"].values()) for x in s["comparison"]),
            "invalid initial content")
    require(fetch("health.json",4096) is None,"old probe marker still present")

def main():
    args=sys.argv[1:]
    if args==["preflight"]:
        preflight()
        print("INITIAL_PREFLIGHT_PASS connectivity_only")
    elif len(args)==4 and args[0]=="prepare" and args[3]=="--confirm-initial":
        result=prepare(args[1],args[2],confirmed=True)
        print("INITIAL_PUBLISH_REPORT "+json.dumps(result,sort_keys=True))
        print("INITIAL_PUBLISH_READY")
    elif len(args)==3 and args[0]=="verify":
        for attempt in range(8):
            try:
                verify_once(args[1],int(args[2]))
                print("INITIAL_PUBLISH_PASS status=200 checksum=matched")
                print("SNAPSHOT_URL "+BASE+"snapshot.json")
                break
            except (ValueError,URLError,TimeoutError,UnicodeError,TypeError,KeyError):
                if attempt==7:raise SystemExit("INITIAL_VERIFY_TIMEOUT: inspect deployment; do not rerun initial mode") from None
                time.sleep(20)
    else:
        raise SystemExit("usage: preflight | prepare REVIEW_DIR NEW_SITE_DIR --confirm-initial | verify SHA256 SIZE")

if __name__=="__main__":main()
