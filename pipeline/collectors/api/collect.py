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
SOURCES=(
    ("openai_pricing","openai","price","https://developers.openai.com/api/docs/pricing.md"),
    ("openai_limits","openai","limits","https://developers.openai.com/api/docs/guides/rate-limits.md"),
    ("claude_pricing","claude","price","https://platform.claude.com/docs/en/about-claude/pricing.md"),
    ("claude_limits","claude","limits","https://platform.claude.com/docs/en/api/rate-limits.md"),
    ("gemini_pricing","gemini","price","https://aistudio.google.com/docs/pricing.md"),
    ("gemini_limits","gemini","limits","https://aistudio.google.com/docs/rate-limits.md"),
    ("microsoft_api","microsoft_copilot","license","https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/copilot-apis-overview"),
    ("github_copilot_metrics","github_copilot","management","https://docs.github.com/en/rest/copilot/copilot-usage-metrics"),
    ("github_models","github_models","separate_product","https://docs.github.com/en/github-models"),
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
    "openai_pricing":{"developers.openai.com":r"/api/docs/pricing(?:\.md)?/?"},
    "openai_limits":{"developers.openai.com":r"/api/docs/guides/rate-limits(?:\.md)?/?"},
    "claude_pricing":{"platform.claude.com":r"/docs/en/about-claude/pricing(?:\.md)?/?"},
    "claude_limits":{"platform.claude.com":r"/docs/en/api/rate-limits(?:\.md)?/?"},
    "gemini_pricing":{"aistudio.google.com":r"/docs/pricing(?:\.md)?/?","ai.google.dev":r"/gemini-api/docs/pricing(?:\.md)?/?"},
    "gemini_limits":{"aistudio.google.com":r"/docs/rate-limits(?:\.md)?/?","ai.google.dev":r"/gemini-api/docs/rate-limits(?:\.md)?/?"},
    "microsoft_api":{"learn.microsoft.com":r"/(?:en-us|ja-jp)/microsoft-365(?:-copilot|/copilot)/extensibility/copilot-apis-overview/?"},
    "github_copilot_metrics":{"docs.github.com":r"/en/rest/copilot/copilot-usage-metrics/?"},
    "github_models":{"docs.github.com":r"/en/github-models/?"},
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
