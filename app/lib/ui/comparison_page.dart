import 'package:material_ui/material_ui.dart';
import '../data/snapshot.dart';
import 'presentation.dart';
import 'fact_details.dart';

const comparisonTopics = <String, String>{
  'CMP-01': '概要・モデル',
  'CMP-02': 'プラン・料金',
  'CMP-03': '利用制限',
  'CMP-04': 'チャット',
  'CMP-05': 'プロジェクト',
  'CMP-06': 'コード開発',
  'CMP-07': '画像・音声・その他',
  'CMP-08': '外部連携',
  'CMP-09': 'API・無料枠',
  'CMP-10': 'ベンチマーク',
  'CMP-11': '注目の新機能',
};

const serviceNames = <String, String>{
  'chatgpt': 'ChatGPT',
  'claude': 'Claude',
  'gemini': 'Gemini',
  'microsoft_copilot': 'Microsoft Copilot',
  'github_copilot': 'GitHub Copilot',
};

String planCycle(String cycle) => switch (cycle) {
  'monthly' => '月額', 'yearly' => '年額', 'usage' => '従量課金',
  'free' => '無料プラン', _ => '請求周期未確認',
};
String planTax(String tax) => switch (tax) {
  'included' => '税込', 'excluded' => '税別',
  'not_applicable' => '対象外', _ => '税区分未確認',
};

String planPrice(Plan plan) {
  final amount = plan.amount.value;
  if (amount == null) return factValue(plan.amount);
  return '$amount ${plan.currency ?? '通貨未確認'}';
}

List<Comparison> _ordered(Snapshot snapshot) {
  final byId = {for (final item in snapshot.comparison) item.serviceId: item};
  return [for (final id in services) if (byId[id] != null) byId[id]!];
}

String _name(Comparison service) => serviceNames[service.serviceId] ?? service.name;

class ComparisonPage extends StatelessWidget {
  const ComparisonPage({super.key, required this.snapshot});
  final Snapshot snapshot;

  void _detail(BuildContext context, String topic, {Comparison? service}) {
    Navigator.of(context).push(MaterialPageRoute<void>(
      builder: (_) => _ItemDetail(snapshot: snapshot, topic: topic, service: service)));
  }

  void _service(BuildContext context, Comparison service) {
    Navigator.of(context).push(MaterialPageRoute<void>(
      builder: (_) => _ServiceDetail(snapshot: snapshot, service: service)));
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final items = _ordered(snapshot);
    final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
    final labelWidth = (108.0 * scale).clamp(108.0, 156.0).toDouble();
    final cellWidth = (166.0 * scale).clamp(166.0, 380.0).toDouble();
    final headerHeight = 66.0 * scale.clamp(1.0, double.infinity);
    final rowHeight = 108.0 * scale.clamp(1.0, double.infinity);
    return ListView(
      key: const PageStorageKey('comparison-list'),
      padding: const EdgeInsets.fromLTRB(12, 4, 12, 24),
      children: [
        Text('サービス一覧', style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700)),
        Text('${items.length}サービス'),
        const SizedBox(height: 6),
        const Text('左右にスクロールして比較。項目・製品名をタップすると詳細を表示します。'),
        const Text('GitHub Copilotは別製品・別契約です。'),
        const SizedBox(height: 10),
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          SizedBox(width: labelWidth, child: Column(children: [
            _Cell(height: headerHeight, width: labelWidth, header: true,
              child: const Text('比較項目', style: TextStyle(fontWeight: FontWeight.bold))),
            for (final topic in comparisonTopics.entries)
              _Cell(key: Key('topic-${topic.key}'), height: rowHeight, width: labelWidth,
                header: true, onTap: () => _detail(context, topic.key),
                child: Text(topic.value, maxLines: 4, overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontWeight: FontWeight.w600))),
          ])),
          Expanded(child: SingleChildScrollView(
            key: const Key('comparison-horizontal'),
            scrollDirection: Axis.horizontal,
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              for (final service in items)
                Column(children: [
                  _Cell(key: Key('service-${service.serviceId}'),
                    height: headerHeight, width: cellWidth, header: true,
                    onTap: () => _service(context, service),
                    child: Text(_name(service), maxLines: 3, overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontWeight: FontWeight.w700))),
                  for (final topic in comparisonTopics.keys)
                    _Cell(key: Key('cell-${service.serviceId}-$topic'),
                      height: rowHeight, width: cellWidth,
                      onTap: () => _detail(context, topic, service: service),
                      child: _Preview(service: service, topic: topic)),
                ]),
            ]),
          )),
        ]),
        const SizedBox(height: 12),
        const Text('未確認は非対応・無料を意味しません。前回確認値・要確認の値は現行仕様として確定していません。'),
      ],
    );
  }
}

class _Cell extends StatelessWidget {
  const _Cell({super.key, required this.width, required this.height,
    required this.child, this.header = false, this.onTap});
  final double width;
  final double height;
  final Widget child;
  final bool header;
  final VoidCallback? onTap;
  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return SizedBox(width: width, height: height, child: Material(
      color: header ? scheme.surfaceContainerHighest : scheme.surface,
      child: InkWell(onTap: onTap,
        child: Container(
          padding: const EdgeInsets.all(8),
          decoration: BoxDecoration(border: Border(
            right: BorderSide(color: scheme.outlineVariant),
            bottom: BorderSide(color: scheme.outlineVariant),
          )),
          alignment: Alignment.centerLeft,
          child: child,
        ),
      ),
    ));
  }
}

class _Preview extends StatelessWidget {
  const _Preview({required this.service, required this.topic});
  final Comparison service;
  final String topic;
  @override
  Widget build(BuildContext context) {
    final f = service.facts[topic];
    final text = switch (topic) {
      'CMP-02' when service.plans.isNotEmpty => '${service.plans.length}プラン収録',
      'CMP-10' when service.benchmarks.isNotEmpty => '${service.benchmarks.length}評価記録',
      _ => factValue(f),
    };
    return Column(mainAxisAlignment: MainAxisAlignment.center,
      crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(text, maxLines: 3, overflow: TextOverflow.ellipsis),
        const SizedBox(height: 3),
        Text(factState(f?.status ?? 'unknown'), maxLines: 1, overflow: TextOverflow.ellipsis,
          style: Theme.of(context).textTheme.labelSmall),
      ]);
  }
}

class _ItemDetail extends StatelessWidget {
  const _ItemDetail({required this.snapshot, required this.topic, this.service});
  final Snapshot snapshot;
  final String topic;
  final Comparison? service;
  @override
  Widget build(BuildContext context) {
    final items = service == null ? _ordered(snapshot) : [service!];
    return Scaffold(
      appBar: AppBar(title: Text(comparisonTopics[topic]!)),
      body: SafeArea(child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (topic == 'CMP-02')
            const Text('地域・通貨・税・請求周期が異なる価格は単純比較しません。'),
          if (topic == 'CMP-10')
            const Text('同条件の評価のみ比較できます。異なるモデル版・タスク・指標・測定日の値は順位付けしません。'),
          for (final item in items)
            _DetailCard(title: _name(item), service: item, topic: topic, snapshot: snapshot),
        ],
      )),
    );
  }
}

class _ServiceDetail extends StatelessWidget {
  const _ServiceDetail({required this.snapshot, required this.service});
  final Snapshot snapshot;
  final Comparison service;
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(_name(service))),
    body: SafeArea(child: ListView(
      padding: const EdgeInsets.all(16),
      children: [
        if (service.serviceId == 'github_copilot') const Text('Microsoft Copilotとは別製品・別契約です。'),
        for (final topic in comparisonTopics.entries)
          _DetailCard(title: topic.value, service: service, topic: topic.key, snapshot: snapshot),
      ],
    )),
  );
}

class _DetailCard extends StatelessWidget {
  const _DetailCard({required this.title, required this.service, required this.topic, required this.snapshot});
  final String title;
  final Comparison service;
  final String topic;
  final Snapshot snapshot;

  @override
  Widget build(BuildContext context) => Card(
    margin: const EdgeInsets.only(top: 10),
    child: Padding(padding: const EdgeInsets.all(14),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(title, style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
        const SizedBox(height: 8),
        FactDetails(fact: service.facts[topic], snapshot: snapshot),
        if (topic == 'CMP-02') ...[
          const Divider(),
          Text('プラン別料金', style: Theme.of(context).textTheme.titleSmall),
          if (service.plans.isEmpty) const Text('プラン別料金の確認済みデータなし'),
          for (final plan in service.plans)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(plan.id, style: const TextStyle(fontWeight: FontWeight.bold)),
                Text('地域：${plan.region ?? '未確認'}'),
                Text('${planCycle(plan.billingCycle)} / ${planTax(plan.tax)}'),
                if (plan.conditions != null) Text('プラン条件：${plan.conditions}'),
                FactDetails(fact: plan.amount, snapshot: snapshot, displayValue: planPrice(plan)),
              ]),
            ),
        ],
        if (topic == 'CMP-10') ...[
          const Divider(),
          if (service.benchmarks.isEmpty) const Text('評価記録なし・同条件データ未確認'),
          for (final benchmark in service.benchmarks)
            BenchmarkDetails(benchmark: benchmark, snapshot: snapshot),
        ],
      ]),
    ),
  );
}
