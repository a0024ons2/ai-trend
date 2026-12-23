"""Source-checked initial baseline, NOT a publication job or automatically updated facts.

Reviewed on 2026-12-23. Only factual summaries of official pages, no copied prose.
Unverified amounts/features are explicitly unknown. This is a bounded initial draft,
not a promise of plan availability, an exhaustive model catalog or a ranking.
"""
import hashlib
import json
import sys
from pathlib import Path
from datetime import datetime,timezone
from . import snapshot as sn
from .snapshot_adapter import PRODUCT_NAMES
from .source_inventory import inventory
from .collectors.oss.sources import MODELS

CHECKED="2026-12-23T07:46:00Z"
# Supplementary official pages independently reviewed. They are not yet automated
# source inventory entries; future refresh must explicitly add tracking or mark stale.
EXTRA={
    "review:chatgpt_jp_plans":("https://chatgpt.com/ja-JP/plans/plus/","comparison"),
    "review:llama_scout_card":("https://huggingface.co/meta-llama/Llama-4-Scout-17B-16E-Instruct","model"),
    "review:gemma_card":("https://huggingface.co/google/gemma-4-12B","model"),
}
CP="review:chatgpt_jp_plans"
CL="prices:claude"
GE="prices:gemini"
MS="prices:microsoft_copilot"
GH="prices:github_copilot"
# value, source ID, conditions. Each value is scoped; missing CMP items stay unknown.
FACTS={
 "chatgpt":{
 "CMP-01":("GPT-6系。Plusの案内にはGPT-6.3の推論モデルが掲載。",CP,"個人向けChatGPTのプラン説明。APIカタログとは別。"),
 "CMP-02":("Free、Go、Plus、Pro（3段階）",CP,"日本語・円表示ページ。Pro料金は最低額。"),
 "CMP-03":("Plus/ProはChatGPTとCodexの利用枠を共有。Plusは5時間と週単位、Proは週単位。Instantのテキスト会話は不正利用防止の条件付きで対象外。","features:chatgpt_limits","対象プラン・アカウント条件あり。固定メッセージ数への換算不可。"),
 "CMP-04":("無料版にも会話・記憶・調査機能があり、Plusで推論・調査の範囲が広がる。",CP,"機能ごとに制限あり。"),
 "CMP-05":("Plusにプロジェクトとタスクの利用枠拡大。",CP,"共有範囲やファイル上限の具体値は未確認。"),
 "CMP-06":("無料版に限定的Codex、Plusはデスクトップ・Web・モバイルで利用枠拡大。",CP,"Plusの利用枠はChatGPTと共通。"),
 "CMP-07":("無料版も画像生成・音声会話を利用可能。Plusは画像生成能力と利用範囲を拡大。",CP,"動画・資料作成の詳細は未確認。"),
 "CMP-09":("GPT-6.2 Sol：入力2 USD、出力10 USD、キャッシュ入力0.10 USD／100万トークン。","api:openai_pricing","Standard、入力272,000トークン以下。長文・キャッシュ書込等は別料金。無料枠未確認。"),
 },
 "claude":{
 "CMP-01":("Claude。API料金表にFable 5.2、Opus 5.6等を掲載。","api:claude_pricing","API掲載モデルであり、各チャットプランの対象モデルは別確認。"),
 "CMP-02":("Free、Pro、Max、Ultra。英語公式ページではMax/Ultraを月100/200ドルと表示。",CL,"Max/Ultraの対象地域・通貨の明示が未確認のため金額欄は保留。"),
 "CMP-03":("Free/Proに5時間・週単位の上限、MaxはProの5倍。Ultraは本人確認済みなら5時間上限なし、週10倍。",CL,"モデル・会話長・ファイルサイズ等で消費が変動する。"),
 "CMP-04":("無料版で会話・Web検索・記憶、Pro以上でResearch。",CL,"利用上限あり。"),
 "CMP-05":("無料版はプロジェクト最大5個。Pro以上にも提供。",CL,"個人向け。共同編集の提供は別確認。"),
 "CMP-06":("Claude CodeはPro・Max・Ultraに含まれる。無料版の表では対象外。",CL,"利用制限を適用。"),
 "CMP-07":("無料版の機能表にもDesign、文書、表計算、スライド、ホワイトボードが掲載。",CL,"動画生成の可否は未確認。"),
 "CMP-08":("コネクタは全個人プラン。Microsoft 365向けClaudeはPro以上。",CL,"連携先ごとの契約・地域条件は別確認。"),
 "CMP-09":("Claude Opus 5.6：基本入力4 USD、出力20 USD／100万トークン。","api:claude_pricing","キャッシュ書込・読込・他機能は別条件。無料API枠未確認。"),
 },
 "gemini":{
 "CMP-01":("Geminiアプリ。PlusにHelium、ProにNeon、UltraはCarbonを含めた拡大アクセス。",GE,"日本向け個人プラン説明。モデルの厳密な最新順位ではない。"),
 "CMP-02":("無料、Google AI Plus、Pro、Ultra（2段階）",GE,"日本向け円表示。"),
 "CMP-03":("Plusは無料版の2倍、Proは4倍。UltraはProに対して5倍または20倍の枠。",GE,"公式の相対上限。機能別具体値や適用条件は異なる。"),
 "CMP-04":("無料版も自動モデル選択、Deep Research、Gemini Live等を提供。",GE,"機能ごとに利用枠あり。"),
 "CMP-05":("無料版にGemini Notebook、Proはノートブック等の上限拡大。",GE,"ChatGPT Projectsと同等とは断定しない。"),
 "CMP-06":("AI ProにGoogle Antigravityの標準エージェントモデル枠、Ultraで拡大。",GE,"開発プラットフォーム別の上限・提供条件あり。"),
 "CMP-07":("無料版に画像生成・編集、AI有料プランには動画生成の利用機能。",GE,"Flow等のクレジットやプラン条件あり。"),
 "CMP-08":("PlusにGmail・Google Vids等、ProにGoogleドキュメント等の連携案内。",GE,"対象アプリ・地域・Googleアカウント条件あり。"),
 "CMP-09":("Gemini 3.5 Flash-Lite：無料枠の入出力0、Standard有料枠は入力0.30 USD・出力2.50 USD／100万トークン。","api:gemini_pricing","出力に思考トークンを含む。無料枠に制限あり、検索グラウンディング等は別扱い。"),
 },
 "microsoft_copilot":{
 "CMP-01":("Microsoftの個人向けAIアシスタント。Microsoft 365での活用を提供。",MS,"GitHub Copilotとは別製品。最新基盤モデルは未確認。"),
 "CMP-02":("Copilot無料版、Microsoft 365 Personal、Family、Premium、Pro。",MS,"日本向け表示。期間限定初月割引を通常料金と混同しない。"),
 "CMP-03":("機能上限と月単位のクレジットは別。Personal/Family/Premium/Proで利用枠が異なる。","features:microsoft_limits","追加クレジットの説明は米国向け。国内条件は未確認。"),
 "CMP-04":("Microsoft 365 Personalは無料版より高度なCopilot Chatを多く使える。",MS,"具体回数・モデルは未確認。"),
 "CMP-07":("Personal等で画像作成の利用枠拡大。Word、Excel、PowerPoint等にもCopilotを提供。",MS,"アプリ内AIは契約所有者のみ等、提供条件あり。"),
 "CMP-08":("Microsoft 365 PersonalのWord、Excel、PowerPoint、OutlookにCopilot搭載。",MS,"対応端末・契約条件あり。"),
 "CMP-09":("組織向けMicrosoft 365 Copilot APIは、ユーザーのCopilotライセンスとE3/E5相当契約が必要。","api:microsoft_api","個人無料チャットの推論APIとは異なる。価格未確認。"),
 },
 "github_copilot":{
 "CMP-01":("開発者向けAI支援。複数事業者のモデルを提供し、無料版は自動モデル選択のみ。",GH,"Microsoft Copilotと別契約。モデル一覧は変動する。"),
 "CMP-02":("Free、Pro、Pro+、Max。Studentは対象者限定。",GH,"個人向けプラン。組織契約は別。"),
 "CMP-03":("Freeのコード補完は月2,000回。月AIクレジット合計はPro 1,500、Pro+ 7,000、Max 20,000。",GH,"クレジットはメッセージ数ではない。基礎枠と追加枠の合計。"),
 "CMP-04":("IDE、GitHub、モバイル等にCopilot Chatを提供。",GH,"機能・プラン・ポリシーにより差がある。"),
 "CMP-06":("IDE補完、Agent mode、クラウドエージェント、コードレビューの比較表を掲載。",GH,"無料版のコードレビューはVS Codeの選択範囲レビューのみ。"),
 "CMP-08":("モデルコンテキストプロトコル（MCP）を機能表に掲載。",GH,"提供範囲はプラン、IDE、管理ポリシー別。"),
 "CMP-09":("GitHub Modelsは2026-07-30に終了。Copilotとは別サービス。","api:github_models","Copilotを一般推論APIとして利用できるとは確認していない。"),
 },
}
# plan ID, amount, region, currency, tax, cycle, source, notes
PLANS={
 "chatgpt":[("free",0,"日本向け円表示","JPY","not_applicable","free",CP,"個人向け"),("go",1400,"日本向け円表示","JPY","unknown","monthly",CP,"Web表示"),("plus",3000,"日本向け円表示","JPY","unknown","monthly",CP,"Web表示"),("pro_minimum",16800,"日本向け円表示","JPY","unknown","monthly",CP,"最低料金。上位2段階は未確認")],
 "claude":[("free",0,"対応地域","USD","not_applicable","free",CL,"無料版"),("pro",20,"米国","USD","excluded","monthly","prices:claude_pro_help","米国表示。日本円は要確認"),("max",None,None,None,"unknown","unknown",CL,"英語ページのドル表示。対象地域・通貨コード未確認"),("ultra",None,None,None,"unknown","unknown",CL,"英語ページのドル表示。対象地域・通貨コード未確認")],
 "gemini":[("free",0,"日本","JPY","not_applicable","free",GE,"Googleアカウントが必要"),("ai_plus",725,"日本","JPY","unknown","monthly",GE,"通常表示"),("ai_pro",2900,"日本","JPY","unknown","monthly",GE,"通常表示"),("ai_ultra_5x",14500,"日本","JPY","unknown","monthly",GE,"Proの5倍の枠"),("ai_ultra_20x",32000,"日本","JPY","unknown","monthly",GE,"Proの20倍の枠")],
 "microsoft_copilot":[("free",None,"日本",None,"unknown","free",MS,"無料版の存在。金額は未登録"),("365_personal",2130,"日本","JPY","unknown","monthly",MS,"割引前表示。初月割引を除く"),("365_family",2740,"日本","JPY","unknown","monthly",MS,"AIは契約所有者のみ"),("365_premium",3200,"日本","JPY","unknown","monthly",MS,"割引前表示。AIは契約所有者のみ"),("365_pro",None,"日本",None,"unknown","unknown",MS,"価格は未確認")],
 "github_copilot":[("free",0,"公式USD表示・地域未指定","USD","not_applicable","free",GH,"組織契約経由で利用していない個人"),("pro",10,"公式USD表示・地域未指定","USD","unknown","monthly",GH,"一部対象者は無料"),("pro_plus",39,"公式USD表示・地域未指定","USD","unknown","monthly",GH,"個人"),("max",100,"公式USD表示・地域未指定","USD","unknown","monthly",GH,"個人")],
}
# Publisher metadata only: license declaration != commercial permission.
HF={
 "llama_scout":("review:llama_scout_card","llama4","画像・テキスト入力"),
 "llama_maverick":("oss:llama_maverick","other","画像・テキスト入力。アクセス申請が必要"),
 "deepseek_flash":("oss:deepseek_flash","mit","画像・テキスト入力"),
 "qwen4":("oss:qwen4","apache-2.0","画像・テキスト入力"),
 "qwen38":("oss:qwen38","apache-2.0","画像・テキスト入力"),
 "mistral_nano":("oss:mistral_nano","other","画像・テキスト入力、プレビュー"),
 "mistral_large":("oss:mistral_large","other","画像・テキスト入力"),
 "gemma":("review:gemma_card","apache-2.0","マルチモーダルのモデルカードを公開"),
}

def build(now=None):
    now=now or datetime.now(timezone.utc)
    stamp=sn.ts(CHECKED)
    if stamp>now:raise sn.Invalid("review date future")
    inv={r["group"]+":"+r["source_id"]:r["url"] for r in inventory()}
    sources={}
    def source(key):
        if key in EXTRA:url,kind=EXTRA[key]
        elif key in inv:
            url=inv[key]
            kind="model" if key.startswith(("oss:","benchmarks:")) else "comparison"
            if key.startswith("news:"):raise sn.Invalid("news is not reviewed here")
        else:raise sn.Invalid("unregistered review source")
        sources[key]={"url":url,"kind":kind,"category":None,"status":"ok",
                     "checked_at":CHECKED,"last_success_at":CHECKED,"document_hash":None}
    def confirmed(value,key,conditions):
        if value is None or not conditions:raise sn.Invalid("review evidence")
        source(key)
        return sn.fact(value,"verified",[key],CHECKED,conditions)
    comparison=[]
    for service in sn.SERVICES:
        facts={k:sn.fact() for k in sn.CMP}
        for field,(value,key,conditions) in FACTS[service].items():
            if field not in facts:raise sn.Invalid("comparison field")
            facts[field]=confirmed(value,key,conditions)
        plans=[]
        for ident,amount,region,currency,tax,cycle,key,note in PLANS[service]:
            source(key)
            f=confirmed(amount,key,note) if amount is not None else sn.fact(status="needs_review",source_ids=[key],checked_at=CHECKED,conditions=note)
            plans.append({"plan_id":ident,"region":region,"currency":currency,"tax":tax,"billing_cycle":cycle,"amount":f,"conditions":note})
        comparison.append({"service_id":service,"name":PRODUCT_NAMES[service],"facts":facts,"plans":plans,"benchmarks":[]})
    models=[]
    def model(provider,name,key,feature,license_tag=None,api_note=None):
        facts={k:sn.fact() for k in sn.OSS}
        facts["OSS-01"]=confirmed(name,key,"公式掲載のモデル。注目対象として選定。")
        facts["OSS-02"]=confirmed(name,key,"確認できたモデル版。最新版であることは未確認。")
        facts["OSS-03"]=confirmed(feature,key,"発行元の説明／メタデータ。性能の独立評価ではない。")
        lic=sn.fact()
        if license_tag:
            lic=confirmed(license_tag,key,"公開メタデータ上のライセンス表記のみ。商用条件・本文は未確認。")
            facts["OSS-07"]=sn.fact(status="needs_review",source_ids=[key],checked_at=CHECKED,conditions="ライセンス表記あり。商用利用の具体条件は要確認。")
        api=sn.fact()
        if api_note:
            api=confirmed(api_note,key,"公式文書での提供案内。アカウント別利用可否・無料枠は未確認。")
            facts["OSS-05"]=api.copy()
        models.append({"model_id":"m_"+hashlib.sha256((provider+"\0"+name).encode()).hexdigest()[:24],"family":provider,"version":name,
                       "release_date":None,"facts":facts,"license_id":lic,"license_url":None,
                       "local_execution":sn.fact(),"api":api,"benchmarks":[]})
    for sid,provider,repo in MODELS:
        key,lic,feature=HF[sid]
        model(provider,repo.split("/",1)[1],key,feature,lic)
    model("Meta Muse","Muse Wonder","benchmarks:muse_news","個人・仕事のエージェント用途を想定したモデル。",api_note="発表時にMeta Model APIとMuse Codeで利用可能と案内。")
    model("Meta Muse","Muse Wonder Full","benchmarks:muse_news","Muse Wonderシリーズの上位モデルとして発表。")
    model("Grok","grok-4.7","benchmarks:grok_models","500kコンテキストのテキストAPIとして掲載。",api_note="200k未満：入力2／出力6 USD、200k以上：入力4／出力12 USD、各100万トークン。")
    s={"schema_version":1,"generated_at":CHECKED,"window_end":CHECKED,"status":"partial",
       "sources":sources,"articles":{},"daily_ids":[],"weekly_ids":[],
       "widget":{c:{"article_id":None,"status":"unconfirmed"} for c in sn.CATEGORIES},
       "comparison":comparison,"llm_oss":models}
    sn.validate(s,now)
    return {"baseline_version":1,"reviewed_at":CHECKED,"publishable":False,"snapshot":s}

def main():
    if len(sys.argv)!=2:raise SystemExit("usage: python -m pipeline.reviewed_baseline NEW_OUTPUT_DIRECTORY")
    root=Path(sys.argv[1]).resolve()
    root.mkdir(exist_ok=False)
    baseline=build();s=baseline["snapshot"]
    path=root/"reviewed-baseline.json"
    with path.open("x",encoding="utf-8") as f:json.dump(baseline,f,ensure_ascii=False,allow_nan=False,indent=2)
    report={"services":len(s["comparison"]),"verified_comparison_fields":sum(f["status"]=="verified" for x in s["comparison"] for f in x["facts"].values()),
            "comparison_fields":len(sn.CMP)*len(sn.SERVICES),"plans":sum(len(x["plans"]) for x in s["comparison"]),
            "verified_plan_amounts":sum(p["amount"]["status"]=="verified" for x in s["comparison"] for p in x["plans"]),
            "models":len(s["llm_oss"]),"source_count":len(s["sources"]),"supplemental_sources":len(EXTRA),
            "verified_numeric_benchmarks":0,"snapshot_bytes":len(sn.encode(s)),"inference_api_calls":0,"publishable":False}
    print("REVIEWED_BASELINE_REPORT "+json.dumps(report,sort_keys=True))
    print("REVIEWED_BASELINE_PASS")
    print("PUBLISHABLE false")

if __name__=="__main__":main()
