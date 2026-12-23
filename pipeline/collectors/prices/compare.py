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
    ("chatgpt", "https://chatgpt.com/ja-JP/pricing/", "consumer", "JP requested",
     ("Free", "無料版", "無料", "Go", "Plus", "Pro", "ChatGPT Free", "ChatGPT Go", "ChatGPT Plus", "ChatGPT Pro")),
    ("claude", "https://claude.com/pricing", "consumer", "unspecified",
     ("Free", "Pro", "Max", "Max 5x", "Max 20x", "Claude Free", "Claude Pro", "Claude Max")),
    ("gemini", "https://gemini.google/jp/subscriptions/?hl=ja", "consumer", "JP requested",
     ("Free", "無料", "Google AI Plus", "Google AI Pro", "Google AI Ultra", "Google AI 無料", "Google AI Free")),
    ("microsoft_copilot", "https://www.microsoft.com/ja-jp/copilot/pricing/individuals", "consumer", "JP requested",
     ("Copilot Free", "Microsoft Copilot", "Copilot Pro", "Microsoft 365 Personal", "Microsoft 365 Family", "Microsoft 365 Premium")),
    ("github_copilot", "https://docs.github.com/en/copilot/get-started/plans", "consumer", "unspecified",
     ("Free", "Pro", "Pro+", "Max", "Copilot Free", "Copilot Pro", "Copilot Pro+", "Copilot Max", "GitHub Copilot Free", "GitHub Copilot Pro", "GitHub Copilot Pro+", "GitHub Copilot Max")),
    ("claude_pro_help", "https://support.claude.com/en/articles/8325606-what-is-the-pro-plan", "consumer_help", "US if explicit", ("Claude Pro",)),
    ("gemini_api", "https://aistudio.google.com/docs/pricing.md", "api", "unspecified", ()),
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
    "chatgpt": {"chatgpt.com": r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?pricing/?", "openai.com": r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?chatgpt/pricing/?"},
    "claude": {"claude.com": r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?pricing/?", "www.claude.com": r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?pricing/?", "www.anthropic.com": r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?pricing/?"},
    "claude_pro_help": {"support.claude.com": r"/en/articles/8325606-what-is-the-pro-plan/?"},
    "gemini": {"gemini.google": r"/jp/subscriptions/?", "one.google.com": r"/intl/ALL_jp/about/google-ai-plans/?"},
    "microsoft_copilot": {"www.microsoft.com": r"/ja-jp/copilot/pricing/individuals/?"},
    "github_copilot": {"docs.github.com": r"/en/copilot/get-started/plans/?", "github.com": r"/features/copilot/plans/?"},
    "gemini_api": {"aistudio.google.com": r"/docs/pricing(?:\.md)?/?", "ai.google.dev": r"/gemini-api/docs/pricing(?:\.md)?/?"},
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

MONEY = re.compile(r"(?<![\w.])(?:(?P<prefix>US\$|USD|JPY|¥|\$|€|EUR|£|GBP)\s*(?P<a>\d+(?:,\d{3})*(?:\.\d{1,2})?)\s*(?P<suffix1>USD|JPY|EUR|GBP|円)?|(?P<b>\d+(?:,\d{3})*(?:\.\d{1,2})?)\s*(?P<suffix2>USD|JPY|EUR|GBP|円))(?![\w.,])", re.I)
MONTH = re.compile(r"(?:/\s*(?:month|mo\.?|月)|per\s+(?:user\s*(?:/|per)\s*)?month|a\s+month|monthly|billed\s+monthly|月額|毎月|1\s*か月あたり|月あたり|/\s*ユーザー\s*/\s*月)", re.I)
YEAR = re.compile(r"(?:/\s*(?:year|yr\.?|年)|per\s+year|annual(?:ly)?|年額|年払い|年単位|年間)", re.I)
PROMO = re.compile(r"\b(?:trial|promotional|discount|first month|introductory|save|offer|formerly|was)\b|無料試用|初月|割引|半額|通常価格|期間限定|キャンペーン|最初の|初回|その後|以降|\d+\s*(?:か|ヶ|カ|ヵ)月間", re.I)
STANDARD = re.compile(r"\b(?:regular price|standard price|then|after that|billed monthly)\b|通常価格|その後|以降",re.I)
SEAT = re.compile(r"\bper\s+(?:user|seat)\b|/\s*(?:user|seat)|ユーザーあたり|1\s*ユーザー", re.I)

def plan_anchor(block, aliases):
    # Only a short standalone plan label or a label followed immediately by a price.
    for label in sorted(aliases,key=len,reverse=True):
        prefix = re.match(r"^" + re.escape(label) + r"(?=$|\s|:)", block, re.I)
        if not prefix:
            continue
        tail = block[prefix.end():].strip(" :")
        if not tail or (len(tail)<=120 and MONEY.match(tail)):
            return label
    return None

def money_fields(match):
    prefix = (match["prefix"] or "").upper()
    suffix = (match["suffix1"] or match["suffix2"] or "").upper()
    codes = {"US$":"USD","USD":"USD","JPY":"JPY","¥":"yen_unspecified","円":"JPY",
             "$":"dollar_unspecified","€":"EUR","EUR":"EUR","£":"GBP","GBP":"GBP"}
    left, right = codes.get(prefix), codes.get(suffix)
    if left and right and left != right and not (left=="dollar_unspecified" and right=="USD" or left=="yen_unspecified" and right=="JPY"):
        raise ValueError("currency conflict")
    value = Decimal((match["a"] or match["b"]).replace(",",""))
    if not value.is_finite() or value < 0:
        raise ValueError("amount")
    return format(value,"f"), right or left

def candidates(blocks, aliases):
    result, seen = [], set()
    conditional_plans = set()
    anchors = [(i,plan_anchor(b,aliases)) for i,b in enumerate(blocks)]
    anchors = [(i,p) for i,p in anchors if p]
    for i, plan in anchors:
        next_anchor = next((j for j,_ in anchors if j>i),len(blocks))
        # Limit the association window to the next plan and six short blocks.
        end = min(next_anchor, i+9)
        context = " ".join(blocks[i:end])
        if PROMO.search(context) or YEAR.search(context):
            conditional_plans.add(plan.casefold())
        for j in range(i,end):
            window = " ".join(blocks[j:min(end,j+3)])
            if len(window)>400:
                continue
            prior = " ".join(blocks[max(i,j-1):j])
            if PROMO.search(prior) or YEAR.search(prior):
                continue
            matches = list(MONEY.finditer(window))
            if not matches or not MONTH.search(window):
                continue
            if len(matches)!=1 or YEAR.search(window) or PROMO.search(window):
                continue
            m=matches[0]
            # A monthly term must be near the literal amount, not a remote feature.
            near=window[max(0,m.start()-25):min(len(window),m.end()+40)]
            if not MONTH.search(near):
                continue
            try:
                amount,currency=money_fields(m)
            except (ValueError,InvalidOperation):
                continue
            scope="per_user" if SEAT.search(near) else "unspecified"
            key=(plan.casefold(),amount,currency,scope)
            if key in seen:
                continue
            seen.add(key)
            result.append({"plan":plan,"amount":amount,"currency":currency,"period":"month",
                           "billing_scope":scope,"tax":"unverified","status":"review_required",
                           "price_type":"context_conditional" if plan.casefold() in conditional_plans else "unspecified",
                           "evidence_hash":hashlib.sha256(window.encode()).hexdigest()})
    # Even a plausible extracted price is just a candidate: no first-run automatic initial value.
    by_plan={}
    for row in result:
        by_plan.setdefault(row["plan"].casefold(),[]).append(row)
    for rows in by_plan.values():
        if len(rows)>1:
            for row in rows:
                row["status"]="ambiguous"
        if rows[0]["plan"].casefold() in conditional_plans:
            for row in rows:
                row["price_type"]="context_conditional"
    return result[:20], len(result)>20

def condition_candidates(blocks, aliases):
    # Extract explicitly labelled monthly amounts with conditions for review only.
    anchors=[(i,plan_anchor(b,aliases)) for i,b in enumerate(blocks)]
    anchors=[(i,p) for i,p in anchors if p]
    result,seen=[],set()
    for i,plan in anchors:
        end=min(next((j for j,_ in anchors if j>i),len(blocks)),i+10)
        for j in range(i,end):
            # Do not infer an offer from its plan heading alone.
            local=" ".join(blocks[max(i,j-1):min(end,j+2)])
            if not PROMO.search(local) and not YEAR.search(local) and not STANDARD.search(local):
                continue
            for m in MONEY.finditer(blocks[j]):
                try:
                    amount,currency=money_fields(m)
                except (ValueError,InvalidOperation):
                    continue
                current=blocks[j]
                local_after=current[m.end():]+(" "+blocks[j+1] if j+1<end else "")
                local_before=current[:m.start()]
                near=local_before[-35:]+" "+local_after[:65]
                if not MONTH.search(near):
                    continue
                if YEAR.search(near):
                    label="annual_or_mixed_context"
                elif STANDARD.search(near):
                    label="standard_or_later_mentioned"
                elif PROMO.search(near):
                    label="promotion_mentioned"
                else:
                    label="conditional_context"
                key=(plan.casefold(),amount,currency,label)
                if key in seen:
                    continue
                seen.add(key)
                result.append({"plan":plan,"amount":amount,"currency":currency,"period":"month_mentioned",
                               "price_type":label,"status":"review_required","evidence_hash":hashlib.sha256(local.encode()).hexdigest()})
    return result[:20]

def help_candidates(blocks):
    # Dedicated official Claude Pro article; don't guess tax or location of other prices.
    rows=[]
    for block in blocks:
        if not re.search(r"\bPro plan\b",block,re.I):
            continue
        for m in MONEY.finditer(block):
            near=block[max(0,m.start()-20):min(len(block),m.end()+40)]
            if re.search(r"per\s+month\s*\(US\)",near,re.I):
                amount,currency=money_fields(m)
                rows.append({"plan":"Claude Pro","amount":amount,"currency":"USD" if currency=="dollar_unspecified" else currency,
                             "period":"month","billing_scope":"unspecified","tax":"unverified","region":"US explicitly stated",
                             "status":"review_required","price_type":"standard_or_later_mentioned",
                             "evidence_hash":hashlib.sha256(block.encode()).hexdigest()})
    return rows[:5]

def inspect(raw,source,mime="text/html",final_url=None,redirects=0):
    id_,url,kind,region,aliases=source
    if kind=="api" and mime in ("text/plain","text/markdown","text/x-markdown"):
        blocks=[norm(line) for line in raw.decode("utf-8-sig").splitlines() if norm(line)]
        if len(blocks)>30000:
            raise ValueError("markdown block limit")
    else:
        blocks=parse_html(raw)
    if not blocks:
        raise ValueError("empty visible content")
    # The normalised visible content is hashed, but not stored/disclosed.
    fingerprint=hashlib.sha256("\n".join(blocks).encode()).hexdigest()
    rows, capped=candidates(blocks,aliases) if kind=="consumer" else (help_candidates(blocks),False) if kind=="consumer_help" else ([],False)
    offers=condition_candidates(blocks,aliases) if kind=="consumer" else []
    return {"source":id_,"url":url,"final_url":final_url or url,"redirects":redirects,"kind":kind,"region_hint":region,"status":"fetched",
            "checked_at":datetime.now(timezone.utc).isoformat(),"visible_sha256":fingerprint,
            "blocks":len(blocks),"api_pricing_signals":sum(bool(re.search(r"free tier|paid tier|per (?:million|1m).*token|input price|output price",b,re.I)) for b in blocks) if kind=="api" else 0,"candidate_count":len(rows),"capped":capped,"candidates":rows,"conditional_candidates":offers,
            "conditional_count":len(offers),
            "coverage":"candidate_review" if rows else ("api_extraction_deferred" if kind=="api" else "price_unverified")}

def main():
    results=[]
    for source in SOURCES:
        id_, url, kind, region, _ = source
        base={"source":id_,"url":url,"kind":kind,"region_hint":region,"status":"unavailable","coverage":"unverified"}
        try:
            time.sleep(1)
            raw,mime,final_url,hops=fetch_chain(id_,url,MAX_BYTES,check_robots=allowed)
            valid_mime=("text/html","application/xhtml+xml")
            if kind=="api":
                valid_mime+=("text/plain","text/markdown","text/x-markdown")
            if mime not in valid_mime:
                raise ValueError("unexpected MIME")
            base=inspect(raw,source,mime,final_url,hops)
        except FetchBlocked as exc:
            base["status"]=str(exc)
        except HTTPError as exc:
            base["status"]="http_"+str(exc.code)
        except (URLError, TimeoutError, ValueError, UnicodeError):
            pass
        results.append(base)
        print("COMPARE_SOURCE "+json.dumps({k:v for k,v in base.items() if k not in ("candidates","conditional_candidates")},ensure_ascii=False))
        for row in base.get("candidates",[]):
            print("PRICE_CANDIDATE "+json.dumps(dict(row,source=id_),ensure_ascii=False))
        for row in base.get("conditional_candidates",[]):
            print("CONDITIONAL_PRICE_CANDIDATE "+json.dumps(dict(row,source=id_),ensure_ascii=False))
    fetched=sum(r["status"]=="fetched" for r in results)
    count=sum(len(r.get("candidates",[])) for r in results)
    if not fetched:
        raise SystemExit("FAIL: all sources unavailable")
    with open("comparison-probe-result.json","w",encoding="utf-8") as f:
        json.dump({"status":"review_required","results":results},f,ensure_ascii=False)
    print("COMPARE_QUALITY_PASS",fetched,count,sum(len(r.get("conditional_candidates",[])) for r in results))
    print("API_CALLS 0")

if __name__=="__main__":
    main()
