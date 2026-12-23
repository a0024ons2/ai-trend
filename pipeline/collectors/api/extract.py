import json
import hashlib
import re
import time
from datetime import datetime,timezone
from decimal import Decimal
from html.parser import HTMLParser
from urllib.error import HTTPError,URLError
from .collect import SOURCES,MAX_BYTES,fetch_chain,allowed,FetchBlocked,parse_html,norm

# Explicit bounded PoC model coverage, no claim these are the latest or exhaustive.
OPENAI_TARGET={"gpt-6.3-astra","gpt-6.2-sol","gpt-6-luna"}
CLAUDE_TARGET={"Claude Fable 5.2","Claude Opus 5.6","Claude Sonnet 5.6","Claude Haiku 5.5"}
GEMINI_TARGET={"gemini-4-neon","gemini-4-hydrogen","gemini-3.5-flash-lite"}
MONEY=re.compile(r"\$(\d+(?:,\d{3})*(?:\.\d+)?)")
def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()
def amount(cell,unit_required=False):
    # Do not turn '-' / free text into a number, or choose between multiple monetary values.
    cell=norm(cell)
    m=re.fullmatch(r"\$(\d+(?:,\d{3})*(?:\.\d+)?)(?:\s*/\s*MTok)?",cell,re.I)
    if not m or (unit_required and not re.search(r"/\s*MTok$",cell,re.I)):
        return None
    return format(Decimal(m.group(1).replace(",","")),"f")

def table_cells(line):
    if not line.strip().startswith("|") or not line.strip().endswith("|"):
        return []
    return [norm(c) for c in line.strip().strip("|").split("|")]

def markdown_tables(text):
    lines=text.splitlines()
    for i,line in enumerate(lines[:-1]):
        header=table_cells(line)
        separator=table_cells(lines[i+1])
        if not header or len(header)!=len(separator) or not all(re.fullmatch(r":?-{3,}:?",c) for c in separator):
            continue
        rows=[]
        for row in lines[i+2:]:
            cells=table_cells(row)
            if not cells:
                break
            if len(cells)==len(header):
                rows.append(cells)
        heading=next((norm(x.lstrip("#")) for x in reversed(lines[max(0,i-30):i]) if x.startswith("### ")), "")
        before="\n".join(lines[max(0,i-80):i])
        yield header,rows,heading,before

def candidate(provider,model,context,service_tier,metric,value,currency,evidence,qualifier=""):
    return {"provider":provider,"model":model,"context":context,"service_tier":service_tier,
            "metric":metric,"amount":value,"currency":currency,"unit":"per_1m_tokens",
            "qualifier":qualifier,"status":"review_required","evidence_hash":digest(evidence)}

def openai_prices(text):
    out=[]
    for header,rows,heading,before in markdown_tables(text):
        h=[x.casefold() for x in header]
        if heading.casefold()!="standard pricing data" or h[0]!="model" or not re.search(r"prices per\s+1m tokens",before,re.I):
            continue
        # Do not accidentally select Batch, Fast or Ultrafast rows.
        currency="USD" if re.search(r"\bUSD\b|U\.S\. dollars",before,re.I) else "dollar_unspecified"
        for row in rows:
            if row[0] not in OPENAI_TARGET:
                continue
            for context in ("short","long"):
                for metric,label in (("input","input"),("output","output"),("cached_input","cached input")):
                    column=context+" context "+label
                    if column not in h:
                        continue
                    v=amount(row[h.index(column)])
                    if v is not None:
                        out.append(candidate("openai",row[0],context,"standard",metric,v,currency,"|".join(header+row)))
    return out

def claude_prices(text):
    out=[]
    usd=bool(re.search(r"all prices are in USD",text,re.I))
    for header,rows,heading,before in markdown_tables(text):
        h=[x.casefold() for x in header]
        if h[0]!="model" or "base input tokens" not in h or "output tokens" not in h:
            continue
        for row in rows:
            if row[0] not in CLAUDE_TARGET:
                continue
            for metric,label in (("input","base input tokens"),("output","output tokens"),("cached_input","cache hits and refreshes")):
                if label not in h:
                    continue
                cell=row[h.index(label)]
                # Footnotes are intentionally not stripped; unknown qualification stays unparsed.
                v=amount(cell,unit_required=True)
                if v is not None:
                    out.append(candidate("claude",row[0],"unspecified","base",metric,v,"USD" if usd else "dollar_unspecified","|".join(header+row)))
        # Base pricing table only; do not accept a subsequent batch/discount table.
        break
    return out

class Rows(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows=[];self.row=None;self.cell=None
    def handle_starttag(self,tag,attrs):
        if tag=="tr":
            self.row=[]
        elif tag in ("th","td") and self.row is not None:
            self.cell=[]
    def handle_endtag(self,tag):
        if tag in ("th","td") and self.cell is not None and self.row is not None:
            self.row.append(norm(" ".join(self.cell)));self.cell=None
        elif tag=="tr" and self.row is not None:
            self.rows.append(self.row);self.row=None
    def handle_data(self,data):
        if self.cell is not None:
            self.cell.append(data)

def gemini_prices(text):
    out=[]
    sections=re.split(r"(?m)^##\s+",text)
    for section in sections[1:]:
        heading=section.splitlines()[0]
        ident=re.search(r"\{#([a-z0-9.-]+)\}",heading)
        if not ident or ident.group(1) not in GEMINI_TARGET:
            continue
        model=ident.group(1)
        standard=re.search(r"(?m)^\s*Standard\s*$",section)
        if not standard:
            continue
        tail=section[standard.end():]
        table=re.search(r"<table>.*?</table>",tail,re.S|re.I)
        if not table or len(tail[:table.start()].strip())>100:
            continue
        parser=Rows();parser.feed(table.group(0));parser.close()
        if not parser.rows or len(parser.rows[0])!=3:
            continue
        header=parser.rows[0]
        if header[0].casefold()!="feature" or header[1].casefold()!="free tier" or not re.search(r"paid tier,\s*per 1m tokens in USD",header[2],re.I):
            continue
        for row in parser.rows[1:]:
            if len(row)!=3:
                continue
            label,free,paid=row
            field="input" if label.casefold()=="input price" else "output" if re.fullmatch(r"output price(?: \(including thinking tokens\))?",label,re.I) else None
            if field is None:
                continue
            free_state="free_of_charge" if free.casefold()=="free of charge" else "not_available" if free.casefold()=="not available" else "unverified"
            m=re.fullmatch(r"\$(\d+(?:\.\d+)?)(?:\s*\((text(?:\s*/\s*(?:image|video|audio))*)\))?",paid,re.I)
            if m:
                out.append(candidate("gemini",model,"unspecified","standard",field,format(Decimal(m.group(1)),"f"),"USD","|".join(header+row),
                                     ("thinking_tokens_included" if "thinking" in label.lower() else m.group(2) or "unspecified")))
            out.append({"provider":"gemini","model":model,"service_tier":"free","metric":field,
                        "free_state":free_state,"account_quota":"unverified","status":"review_required","evidence_hash":digest("|".join(header+row))})
    return out

# Public document signals are proof-of-mention only. Never convert examples, spend caps, account tiers,
# or subscription credits into an account's actual RPM/RPD or a guaranteed zero-cost quota.
CONDITIONS={
    "rpm":r"\bRPM\b|requests per minute",
    "tpm":r"\b(?:TPM|ITPM|OTPM)\b|tokens per minute",
    "rpd":r"\bRPD\b|requests per day",
    "free_tier":r"\bfree tier\b|\bfree of charge\b",
    "usage_tier":r"\busage tiers?\b",
    "account_specific":r"\b(?:per project|per organization|per account|your (?:active )?rate limits|your usage tier|your account)\b",
    "billing_or_credits":r"\b(?:billing|credit purchases|usage credits|prepaid|pay.as.you.go)\b",
    "license_required":r"\blicen[cs]e\b.{0,50}\brequired\b|\brequire[sd]?\b.{0,50}\blicen[cs]e\b",
    "management_metrics":r"\b(?:usage metrics|usage reports|usage statistics)\b",
    "retired_service":r"\bgithub models\b.{0,80}\b(?:retired|no longer available)\b",
}
def condition_signals(blocks):
    result=[]
    for kind,pattern in CONDITIONS.items():
        found=next((b for b in blocks if 8<=len(b)<=1400 and re.search(pattern,b,re.I)),None)
        if found:
            result.append({"kind":kind,"status":"mention_only","evidence_hash":digest(found)})
    return result

def read_doc(raw,mime):
    if mime in ("text/plain","text/markdown","text/x-markdown"):
        text=raw.decode("utf-8-sig")
        if len(text.splitlines())>40000:
            raise ValueError("markdown bounds")
        return text,[norm(l) for l in text.splitlines() if norm(l)],"markdown"
    if mime in ("text/html","application/xhtml+xml"):
        return "",parse_html(raw),"html"
    raise ValueError("unexpected mime")

def inspect(raw,mime,source,final,hops):
    sid,provider,kind,url=source
    text,blocks,form=read_doc(raw,mime)
    if not blocks:
        raise ValueError("no content")
    price=[]
    if kind=="price" and form=="markdown":
        price={"openai":openai_prices,"claude":claude_prices,"gemini":gemini_prices}[provider](text)
    conditions=condition_signals(blocks)
    # A flat HTML page lacks the explicit table structure required by the model-price extractor.
    coverage="price_candidates" if price else ("price_unverified" if kind=="price" else "conditions_candidates" if conditions else "conditions_unverified")
    return {"source":sid,"provider":provider,"kind":kind,"url":url,"final_url":final,"redirects":hops,
            "status":"fetched","checked_at":datetime.now(timezone.utc).isoformat(),"format":form,
            "document_hash":digest("\n".join(blocks)),"blocks":len(blocks),"price_candidates":price,
            "condition_candidates":conditions,"coverage":coverage,"account_quota":"unverified"}

def main():
    results=[]
    for source in SOURCES:
        sid,provider,kind,url=source
        row={"source":sid,"provider":provider,"kind":kind,"url":url,"status":"unavailable"}
        try:
            time.sleep(1)
            raw,mime,final,hops=fetch_chain(sid,url,MAX_BYTES,check_robots=allowed)
            row=inspect(raw,mime,source,final,hops)
        except FetchBlocked as exc:
            row["status"]=str(exc)
        except HTTPError as exc:
            row["status"]="http_"+str(exc.code)
        except (URLError,TimeoutError,ValueError,UnicodeError):
            pass
        results.append(row)
        print("API_SOURCE "+json.dumps({k:v for k,v in row.items() if k not in ("price_candidates","condition_candidates")},ensure_ascii=False))
        for item in row.get("price_candidates",[]):
            print("API_PRICE_CANDIDATE "+json.dumps(dict(item,source=sid),ensure_ascii=False))
        for item in row.get("condition_candidates",[]):
            print("API_CONDITION "+json.dumps(dict(item,source=sid),ensure_ascii=False))
    fetched=sum(r["status"]=="fetched" for r in results)
    if not fetched:
        raise SystemExit("FAIL: all sources unavailable")
    with open("api-probe-result.json","w",encoding="utf-8") as f:
        json.dump({"status":"review_required","results":results},f,ensure_ascii=False)
    print("API_DOC_POC_PASS",fetched,sum(len(r.get("price_candidates",[])) for r in results),sum(len(r.get("condition_candidates",[])) for r in results))
    print("INFERENCE_API_CALLS 0")
if __name__=="__main__":
    main()
