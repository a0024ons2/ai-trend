import hashlib,json,time
from datetime import datetime,timezone
from urllib.error import HTTPError,URLError
from .collect import SOURCES,MAX_BYTES,fetch_chain,allowed,FetchBlocked
from .benchmark import model_candidates
def main():
    catalog=[];sources=[]
    for sid,provider,url in SOURCES:
        status={"source":sid,"provider":provider,"url":url,"status":"unavailable"}
        try:
            time.sleep(0.6)
            raw,mime,final,hops=fetch_chain(sid,url,MAX_BYTES,check_robots=allowed)
            if mime not in ("text/plain","text/markdown","text/x-markdown"):
                raise ValueError("markdown expected")
            rows,capped=model_candidates(provider,raw.decode("utf-8-sig"))
            catalog.extend(rows)
            status.update(status="fetched",models=len(rows),capped=capped,final_url=final,
                          document_hash=hashlib.sha256(raw).hexdigest())
        except (HTTPError,URLError,TimeoutError,ValueError,OSError) as exc:
            status.update(status="unavailable",error_type=type(exc).__name__)
        status["checked_at"]=datetime.now(timezone.utc).isoformat()
        sources.append(status)
    with open("catalog-result.json","w",encoding="utf-8") as f:
        json.dump({"catalog":catalog,"sources":sources},f,ensure_ascii=True)

if __name__=='__main__':
    main()
