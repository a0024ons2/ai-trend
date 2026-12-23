import hashlib
import json
import re
import time
import unicodedata
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from urllib.robotparser import RobotFileParser
from urllib.parse import urlsplit, urljoin, parse_qsl

# URLs are fixed; do not fetch links from page content.
SOURCES = (
    ("chatgpt_plans","chatgpt","https://chatgpt.com/ja-JP/pricing/"),
    ("chatgpt_limits","chatgpt","https://help.openai.com/en/articles/20001625-understanding-chatgpt-and-codex-shared-usage-limits"),
    ("claude_plans","claude","https://claude.com/pricing"),
    ("claude_limits","claude","https://support.claude.com/en/articles/11647753-how-do-usage-and-length-limits-work"),
    ("gemini_plans","gemini","https://gemini.google/jp/subscriptions/?hl=ja"),
    ("gemini_one","gemini","https://one.google.com/intl/ALL_jp/about/google-ai-plans/"),
    ("gemini_limits","gemini","https://support.google.com/gemini/answer/16275805?hl=ja"),
    ("microsoft_plans","microsoft_copilot","https://www.microsoft.com/ja-jp/copilot/pricing/individuals"),
    ("microsoft_limits","microsoft_copilot","https://support.microsoft.com/ja-jp/microsoft-365-copilot/ai-credits-and-limits-for-microsoft-365-subscriptions"),
    ("github_plans","github_copilot","https://docs.github.com/en/copilot/get-started/plans"),
    ("github_limits","github_copilot","https://docs.github.com/en/copilot/concepts/billing-and-usage/individuals/billing"),
)
AGENT = "AITrendSourceProbe/0.1"
MAX_BYTES = 3_000_000
MAX_BLOCKS = 8000

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

OPENER = build_opener(NoRedirect())

# Explicit host + path policies. Redirects to authentication, unrelated pages or other hosts stop.
POLICY = {
    "chatgpt_plans":{"chatgpt.com":r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?pricing/?","openai.com":r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?chatgpt/pricing/?"},
    "chatgpt_limits":{"help.openai.com":r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?articles/20001625-understanding-chatgpt-and-codex-shared-usage-limits/?"},
    "claude_plans":{"claude.com":r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?pricing/?","www.claude.com":r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?pricing/?"},
    "claude_limits":{"support.claude.com":r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?articles/11647753-how-do-usage-and-length-limits-work/?"},
    "gemini_plans":{"gemini.google":r"/jp/subscriptions/?"},
    "gemini_one":{"one.google.com":r"/intl/ALL_jp/about/google-ai-plans/?"},
    "gemini_limits":{"support.google.com":r"/gemini/answer/16275805/?"},
    "microsoft_plans":{"www.microsoft.com":r"/ja-jp/copilot/pricing/individuals/?"},
    "microsoft_limits":{"support.microsoft.com":r"/(?:ja-jp|en-us)/microsoft-365-copilot/ai-credits-and-limits-for-microsoft-365-subscriptions/?"},
    "github_plans":{"docs.github.com":r"/en/copilot/get-started/plans/?"},
    "github_limits":{"docs.github.com":r"/en/copilot/concepts/billing-and-usage/individuals/billing/?"},
}
MAX_REDIRECTS = 3
REDIRECTS = {301,302,303,307,308}
SAFE_QUERY = {"hl","lang","locale"}

class FetchBlocked(ValueError):
    pass

def validate_url(source_id, url, robots=False):
    p = urlsplit(url)
    host_rules = POLICY[source_id]
    if p.scheme != "https" or p.hostname not in host_rules or p.username or p.password or p.port not in (None,443) or p.fragment:
        raise FetchBlocked("redirect_blocked")
    if any(ord(c)<32 or ord(c)==127 for c in url) or len(url)>1500 or "\\" in url:
        raise FetchBlocked("redirect_blocked")
    if robots:
        if p.path != "/robots.txt" or p.query:
            raise FetchBlocked("robots_redirect_blocked")
    else:
        if not re.fullmatch(host_rules[p.hostname],p.path,re.I):
            raise FetchBlocked("redirect_path_blocked")
        for k,v in parse_qsl(p.query,keep_blank_values=True):
            if k not in SAFE_QUERY or not re.fullmatch(r"[A-Za-z-]{1,12}",v):
                raise FetchBlocked("redirect_query_blocked")
    return url

def get(url,max_bytes):
    req=Request(url,headers={"User-Agent":AGENT,"Accept-Language":"ja,en;q=0.8"})
    with OPENER.open(req,timeout=20) as response:
        b=response.read(max_bytes+1)
        if response.status!=200 or len(b)>max_bytes:
            raise ValueError("response bounds")
        return b,response.headers.get_content_type()

def fetch_chain(source_id,url,max_bytes,robots=False,check_robots=None,requester=get):
    current=url
    seen=set()
    for hops in range(MAX_REDIRECTS+1):
        validate_url(source_id,current,robots)
        if current in seen:
            raise FetchBlocked("redirect_loop")
        seen.add(current)
        if not robots and check_robots is not None and not check_robots(source_id,current):
            raise FetchBlocked("robots_disallowed")
        try:
            data,mime=requester(current,max_bytes)
            return data,mime,current,hops
        except HTTPError as exc:
            if exc.code not in REDIRECTS:
                raise
            if hops==MAX_REDIRECTS:
                raise FetchBlocked("redirect_limit")
            target=exc.headers.get("Location")
            if not target:
                raise FetchBlocked("redirect_missing_location")
            current=urljoin(current,target)
    raise FetchBlocked("redirect_limit")

ROBOTS_CACHE={}
def allowed(source_id,url):
    host=urlsplit(url).hostname
    key=(source_id,host)
    if key not in ROBOTS_CACHE:
        try:
            data,mime,_,_=fetch_chain(source_id,"https://"+host+"/robots.txt",256000,robots=True)
        except HTTPError as exc:
            if exc.code in (404,410):
                ROBOTS_CACHE[key]=None
                return True
            raise
        if mime not in ("text/plain","application/octet-stream") or data.lstrip().startswith(b"<"):
            raise FetchBlocked("robots_format")
        parser=RobotFileParser()
        parser.parse(data.decode("utf-8-sig").splitlines())
        ROBOTS_CACHE[key]=parser
    parser=ROBOTS_CACHE[key]
    return parser is None or parser.can_fetch(AGENT,url)

def norm(s):
    return " ".join(unicodedata.normalize("NFKC", s).split())

class VisibleBlocks(HTMLParser):
    # Flush at structural boundaries, but preserve inline currency/amount/billing labels.
    BLOCK = set("h1 h2 h3 h4 h5 h6 p li td th tr div section article br main".split())
    SKIP = set("script style noscript template svg nav footer".split())
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.blocks, self.hidden = [], [], []
    def flush(self):
        value = norm(" ".join(self.parts))
        self.parts.clear()
        if value:
            if len(self.blocks) >= MAX_BLOCKS:
                raise ValueError("block limit")
            self.blocks.append(value)
    def handle_starttag(self, tag, attrs):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.append(tag)
            return
        attrs = dict(attrs)
        style = (attrs.get("style") or "").replace(" ","").casefold()
        hidden = ("hidden" in attrs or attrs.get("aria-hidden") == "true" or
                  "display:none" in style or "visibility:hidden" in style)
        if tag in self.SKIP or hidden:
            self.flush()
            if tag not in {"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}:
                self.hidden.append(tag)
            return
        if tag in self.BLOCK:
            self.flush()
    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
            return
        if tag in self.BLOCK:
            self.flush()
    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)
    def finish(self):
        self.flush()
        return self.blocks

def parse_html(raw):
    parser = VisibleBlocks()
    parser.feed(raw.decode("utf-8-sig"))
    parser.close()
    return parser.finish()

# These are *mentions*, not evidence that a capability is included in every plan.
FIELDS = {
    "chat": r"\b(?:chat|search|reasoning|memory|deep research|conversation|thinking)\b|チャット|会話|検索|推論|メモリ|記憶|思考",
    "projects": r"\b(?:projects?|file uploads?|shared instructions|shared workspace|knowledge base|notebooklm)\b|プロジェクト|ファイル|共有|共通指示|ノートブック",
    "code": r"\b(?:codex|claude code|coding|code review|github copilot|agent mode|cli|ide)\b|コード開発|コードレビュー|コーディング|開発エージェント",
    "media": r"\b(?:images?|video|audio|voice|slides?|presentations?|image generation|video generation)\b|画像|動画|音声|資料作成|スライド|プレゼン",
    "integrations": r"\b(?:connectors?|integrations?|mcp|google drive|onedrive|outlook|sharepoint|gmail|external apps)\b|コネクタ|外部連携|アプリ連携",
    "limits": r"\b(?:limits?|allowance|quota|credits?|resets?|refresh(?:es)?|unlimited|usage cap|messages per|prompts per)\b|利用枠|上限|利用制限|クレジット|無制限|リセット|使用量",
}
SIGNAL = re.compile(r"\b(?:include[sd]?|available|access|can|supports?|limited|limits?|resets?|refresh(?:es)?|vary|varies|credits?|unlimited|allowance|features?|create|generate|review|upload|search|share|use|requires?)\b|利用|でき|対応|含ま|上限|制限|生成|作成|共有|提供|可能|無制限",re.I)
QUALIFIER = re.compile(r"\b(?:limit(?:ed|s)?|subject to|vary|varies|variable|shared|reset|refresh|up to|credit|allowance|only|requires|not available|unlimited)\b|制限|上限|共有|共通|変動|無制限|のみ|対象|必要|クレジット|リセット",re.I)
NUMERIC_LIMIT = re.compile(r"(?<![\w.])\d+(?:,\d{3})*(?:\.\d+)?\s*(?:messages?|prompts?|credits?|requests?|tokens?|hours?|days?|weeks?|months?|回|件|時間|日|週間|か月|クレジット|トークン)(?![A-Za-z])",re.I)
PLAN_PATTERNS = {
    "chatgpt": r"\b(?:ChatGPT (?:Free|Go|Plus|Pro|Business)|Plus plan|Pro plan|Free plan|Go plan)\b|(?:Plus|Pro|Go)\s*(?:プラン|利用者)|無料版",
    "claude": r"\b(?:Claude (?:Free|Pro|Max|Ultra|Team)|(?:Free|Pro|Max|Ultra|Team) plan|paid plans?)\b|(?:Pro|Max|Ultra)\s*プラン",
    "gemini": r"\b(?:Google AI (?:Plus|Pro|Ultra|Free)|without an AI plan)\b|有料プラン|無料プラン",
    "microsoft_copilot": r"\b(?:Microsoft 365 (?:Personal|Family|Premium|Pro)|Copilot Pro)\b",
    "github_copilot": r"\b(?:Copilot (?:Free|Pro\+|Pro|Max|Business|Enterprise))\b",
}

def evidence_candidates(blocks, source, service):
    out=[]
    seen=set()
    for block in blocks:
        if not 12 <= len(block) <= 1000:
            continue
        for field,pat in FIELDS.items():
            match=re.search(pat,block,re.I)
            if not match or not SIGNAL.search(block):
                continue
            # A single bounded excerpt, not joined across table cells or plan sections.
            if len(block)>320:
                start=max(0,match.start()-120)
                excerpt=block[start:start+320]
                clipped=True
            else:
                excerpt=block
                clipped=False
            key=(field,excerpt.casefold())
            if key in seen:
                continue
            seen.add(key)
            plans=sorted({m.group(0) for m in re.finditer(PLAN_PATTERNS[service],excerpt,re.I)})
            numbers=[m.group(0) for m in NUMERIC_LIMIT.finditer(excerpt)] if field=="limits" else []
            qualified=bool(QUALIFIER.search(excerpt))
            score=(3 if field=="limits" and numbers else 0)+(2 if qualified else 0)+(1 if plans else 0)+(2 if source.endswith("limits") and field=="limits" else 0)
            out.append({"source":source,"service":service,"field":field,"excerpt":excerpt,
                        "mentioned_plans":plans,"scope":"unverified","clipped":clipped,
                        "numeric_mentions":numbers,"qualified":qualified,"score":score,
                        "evidence_hash":hashlib.sha256(excerpt.encode()).hexdigest()})
    return out

def sample(rows):
    # At most 7 per service: one per field plus one additional limit candidate.
    # Prefer qualifiers and explicit numeric units, but also preserve a different limit type if possible.
    chosen=[]
    for service in sorted({r["service"] for r in rows}):
        for field in FIELDS:
            items=[r for r in rows if r["service"]==service and r["field"]==field]
            items=sorted(items,key=lambda r:(r["score"],not r["clipped"]),reverse=True)
            if items:
                chosen.append(items[0])
                if field=="limits":
                    alt=next((r for r in items[1:] if r["excerpt"]!=items[0]["excerpt"] and bool(r["numeric_mentions"])!=bool(items[0]["numeric_mentions"])),None)
                    if alt is None:
                        alt=next((r for r in items[1:] if r["excerpt"]!=items[0]["excerpt"]),None)
                    if alt:
                        chosen.append(alt)
    for i,r in enumerate(chosen,1):
        r["id"]="e"+str(i)
    return chosen

def main():
    all_rows,statuses=[],[]
    for source,service,url in SOURCES:
        status={"source":source,"service":service,"url":url,"status":"unavailable"}
        try:
            time.sleep(1)
            raw,mime,final,hops=fetch_chain(source,url,MAX_BYTES,check_robots=allowed)
            if mime not in ("text/html","application/xhtml+xml"):
                raise ValueError("mime")
            blocks=parse_html(raw)
            if not blocks:
                raise ValueError("no blocks")
            rows=evidence_candidates(blocks,source,service)
            all_rows.extend(rows)
            status.update(status="fetched",final_url=final,redirects=hops,blocks=len(blocks),
                          evidence_counts={k:sum(r["field"]==k for r in rows) for k in FIELDS},
                          checked_at=datetime.now(timezone.utc).isoformat())
        except FetchBlocked as exc:
            status["status"]=str(exc)
        except HTTPError as exc:
            status["status"]="http_"+str(exc.code)
        except (URLError,TimeoutError,ValueError,UnicodeError):
            pass
        statuses.append(status)
        print("FEATURE_SOURCE "+json.dumps(status,ensure_ascii=False))
    if not any(s["status"]=="fetched" for s in statuses):
        raise SystemExit("FAIL: all sources unavailable")
    chosen=sample(all_rows)
    with open("feature-input.json","w",encoding="utf-8") as f:
        json.dump({"sources":statuses,"records":chosen},f,ensure_ascii=False)
    print("FEATURE_COLLECTION_PASS",len(all_rows),len(chosen))
if __name__=="__main__":
    main()
