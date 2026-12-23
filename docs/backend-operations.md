# AI Trend — バックエンド運用・引き継ぎ（Phase 2-4）

- 作成日：2026-12-23 JST
- 基準：承認済み 要件定義 v1.0、基本設計 v0.2、snapshot v1実装
- 状態：**収集・配信・差分更新の主要機能を実装済み。初回定期実行と情報品質・初期版受入は未完了。**
- リポジトリ：https://github.com/a0024ons2/ai-trend （Public）
- 配信先：https://a0024ons2.github.io/ai-trend/snapshot.json
- 本書は従来の `docs/backend-foundation.md` の作成当時の状態記述を更新する運用上の基準。技術的な履歴は旧文書に残す。

## 1. 確認済み結果

| 項目 | 確認結果・証跡 |
|---|---|
| 接続確認 | Pages connectivity probe #51288698704 成功 |
| 初回公開 | Initial production snapshot #51290599469 成功、公開HTTP 200・checksum一致 |
| 差分更新 | Production daily refresh #51292593506 成功、build/deploy/verify全成功 |
| テスト | Python標準ライブラリの回帰テスト356件成功（本番差分更新時） |
| 定期起動 | mainのコミット 668ee3c0dd0beb39e5119783ba13cb10397fdc7f で設定確認。初回予定 2026-12-24 06:05 JST、実行未確認 |
| 配信契約 | schema_version=1、JSON SchemaとPython定義一致を確認 |

差分更新の最新確認（2026-12-23 18:02 JST、workflowログによる。現在値は今後変わる）：

- 17記事、Daily 5件、Weekly 5件、ウィジェット代表3分類。
- 55自動監視ソース＋3手動補足＝58ソース。11モデル、5製品。
- 比較情報40件の値を保持、料金18件の金額を保持。比較55項目の状態は needs_review 37、stale 6、unknown 12、verified 0。
- 自動モデル候補6、ベンチマーク候補30は公開値へ昇格していない。
- 68,346バイト、Gemini 6回/実行、入力25,970バイト、停止理由 budget_limit（内部の安全上限）。
- 旧世代 2026-12-23T08:51:32Z → 新世代 2026-12-23T09:02:14Z、公開checksum一致。
- 参照：[実行ログ](https://github.com/a0024ons2/ai-trend/actions/runs/51292593506)

## 2. 構成・データの流れ

```text
公式公開情報 → collector (固定URL・取得制限)
  → review-bundle.json (一時、公開不可)
  → Gemini enrichment (専用Secrets、制限付き、候補のみ)
  → enriched-review-bundle.json (一時、公開不可)
  → snapshot_adapter (検証・記事選別、比較値の自動承認なし)
  → refresh_snapshot / diff_update (既存公開JSONに差分を反映)
  → schema+意味検証 → 2ファイルのPages artifact → deploy → HTTP/checksum検証
  → Androidが配信済みJSONだけを取得 (アプリからAI APIを呼ばない)
```

- `pipeline/collectors/`：情報源別の収集・解析
- `pipeline/collect.py`：候補収集、`pipeline/enrich.py`：要約・抽出・制限・限定リトライ
- `pipeline/snapshot.py` と `schemas/snapshot-v1.schema.json`：契約定義
- `pipeline/snapshot_adapter.py`：候補→公開形と同じプレビュー（未承認）
- `pipeline/reviewed_baseline.py`：初回手動レビュー済み値（2026-12-23時点）
- `pipeline/diff_update.py`：差分と確認状態の遷移
- `pipeline/publish_snapshot.py`：初回限定公開、HTTP取得の共通関数
- `pipeline/refresh_snapshot.py`：既存公開データ必須の通常更新・公開後検証
- `config/limits.json`：費用・件数・容量ガード。allow_publication=false はPoC／候補生成の公開不可方針。専用Pages workflowが検証を経て公開する。安易に true に変更しない。
- `config/source-inventory.json`：固定監視ソースの棚卸し。変更時はcollectorの実際のポリシーと一致させる。
- `fixtures/snapshot-v1.synthetic.json`：架空のアプリ試験用。Pagesに公開・混入しない。

## 3. 日常運用

- GitHub Actions → **Production daily refresh** のみが通常の本番更新。
- 毎朝06:05 JST（cron `5 21 * * *` UTC）。混雑等で実行が遅れる・実行されないことがある。7時閲覧は目標。
- 手動更新は開発・障害復旧用。AI Studioで利用状況、無料枠、課金未設定を確認してから Run workflow → main → confirm_refresh をチェック → 1回実行。
- **スマホの手動再取得はJSON GETのみ。Actions手動実行やAI再生成とは別。**
- 初回公開・接続確認のworkflowを運用中に再実行しない（既存snapshot検出で停止する設計）。
- 同一Pages更新は concurrency group ai-trend-pages で排他。cancel-in-progress=false。
- 最初の7日間、毎日 Actionsの結果、公開JSONの generated_at、ニュース分類・不足、Gemini利用量と課金状況を確認。アプリ開発は平行して進めてよい。
- その後月1回を目安に、失敗・定期実行状態・情報源取得・比較レビュー滞留・課金・依存更新を確認。
- Public repoでは長期（60日）無活動でschedule自動無効化の可能性がある。Actionsで状態を確認し、必要ならEnable workflow。形だけのGitコミットで回避しない。

## 4. 障害時の判断

| 観測 | 対応 |
|---|---|
| build失敗・deployスキップ | 前回公開世代をGETして確認。ログの最初の失敗を調査。むやみに再実行しない |
| API 502/503/504 | 最大2回の限定リトライ、待ち10/30秒＋上限内のRetry-After。全件失敗なら旧データ保持。成功分が妥当なら部分更新 |
| 403/429/モデル404、認証・不正出力 | 通常更新停止。キー設定・モデル提供状況・使用量を確認。別の課金済みキーや有料モデルへの自動切替はしない |
| budget_limit | 1実行の安全上限。処理済みデータが妥当ならpartial。外部quotaエラーや課金開始を意味しない |
| snapshot GETが404/503、JSON破損、旧値不正 | 初回として再生成しない。更新停止し原因確認 |
| deployは成功、verify失敗 | 既に新データが公開された可能性あり。時間を置き公開JSONの世代・SHA・HTTP状態を確認。直ちに初回公開や全job再実行しない |
| 古い世代が残っている | 失敗/未実行の可能性。更新日時を変更しない。端末も古いデータと表示 |
| 予期しない変更・費用・キー露出疑い | Actionsの該当workflowをDisable、走行中ジョブも必要に応じCancel。キーを失効/再発行しSecretsに登録。公開ログや履歴にキーを貼らない |

- Pagesの成果物保持は1日設定。通常ログの保存期間はGitHub側設定による。生成ニュースをGitへ毎日コミットしない。
- 配信済みデータが破損・消失した場合、直近の正常なPages artifactまたは正常データを手動確認する。期限切れの場合は復元材料が残っていない可能性がある。**現時点では復旧専用workflowは未実装**。正常JSONとchecksumを確認した上で復旧手順を別途設計・検証し、承認後に実行する。端末の旧キャッシュは復旧用サーバーデータと混同しない。
- 停止時は GitHub Actions → Production daily refresh → メニュー → Disable workflow。復旧後にEnable workflow。設定の最新詳細は下記の公式文書。

## 5. 費用・セキュリティ

- 専用Google AI Studioプロジェクトの無料枠・課金未リンクを前提。アカウントの請求額・設定の継続状態はここでは独立確認できていないため、利用者が要確認。無料提供条件の変更時は停止して相談。
- Geminiモデルは設定で固定、1実行8リクエスト（リトライ込み）・入力合計30,000バイト・1要求出力最大1,000トークン・要求間隔5秒以上。通常1日1実行、31日最大248回の想定。手動実行・障害時再実行の分は追加。アカウント全体の日次quota使用量を集計する別仕組みは未実装。
- 公開標準ランナー、Pages、追加DBなし。収集時に個人情報を入力しない。
- GeminiキーはGitHub Actions Secrets `GEMINI_API_KEY` のみ。公開データ・APK・Git・ログ・文書にキーを置かない。
- 公開用artifactはindex.htmlとsnapshot.jsonのみ。deploy jobだけPages書込みとOIDC権限、固定SHAのActionsを使用。
- 外部取得データやAIの応答は命令ではなく不信データとして扱う。

## 6. 要件との照合・未解決課題

| 要件群 | 現状 | 受入前の作業 |
|---|---|---|
| NEWS-01〜08 | サーバーの24h/7日、5分類、日本語AI要約、重要度、出典、重複排除、部分状態を実装・本番検証 | Android表示、記事品質サンプル確認、全5分類の不足改善 |
| CMP-01〜11 | 5製品×11項目の型・比較値保持を実装。40値はあるが定期差分後は確認済み0件 | 実データ再レビューと更新経路、欠損項目の確認。CMP-10数値ベンチマーク未公開、CMP-08/11等も不足 |
| OSS-01〜08 | 11モデルの一覧・版・特徴。ライセンス表記8件、API情報2件、無料条件・ローカル実行・商用条件・ベンチマーク未確認多数 | ライセンス実条件、無料/API/ローカル、出典付きベンチマーク・モデル範囲を見直す |
| 毎日収集・差分・配信 | 手動の実際の本番更新は成功 | 初回定期実行確認、7日間の継続確認 |
| 500KB制限 | 68,346バイトの実績。上限500,000バイトを検証 | 継続監視 |
| UI-01〜08、WGT-01〜10 | 未実装 | Android技術PoC→3画面・オフライン→両widget |
| 費用0円・セキュリティ | ガード実装 | 実請求状態・7日間運用・鍵非露出確認 |
| APK・性能・実機受入 | 未実施 | 署名、更新、配布、起動・通信量・電池等の実測 |

### 優先改善候補

1. **比較値レビューの更新経路（MUST）**：初回の手動レビュー元は文書hash未設定。成功取得だけでは同一内容を証明できず、差分処理は verified を needs_review/stale に落とす。既存値、根拠、確認日は残るが、通常workflowには再承認・新モデル昇格の仕組みがない。再レビュー内容と対象hashの対応付け、承認済み値だけの更新、未変更値維持、明示的な候補の確認方法を設計し、受入前に実装・検証する。AIの自動承認はしない。候補の詳細は通常実行後に破棄されるため、レビュー専用の安全な取得方法も必要。
2. **比較・OSSの未確認MUST補完**：機能/料金/API/上限、ベンチマークの同条件・測定日・再配布ライセンス、OSS商用・ローカル実行・無料条件を確認。数値や条件を確認できなければ未確認と表示して、受入時に不足を相談する。
3. **補足ソース3件の自動監視**：review:chatgpt_jp_plans、review:llama_scout_card、review:gemma_card。URL・取得条件・根拠・テストを確認して追加。既存値は根拠なしに復活させない。
4. **ニュースソースの幅**：その他LLM・OSSのニュース取得元は限定的。DeepSeek/Qwen/Mistral/Grok等の公式リリース/ブログを候補にし、日付・取得条件・分類を検証。Meta Museはその他LLM対象として既にモデル情報に含まれる。
5. **LibreChat（保留した微修正候補）**：AI統合プラットフォームとしてその他LLM・OSS分類の関連ツール候補。モデルそのものと区別し、公式GitHub/リリースノート等の取得可否、関連性、ライセンスを検証してから追加。今は対象追加を自動化していない。
6. **費用と品質のバランス**：news優先処理で機能レビュー処理0件の実績がある。無料枠拡大・有料化ではなく、根拠のある差分への入力削減、ニュースと比較の配分、候補キャッシュを検討。課金や複雑化は事前相談。
7. **復旧用運用**：旧artifactの有効期限と手動復旧の検証、必要なら安全な復旧workflowを追加。長期履歴DBや毎日Gitコミットは導入しない。

## 7. 次工程と受入

- Phase 2-4：運用・データ契約・課題の引き継ぎ（本書）。
- Phase 3-0：WindowsのFlutter/Android環境確認、合成fixtureでデータ解析・CacheRepository/Platform Channelの技術PoC、Android基本ウィジェットの早期実寸確認。
- Phase 3：3タブ画面、比較詳細、LLM・OSS、手動取得、オフライン、出典。
- Phase 4：4×3/4×4、バックグラウンド更新、直接起動。
- Phase 5：上記MUST品質課題・復旧を解消、7日間試用、全受入条件、署名APK。

サーバー契約の型が安定しているため、端末実装は着手可。ただし、上記品質課題は受入完了に読み替えない。UI開発中も残課題として追跡し、レビュー更新方式は可能な限り早めに着手する。

## 8. 公式運用資料
- [GitHub Actions: workflowの無効化・再有効化](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows)
- [GitHub Actions: 起動イベント・schedule](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)
- [GitHub Actions: artifactのダウンロード](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts)
