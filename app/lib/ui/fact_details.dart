import 'package:material_ui/material_ui.dart';
import '../data/snapshot.dart';
import '../data/external_links.dart';
import 'presentation.dart';

/// The status and date belong to the individual fact, not to the snapshot.
class FactDetails extends StatelessWidget {
  const FactDetails({super.key, required this.fact, required this.snapshot,
    this.displayValue});
  final Fact? fact;
  final Snapshot snapshot;
  final String? displayValue;

  @override
  Widget build(BuildContext context) {
    final f = fact;
    final theme = Theme.of(context);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(displayValue ?? factValue(f), style: theme.textTheme.bodyLarge),
      const SizedBox(height: 4),
      Text(factState(f?.status ?? 'unknown'),
        style: theme.textTheme.labelLarge?.copyWith(
          color: f?.status == 'verified' ? theme.colorScheme.primary : theme.colorScheme.onSurfaceVariant)),
      Text('項目確認：${f?.checkedAt == null ? '未確認' : '${jstDateTime(f!.checkedAt)} JST'}'),
      if (f?.conditions != null) Text('条件：${f!.conditions}'),
      if (f == null || f.sourceIds.isEmpty)
        const Text('出典なし')
      else
        ExpansionTile(
          tilePadding: EdgeInsets.zero,
          childrenPadding: const EdgeInsets.only(bottom: 8),
          title: Text('出典 ${f.sourceIds.length}件'),
          children: [
            for (final id in f.sourceIds)
              if (snapshot.sources[id] case final Source source)
                _EvidenceLink(source: source),
          ],
        ),
    ]);
  }
}

class _EvidenceLink extends StatelessWidget {
  const _EvidenceLink({required this.source});
  final Source source;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 6),
    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(source.url.toString()),
      Text('情報源：${switch (source.status) {
        'ok' => '取得成功', 'partial' => '一部取得', _ => '取得失敗',
      }}'),
      Text('情報源確認：${jstDateTime(source.checkedAt)} JST'),
      TextButton.icon(
        onPressed: () async {
          final ok = await openExternalLink(source.url);
          if (!ok && context.mounted) {
            ScaffoldMessenger.of(context).showSnackBar(
              const SnackBar(content: Text('リンクを開けませんでした。')));
          }
        },
        icon: const Icon(Icons.open_in_new),
        label: const Text('出典を開く'),
      ),
    ]),
  );
}

String benchmarkValue(Benchmark b) {
  final f = b.value;
  if (f.value == null) return factValue(f);
  // Never render an incomplete numeric candidate as a comparable score.
  if (!['verified', 'stale'].contains(f.status) ||
      b.version == null || b.measurementDate == null ||
      b.evaluationConditions == null || b.dataLicense == null ||
      b.attribution == null) {
    return '数値の比較条件が未確認';
  }
  return '${f.value} ${b.unit}';
}

class BenchmarkDetails extends StatelessWidget {
  const BenchmarkDetails({super.key, required this.benchmark, required this.snapshot});
  final Benchmark benchmark;
  final Snapshot snapshot;
  @override
  Widget build(BuildContext context) {
    final b = benchmark;
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('${b.model} / ${b.version ?? '版未確認'}',
          style: Theme.of(context).textTheme.titleSmall),
        Text('タスク：${b.task}'),
        Text('指標：${b.metric}（${b.unit}）'),
        Text('データセット：${b.dataset}'),
        Text('評価条件：${b.evaluationConditions ?? '未確認'}'),
        Text('測定日：${b.measurementDate ?? '未確認'}'),
        Text('公開日：${b.publicationDate ?? '未確認'}'),
        Text('データライセンス：${b.dataLicense ?? '未確認'}'),
        Text('帰属：${b.attribution ?? '未確認'}'),
        FactDetails(fact: b.value, snapshot: snapshot, displayValue: benchmarkValue(b)),
      ]),
    );
  }
}
