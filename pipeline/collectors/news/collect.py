import json
import re
import time
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
import unicodedata
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree as ET

SOURCES = (
    ("openai", "gpt", "https://openai.com/news/rss.xml", {"openai.com", "www.openai.com"}),
    ("claude_changelog", "claude", "https://claude.com/changelog/rss.xml", {"claude.com", "www.anthropic.com"}),
    ("google", "gemini", "https://blog.google/rss/", {"blog.google"}),
    ("microsoft", "copilot", "https://blogs.microsoft.com/feed/", {"blogs.microsoft.com"}),
    ("github_changelog", "copilot", "https://blog.github.com/changelog/feed/", {"blog.github.com", "github.blog"}),
    ("meta", "llm_oss", "https://about.fb.com/news/feed/", {"about.fb.com"}),
)
SOURCE_LIMIT = 5
MAX_RECORDS = len(SOURCES) * SOURCE_LIMIT
AGENT = "AITrendSourceProbe/0.1"

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

OPENER = build_opener(NoRedirect())

def get(url, limit):
    req = Request(url, headers={"User-Agent": AGENT})
    with OPENER.open(req, timeout=15) as response:
        data = response.read(limit + 1)
        if len(data) > limit or response.status != 200:
            raise ValueError("size or status")
        return data, response.headers.get_content_type()

def allowed(feed):
    host = urlsplit(feed).hostname
    try:
        data, mime = get("https://" + host + "/robots.txt", 256000)
    except HTTPError as exc:
        if exc.code in (404, 410):
            return True
        raise
    if mime not in ("text/plain", "application/octet-stream") or data.lstrip().startswith(b"<"):
        raise ValueError("robots format")
    parser = RobotFileParser()
    parser.parse(data.decode("utf-8-sig").splitlines())
    return parser.can_fetch(AGENT, feed)

class Plain(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1
    def handle_data(self, text):
        if not self.hidden:
            self.parts.append(text)

def plain(value, limit):
    p = Plain()
    p.feed(value or "")
    return " ".join(" ".join(p.parts).split())[:limit]

def canonical(url):
    p = urlsplit(url)
    pairs = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid")]
    return urlunsplit(("https", p.hostname, p.path.rstrip("/") or "/", urlencode(pairs), ""))

def title_key(title):
    return " ".join(unicodedata.normalize("NFKC", title).casefold().split())

def dedupe(records):
    seen_urls, seen_titles, output = set(), set(), []
    # First source wins for the same exact normalised title/URL.
    for record in records:
        url, title = canonical(record["url"]), title_key(record["title"])
        if url in seen_urls or (len(title) >= 12 and title in seen_titles):
            continue
        seen_urls.add(url)
        if len(title) >= 12:
            seen_titles.add(title)
        output.append(record)
    return output

# Prefer likely product updates; this is a ranking heuristic, not a hard exclusion.
PRODUCTS = {
    "gpt": r"\b(?:chatgpt|gpt(?:[- ]?\d+(?:\.\d+)*)?|codex|openai)\b",
    "claude": r"\b(?:claude|anthropic|opus|sonnet|haiku|duet)\b",
    "gemini": r"\b(?:gemini|notebooklm|gemma|google ai|antigravity|deepmind)\b",
    "copilot": r"\b(?:copilot|github models|github spark)\b",
    "llm_oss": r"\b(?:muse|muses|llama|meta ai|grok|deepseek|qwen|mistral|llm|open[- ](?:source|weights?))\b",
}
EVENTS = r"\b(?:introduc\w*|launch\w*|releas\w*|announc\w*|new|updat\w*|improv\w*|better|choose|support\w*|available|access|limit\w*|pricing|free tier|api|connect\w*|can|security|safety|privacy|evaluat\w*|benchmark\w*)\b"
STRONG_EVENTS = r"\b(?:new model|model release|free tier|rate limits?|pricing change|security vulnerability|safety cases?|privacy update)\b"
GENERAL = r"\b(?:office opening|opening an? .*office|fundraising|stock price|quarterly earnings|earnings results|email notification fixes|secret scanning|public monitoring)\b"

def signals(record):
    cat = record["category"]
    title = title_key(record["title"])
    excerpt = title_key(record["excerpt"])
    # A model/service named in an official title is useful evidence even if a model's internal knowledge is stale.
    product_title = bool(re.search(PRODUCTS[cat], title))
    product_excerpt = bool(re.search(PRODUCTS[cat], excerpt))
    event_title = bool(re.search(EVENTS, title))
    event_any = event_title or bool(re.search(EVENTS, excerpt))
    strong = bool(re.search(STRONG_EVENTS, title))
    dedicated = record.get("source") == "claude_changelog"
    general = bool(re.search(GENERAL, title))
    protected = (product_title and event_title or dedicated and event_title or product_title and strong) and not general
    if protected:
        tier = 3
    elif product_title or dedicated or product_excerpt and event_any:
        tier = 2
    elif general:
        tier = 0
    else:
        tier = 1
    return {"tier": tier, "protected": protected, "title_only": not bool(excerpt)}

def in_daily(record, as_of):
    if as_of is None:
        return False
    published = datetime.fromisoformat(record["published_at"])
    return as_of - timedelta(hours=24) < published <= as_of


def rank_candidates(records, limit=SOURCE_LIMIT, as_of=None):
    # Reserve one place for a recent ambiguous candidate when available, to avoid total keyword dependence.
    decorated = [dict(r, signals=signals(r)) for r in records]
    ordered = sorted(decorated, key=lambda r: (in_daily(r, as_of), r["signals"]["tier"], r["published_at"]), reverse=True)
    if len(ordered) <= limit:
        return ordered
    selected = ordered[:limit]
    uncertain = [r for r in ordered[limit:] if r["signals"]["tier"] == 1
                 and in_daily(r, as_of) == in_daily(selected[-1], as_of)] if selected else []
    if uncertain and limit > 1 and not any(r["signals"]["tier"] == 1 for r in selected) and selected[-1]["signals"]["tier"] < 3:
        selected[-1] = max(uncertain, key=lambda r:r["published_at"])
    return selected

def parse(data, category, hosts, now):
    text = data.decode("utf-8-sig")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)\b", text, re.I):
        raise ValueError("unsafe XML")
    root = ET.fromstring(text)
    def local(tag):
        return tag.rsplit("}", 1)[-1]
    def field(node, name):
        return next((el.text for el in node if local(el.tag) == name), None)
    if local(root.tag) not in ("rss", "feed"):
        raise ValueError("not RSS or Atom")
    results = {}
    undated = 0
    invalid = 0
    for item in (node for node in root.iter() if local(node.tag) in ("item", "entry")):
        try:
            url = next((el.get("href") or el.text for el in item if local(el.tag) == "link" and el.get("rel", "alternate") == "alternate"), None)
            url = (url or "").strip()
            if len(url) > 1500 or any(ord(c) < 32 for c in url):
                invalid += 1
                continue
            parsed = urlsplit(url)
            if parsed.scheme != "https" or parsed.hostname not in hosts or parsed.username or parsed.password or parsed.port not in (None, 443):
                invalid += 1
                continue
            pub = field(item, "pubDate")
            date = parsedate_to_datetime(pub) if pub else datetime.fromisoformat((field(item, "published") or "").replace("Z", "+00:00"))
            if date.tzinfo is None:
                undated += 1
                continue
            date = date.astimezone(timezone.utc)
            if not now - timedelta(days=7) < date <= now:
                continue
        except (TypeError, ValueError, OverflowError):
            undated += 1
            continue
        title = plain(field(item, "title"), 200)
        excerpt = plain(field(item, "description") or field(item, "summary"), 500)
        if not title:
            invalid += 1
            continue
        results[url] = {"category": category, "url": url, "published_at": date.isoformat(), "title": title, "excerpt": excerpt}
    return sorted(results.values(), key=lambda x: x["published_at"], reverse=True), undated, invalid

def main():
    records, statuses = [], []
    now = datetime.now(timezone.utc)
    for source, category, url, hosts in SOURCES:
        status = {"source": source, "category": category, "status": "unavailable"}
        try:
            if not allowed(url):
                status["status"] = "robots_disallowed"
            else:
                time.sleep(1)
                raw, mime = get(url, 2_000_000)
                found, undated, invalid = parse(raw, category, hosts, now)
                unique = dedupe(found)
                selected = rank_candidates([dict(r, source=source) for r in unique], as_of=now)
                status.update(status="ok", recent=len(found), unique=len(unique),
                              selected=len(selected), daily_unique=sum(in_daily(r, now) for r in unique),
                              daily_selected=sum(in_daily(r, now) for r in selected), protected_selected=sum(r["signals"]["protected"] for r in selected),
                              title_only_selected=sum(r["signals"]["title_only"] for r in selected), truncated=len(unique)>SOURCE_LIMIT,
                              undated=undated, invalid=invalid)
                records.extend(selected)
        except HTTPError as exc:
            status["status"] = "http_" + str(exc.code)
        except (URLError, TimeoutError, ValueError, ET.ParseError, UnicodeError):
            pass
        statuses.append(status)
        print("SOURCE_STATUS " + json.dumps(status))
    if not any(s["status"] == "ok" for s in statuses):
        raise SystemExit("FAIL: all sources unavailable; Gemini not called")
    unique = dedupe(records)
    print("DEDUP_REMOVED", len(records)-len(unique))
    for i, record in enumerate(unique, 1):
        record["id"] = "n" + str(i)
    with open("probe-input.json", "w", encoding="utf-8") as stream:
        json.dump({"as_of": now.isoformat(), "sources": statuses, "records": unique}, stream, ensure_ascii=False)
    print("COLLECTION_PASS", len(unique))

if __name__ == "__main__":
    main()
