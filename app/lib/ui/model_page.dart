import 'package:material_ui/material_ui.dart';
import '../data/snapshot.dart';
import '../data/external_links.dart';
import 'presentation.dart';
import 'fact_details.dart';

const modelTopics = <String, String>{
  'OSS-01': 'モデル概要',
  'OSS-02': 'モデル版',
  'OSS-03': '特徴・得意分野',
  'OSS-04': '無料利用・条件',
  'OSS-05': 'API提供・条件',
  'OSS-06': 'ローカル実行',
  'OSS-07': 'ライセンス・商用条件',
  'OSS-08': '性能・ベンチマーク',
};

const modelFilters = <String, String>{
  'all': 'すべて',
  'license': 'ライセンス表記確認済み',
  'api': 'API情報確認済み',
  'local': 'ローカル実行可（確認済み）',
};

/// A license identifier is not evidence of commercial permission.
/// A positive local-execution filter requires an explicit verified boolean.
bool matchesModel(LlmModel model, String query, String filter) {
  final terms = query.trim().toLowerCase().split(RegExp(r'\s+'));
  final searchable = '${model.family} ${model.version ?? ''} ${model.modelId}'.toLowerCase();
  if (!terms.every(searchable.contains)) return false;
  return switch (filter) {
    'license' => model.licenseId.status == 'verified' &&
        model.licenseId.value is String &&
        (model.licenseId.value as String).trim().isNotEmpty,
    'api' => model.api.status == 'verified' && model.api.value != null,
    'local' => model.localExecution.status == 'verified' && model.localExecution.value == true,
    _ => filter == 'all',
  };
}

String modelFreeValue(Fact? fact) {
  if (fact?.value == true) return '利用可';
  if (fact?.value == false) return '利用不可';
  return factValue(fact);
}

String _preview(Fact? fact, {String? value}) {
  final f = fact;
  final text = value ?? factValue(f);
  if (f == null || f.value == null) return text;
  return '$text（${factState(f.status)}）';
}

class ModelPage extends StatefulWidget {
  const ModelPage({super.key, required this.snapshot});
  final Snapshot snapshot;
  @override
  State<ModelPage> createState() => _ModelPageState();
}

class _ModelPageState extends State<ModelPage> {
  final _search = TextEditingController();
  String _query = '';
  String _filter = 'all';

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final models = widget.snapshot.llmOss;
    final filtered = models.where((m) => matchesModel(m, _query, _filter)).toList();
    final theme = Theme.of(context);
    return ListView.builder(
      key: const PageStorageKey('model-list'),
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
      itemCount: filtered.length + 1,
      itemBuilder: (context, index) {
        if (index == 0) {
          return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('モデル一覧', style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700)),
            const SizedBox(height: 4),
            const Text('公開ウェイト・商用・API専用モデル等を含みます。すべてがOSSという意味ではありません。'),
            const SizedBox(height: 12),
            TextField(
              key: const Key('model-search'),
              controller: _search,
              onChanged: (value) => setState(() => _query = value),
              decoration: InputDecoration(
                labelText: 'モデル名・バージョンを検索',
                prefixIcon: const Icon(Icons.search),
                suffixIcon: _query.isEmpty ? null : IconButton(
                  key: const Key('clear-model-search'),
                  tooltip: '検索をクリア',
                  onPressed: () => setState(() { _search.clear(); _query = ''; }),
                  icon: const Icon(Icons.close),
                ),
                border: const OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 8),
            Wrap(spacing: 6, runSpacing: 4, children: [
              for (final option in modelFilters.entries)
                ChoiceChip(key: Key('model-filter-${option.key}'), label: Text(option.value),
                  selected: _filter == option.key,
                  onSelected: (_) => setState(() => _filter = option.key)),
            ]),
            const SizedBox(height: 8),
            Text(_query.trim().isEmpty && _filter == 'all'
                ? '${models.length}モデル' : '表示 ${filtered.length} / ${models.length}モデル',
              key: const Key('model-count')),
            const SizedBox(height: 8),
            if (filtered.isEmpty)
              Padding(padding: const EdgeInsets.symmetric(vertical: 20), child: Text(
                models.isEmpty ? '配信モデル情報なし' : 'この条件に一致するモデルなし。未確認は非対応を意味しません。',
                key: const Key('model-empty'))),
          ]);
        }
        final model = filtered[index - 1];
        return _ModelTile(model: model, snapshot: widget.snapshot);
      },
    );
  }
}

class _ModelTile extends StatelessWidget {
  const _ModelTile({required this.model, required this.snapshot});
  final LlmModel model;
  final Snapshot snapshot;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final facts = model.facts;
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: InkWell(
        key: Key('model-${model.modelId}'),
        borderRadius: BorderRadius.circular(12),
        onTap: () {
          FocusScope.of(context).unfocus();
          Navigator.of(context).push(MaterialPageRoute<void>(
            builder: (_) => _ModelDetail(model: model, snapshot: snapshot)));
        },
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(model.family, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
            Text(model.version ?? '版未確認'),
            const SizedBox(height: 8),
            Text('特徴：${_preview(facts['OSS-03'])}', maxLines: 3, overflow: TextOverflow.ellipsis),
            const SizedBox(height: 5),
            Text('ライセンス表記：${_preview(model.licenseId)}', maxLines: 2, overflow: TextOverflow.ellipsis),
            Text('無料利用：${_preview(facts['OSS-04'], value: modelFreeValue(facts['OSS-04']))}', maxLines: 2, overflow: TextOverflow.ellipsis),
            Text('API：${_preview(model.api)}', maxLines: 2, overflow: TextOverflow.ellipsis),
            Text('ローカル実行：${_preview(model.localExecution)}', maxLines: 2, overflow: TextOverflow.ellipsis),
            const SizedBox(height: 8),
            Row(children: [
              Expanded(child: Text('詳細・出典', style: theme.textTheme.labelLarge)),
              const Icon(Icons.chevron_right),
            ]),
          ]),
        ),
      ),
    );
  }
}

class _ModelDetail extends StatelessWidget {
  const _ModelDetail({required this.model, required this.snapshot});
  final LlmModel model;
  final Snapshot snapshot;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final facts = model.facts;
    final url = model.licenseUrl;
    return Scaffold(
      appBar: AppBar(title: const Text('モデル詳細')),
      body: SafeArea(child: ListView(
        key: const Key('model-detail-list'),
        padding: const EdgeInsets.all(16),
        children: [
          Text(model.family, style: theme.textTheme.headlineSmall),
          Text(model.version ?? '版未確認', style: theme.textTheme.titleMedium),
          Text('公開日：${model.releaseDate ?? '未確認'}'),
          const SizedBox(height: 8),
          const Text('確認できた版を表示しています。最新版・OSS・商用利用可とは限りません。'),
          for (final topic in modelTopics.entries)
            Card(
              key: Key('oss-section-${topic.key}'),
              margin: const EdgeInsets.only(top: 10),
              child: Padding(
                padding: const EdgeInsets.all(14),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(topic.value, style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
                  const SizedBox(height: 8),
                  if (topic.key == 'OSS-04')
                    FactDetails(fact: facts[topic.key], snapshot: snapshot,
                      displayValue: modelFreeValue(facts[topic.key]))
                  else
                    FactDetails(fact: facts[topic.key], snapshot: snapshot),
                  if (topic.key == 'OSS-05') ...[
                    const Divider(),
                    const Text('API提供の記録', style: TextStyle(fontWeight: FontWeight.w600)),
                    FactDetails(fact: model.api, snapshot: snapshot),
                    const Text('API提供は無料枠・アカウント別利用可否を保証しません。'),
                  ],
                  if (topic.key == 'OSS-06') ...[
                    const Divider(),
                    const Text('ローカル実行可否の記録', style: TextStyle(fontWeight: FontWeight.w600)),
                    FactDetails(fact: model.localExecution, snapshot: snapshot),
                    const Text('必要メモリ・GPU・実行ライブラリの条件は出典で確認してください。'),
                  ],
                  if (topic.key == 'OSS-07') ...[
                    const Divider(),
                    const Text('ライセンス表記', style: TextStyle(fontWeight: FontWeight.w600)),
                    FactDetails(fact: model.licenseId, snapshot: snapshot),
                    const Text('ライセンス表記の確認だけでは、商用利用・再配布の許可は確定しません。'),
                    if (url != null) ...[
                      const SizedBox(height: 8),
                      Text(url.toString()),
                      TextButton.icon(
                        key: const Key('open-license'),
                        onPressed: () async {
                          final ok = await openExternalLink(url);
                          if (!ok && context.mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              const SnackBar(content: Text('リンクを開けませんでした。')));
                          }
                        },
                        icon: const Icon(Icons.open_in_new),
                        label: const Text('ライセンス文書を開く'),
                      ),
                    ] else
                      const Text('ライセンス文書URL未確認'),
                  ],
                  if (topic.key == 'OSS-08') ...[
                    const Divider(),
                    const Text('異なる評価条件の数値は順位付けしません。'),
                    if (model.benchmarks.isEmpty) const Text('評価記録なし・同条件データ未確認'),
                    for (final benchmark in model.benchmarks)
                      BenchmarkDetails(benchmark: benchmark, snapshot: snapshot),
                  ],
                ]),
              ),
            ),
        ],
      )),
    );
  }
}
