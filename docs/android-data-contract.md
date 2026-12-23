# AI Trend — Android配信データ契約と実装引き継ぎ v1

- 作成日：2026-12-23
- 対象：Flutter＋Android Kotlin widget。Androidアプリは未実装。以下は実装開始前の契約。
- API（認証不要 GET）：https://a0024ons2.github.io/ai-trend/snapshot.json
- 正式構造：`schemas/snapshot-v1.schema.json`、追加意味制約：`pipeline/snapshot.py` の validate。
- 共通fixture：`fixtures/snapshot-v1.synthetic.json`（すべて架空。Pagesや本番に公開しない）。
- 実装時点のJSONの値・件数は固定しない。schema_version 1のみ対応、非互換変更は新バージョンで扱う。

## 1. ルート

全キー必須。nullableは値nullを意味し、省略可ではない。

| フィールド | 型/役割 |
|---|---|
| schema_version | 整数1 |
| generated_at | UTC文字列 YYYY-MM-DDTHH:mm:ssZ、データ生成時刻 |
| window_end | UTC文字列、ニュース期間の基準（generated_at以下） |
| status | ok / partial / failed。通常更新はpartial。failedを正常キャッシュとして採用しない |
| sources | ID→Sourceのmap |
| articles | ID→Articleのmap、配信運用最大40件（schema上限200） |
| daily_ids | 記事IDの配列、最大10件 |
| weekly_ids | 記事IDの配列、最大5件 |
| widget | 5分類ID→WidgetSelectionのmap |
| comparison | 5サービスの比較項目 |
| llm_oss | モデル一覧（公開時11、可変、schema最大100） |

分類固定：gpt（GPT）、claude（Claude）、gemini（Gemini）、copilot（Copilot）、llm_oss（その他LLM・OSS）。
サービス固定：chatgpt、claude、gemini、microsoft_copilot、github_copilot。Copilot系列は比較で別製品。

## 2. 記事・ウィジェット

Article：id, category, title_ja, summary_ja, published_at, date_precision, importance, source_ids, url, summary_origin。

- idは `a_` + 正規化URLのSHA-256先頭24桁。articlesのキーと一致。
- published_atが日付精度 timestamp のもののみ採用。日付不明は表示対象にしない。提供開始日等と混同しない。
- Daily：window_endの直近24h（下限含まない、上限含む）、Weekly：直近7日、サーバーの配列順で表示。端末時刻で選び直さない。時刻が古い場合は旧世代であることを表示。
- importanceは high/mediumのみ。高・中の文字も併記、低重要記事で枠を埋めない。
- summary_origin=ai はAI要約。現行title_jaは「要約：」＋要約短文で、原文の翻訳見出しではない。この区別を維持。
- HTTPS原文をOSブラウザで開く。アプリ内WebViewや任意コマンド実行なし。

WidgetSelection：article_id（nullable）、status。

| status | 画面表示 |
|---|---|
| ok | 選定済み記事 |
| no_update | 重要な更新なし（確認できた情報源範囲内） |
| partial | 取得不足。記事があれば記事＋不足表示、nullなら取得不足 |
| unconfirmed | 未確認／取得できず。記事なし |

記事nullをすべて「ニュースなし」としない。全分類情報不足があり得る。Daily/Weekly 0件も正常ケース。status=partial時の0件は「対象記事なし／取得不足あり」と表示し、世界全体にニュースがないと断定しない。

## 3. 比較・LLM・OSS

Source: url, kind(news/comparison/model/benchmark), category(nullable), status(ok/partial/failed), checked_at, last_success_at(nullable), document_hash(nullable)。checked_atは取得試行または手動確認時刻、last_success_atは成功時刻。document_hashは取得文書のhashであり値の正確性を単独で保証しない。

Fact: value(string/number/boolean/null), status, source_ids(array), checked_at(nullable), conditions(nullable)。

| Fact.status | 表示・意味 |
|---|---|
| verified | 確認済み（checked_atと出典を表示） |
| needs_review | 要確認。旧値がある場合は「前回確認値」として日付付きで表示。nullなら要確認のみ |
| stale | 旧情報／取得失敗等。値と元の確認日を表示、最新保証なし |
| unknown | 未確認（null） |
| not_applicable | 対象外（null） |

false、0、null、空配列はそれぞれ異なる意味。nullを無料・非対応・0円と解釈しない。Factのchecked_atとSource.checked_at、アプリ取得時刻、generated_atを混ぜない。

Comparison: service_id, name, plans, facts, benchmarks。factsは CMP-01〜CMP-11 の固定キー。
- CMP-01 概要・最新モデル、02 料金、03 利用制限、04 チャット、05 プロジェクト、06 コード、07 その他生成、08 外部連携、09 API、10 ベンチマーク、11 注目新機能。
- Plan: plan_id, region, currency, tax, billing_cycle, amount(Fact), conditions。料金は地域、通貨、税、月/年/使用量等の単位を併記。未確認や地域が違う料金を単純比較しない。
- Benchmark: model, version, task, metric, value(Fact), unit, dataset, evaluation_conditions, measurement_date, publication_date, data_license, attribution。現行は空配列。異条件をランキングしない。必要情報を欠く場合は未確認、存在しない数値を補わない。

LLM: model_id, family, version, release_date, facts, license_id(Fact), license_url, local_execution(Fact), api(Fact), benchmarks。factsは OSS-01〜OSS-08 の固定キー。
- OSS-01 一覧・名称、02 モデル版、03 特徴、04 無料利用、05 API、06 ローカル実行、07 ライセンス・商用条件、08 ベンチマーク。
- license_idでの表記確認は商用利用許可の確認ではない。モデル版の存在と最新版の確認、オープンウェイトとOSSを区別する。
- 現在のデータには空/null/要確認が多数ある。すべての項目を画面上で参照可能にするが、空の情報に架空の説明を生成しない。

## 4. Android構成とキャッシュ契約（実装方針）

1. Android側Kotlin CacheRepositoryを単一writerにし、アプリ・Widgetは共通の正常世代を読む。
2. 配信URL固定、HTTPS GET、タイムアウト・サイズ上限500,000 UTF-8バイト（展開後）・不正応答拒否。HTTP条件付きGET（ETag/Last-Modifiedが提供された場合）を利用。予期しないredirect/URLは拒否。
3. UTF-8/JSON/必須型/schema_version/参照・ID整合性/カテゴリ・サービス集合・時刻・値状態を検証。既存Python validateと同じfixtureで意味制約テスト。重複JSONキーや非有限数値も拒否。構造だけでなく意味検証を行う。
4. generated_at future・window_endの順序異常・古い世代（取り込み済みより古い）を拒否。等時刻で内容が違えば棄却。同一正常世代のHTTP 304/同一データは書き換えない。ネットワーク障害/不正/超過/非対応schemaは前回正常値を維持。
5. 検証後、アプリ専用領域へ一時ファイル→原子的置換。排他、クラッシュ時の旧値保持、端末オフライン・再起動をテスト。
6. FlutterはPlatform Channelから同一キャッシュ読取・refresh要求。Channel名や実装詳細はPoCで確定（未実装）。WidgetはKotlin CacheRepositoryを直接読取。個別ネットワークを設けない。
7. 自動取得はWorkManager unique periodic work 6hを暫定、起動時/ウィジェット追加時取得、前回取得30分以内はスキップ、手動連打を抑止。自動取得の通信量を端末で制限/実測（目標2MB/日）。失敗を含む取得回数の上限設計はPoCで確定。
8. 36h以上同じgenerated_atなら更新遅れ（暫定）。アプリ表示はJST。取得時刻は別に記録し「最終データ更新」にはgenerated_atを使う。
9. 画面遷移はallowlistの news/comparison/oss のみ（暫定route名）。起動済み・停止中の両方から正しいタブを開く。記事IDは許可済み参照のみ。
10. ログインなし、秘密鍵なし、個人情報・計測SDK・広告なし。インターネット権限を基本。

## 5. 試験ケース

`fixtures/snapshot-v1.synthetic.json` は固定時刻2026-12-23T00:00:00Zの架空データ。時刻を注入してfixture検証する。開発端末の実時刻で後日読み込む場合は意図的に更新遅れになる。fixtureを本番キャッシュとして配布しない。テスト時は通信をモック、example.comを実際に取得しない。

- 正常fixture：5分類、5サービス、Daily/Weekly、Article参照、Factの5状態、数値0/false/null。
- widget：ok/partial/no_update/unconfirmedのすべて。
- 合成変更：500,000バイト超、schema_version=2、ID重複、参照切れ、source種別不整合、未来日時、7日境界、未知キー、非HTTPS、壊れたJSON、0件。
- 旧世代と新世代を用意し、正常更新・304・タイムアウト・HTTP 404/500・同世代不一致・取得途中クラッシュで旧値が保持されること。
- 画面：文字拡大、3タブ、日付と重要度、要確認値、条件付き料金、外部ブラウザ、オフライン。
- Widget：4×3と4×4、両方同時配置、長文、省略、下部3リンク、再起動、省電力状態と更新遅れ。
- 本番接続は契約テスト後に確認：URLへGETのみ。GETでAI APIの呼び出しは発生しない。
- 性能目標：キャッシュ起動2秒、切替1秒、APK50MB、端末データ5MB、自動配信通信2MB/日、バッテリー実測。未達を記録し合意する。

## 6. 初期画面設計の前提

Flutter Material系、スマートフォン縦。3タブはニュース・サービス比較・LLM/OSS。
ニュースが初期画面。比較は横スクロールと項目詳細、OSSは一覧/詳細、設定は補助画面。ウィジェットはAndroid Kotlin RemoteViewsの4×3と4×4。
最小OSはAndroid 10/API29暫定。Windows上のFlutter環境・既存moto g64 5G(Android 15/API35)でPoC。SDKや依存バージョンを現環境で確認し確定する。
