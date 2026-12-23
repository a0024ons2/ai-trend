"""Auditable inventory. Fixed collector policies remain the runtime allowlists."""
from .collectors.news import collect as news
from .collectors.prices import compare as prices
from .collectors.features import collect as features
from .collectors.api import collect as api
from .collectors.oss import sources as oss
from .collectors.benchmarks import collect as catalogs,benchmark,repair

def inventory():
    entries=[]
    def add(group,key,url):entries.append({"group":group,"source_id":key,"url":url})
    for sid,category,url,hosts in news.SOURCES:add("news",sid,url)
    for sid,url,kind,region,aliases in prices.SOURCES:add("prices",sid,url)
    for sid,service,url in features.SOURCES:add("features",sid,url)
    for sid,provider,kind,url in api.SOURCES:add("api",sid,url)
    for sid,provider,repo in oss.MODELS:add("oss",sid,"https://huggingface.co/api/models/"+repo)
    for sid,provider,url,hosts,markers in oss.DOCUMENTS:add("oss",sid,url)
    for sid,provider,url in catalogs.SOURCES:add("model_catalog",sid,url)
    add("benchmarks","arena_metadata",benchmark.META_URL)
    for config in catalogs.ARENA_CONFIGS:add("benchmarks","arena_"+config,benchmark.rows_url(config))
    add("benchmarks","muse_news",repair.MUSE_URL)
    add("benchmarks","grok_models",repair.GROK_URL)
    return entries
