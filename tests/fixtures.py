from datetime import datetime,timedelta,timezone
from pipeline.snapshot import *
BASE=datetime(2026,12,23,0,0,tzinfo=timezone.utc)
def make_fixture(window=BASE):
    at=stamp(window);sources={}
    for c in CATEGORIES:
        sources["news:"+c]={"url":"https://news.example.com/"+c,"kind":"news","category":c,"status":"ok","checked_at":at,"last_success_at":at,"document_hash":None}
    sources["cmp:seed"]={"url":"https://info.example.com/plan","kind":"comparison","category":None,"status":"ok","checked_at":at,"last_success_at":at,"document_hash":"a"*64}
    sources["model:seed"]={"url":"https://models.example.com/seed","kind":"model","category":None,"status":"ok","checked_at":at,"last_success_at":at,"document_hash":"b"*64}
    sources["bench:seed"]={"url":"https://metrics.example.com/test","kind":"benchmark","category":None,"status":"ok","checked_at":at,"last_success_at":at,"document_hash":"c"*64}
    articles={}
    for j,c in enumerate(CATEGORIES):
        for i in range(3):
            url="https://news.example.com/"+c+"/"+str(j*3+i)
            ident=article_id(url)
            articles[ident]={"id":ident,"category":c,"title_ja":"合成ニュース"+str(j*3+i),"summary_ja":"架空の試験データです。","published_at":stamp(window-timedelta(hours=i+1)),"date_precision":"timestamp","importance":"high" if i==0 else "medium","source_ids":["news:"+c],"url":url,"summary_origin":"manual"}
    comp=[{"service_id":s,"name":s,"facts":{k:fact() for k in CMP},"plans":[],"benchmarks":[]} for s in SERVICES]
    comp[0]["facts"]["CMP-01"]=fact("合成基準値","verified",["cmp:seed"],at)
    comp[0]["plans"]=[{"plan_id":"synthetic","region":"JP","currency":"JPY","tax":"unknown","billing_cycle":"monthly","amount":fact(1000,"verified",["cmp:seed"],at),"conditions":"合成データ"}]
    model={"model_id":"synthetic-model","family":"架空モデル","version":"synthetic-v1","release_date":None,
           "facts":{f:fact() for f in OSS},"license_id":fact(),"license_url":None,"local_execution":fact(),"api":fact(),"benchmarks":[]}
    daily,weekly,widget=select(articles,window,{c:"complete" for c in CATEGORIES})
    return {"schema_version":1,"generated_at":at,"window_end":at,"status":"partial","sources":sources,"articles":articles,
            "daily_ids":daily,"weekly_ids":weekly,"widget":widget,"comparison":comp,"llm_oss":[model]}

def partial_fixture(window):
    s=make_fixture(window);src=s["sources"]["cmp:seed"];src.update(status="failed",last_success_at=None,document_hash=None)
    s["comparison"][0]["facts"]["CMP-01"]=fact(status="needs_review")
    s["comparison"][0]["plans"]=[]
    return s
