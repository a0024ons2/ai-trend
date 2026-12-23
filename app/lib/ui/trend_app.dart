import 'package:material_ui/material_ui.dart';
import '../data/cache_client.dart';
import '../data/snapshot.dart';

String jstDateTime(DateTime? value) {
  if (value == null) return '未取得';
  final t = value.toUtc().add(const Duration(hours: 9));
  String two(int n) => n.toString().padLeft(2, '0');
  return '${t.year}/${two(t.month)}/${two(t.day)} ${two(t.hour)}:${two(t.minute)}';
}

const categoryNames = {
  'gpt': 'GPT',
  'claude': 'Claude',
  'gemini': 'Gemini',
  'copilot': 'Copilot',
  'llm_oss': 'その他LLM・OSS',
};

String factState(String status) => switch (status) {
  'verified' => '確認済み',
  'needs_review' => '要確認',
  'stale' => '前回確認値',
  'not_applicable' => '対象外',
  _ => '未確認',
};

String factValue(Fact? fact) {
  if (fact == null) return '未確認';
  final value = fact.value;
  if (value == null) return factState(fact.status);
  if (value is bool) return value ? '対応' : '非対応';
  return value.toString();
}

class AiTrendApp extends StatelessWidget {
  const AiTrendApp({super.key, this.client = const CacheClient()});
  final CacheClient client;

  ThemeData _theme(Brightness brightness) {
    final scheme = ColorScheme.fromSeed(
      seedColor: const Color(0xff126b76), brightness: brightness,
    );
    return ThemeData(colorScheme: scheme, scaffoldBackgroundColor: scheme.surface);
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'AI Trend',
    debugShowCheckedModeBanner: false,
    theme: _theme(Brightness.light),
    darkTheme: _theme(Brightness.dark),
    themeMode: ThemeMode.system,
    home: TrendHome(client: client),
  );
}

class TrendHome extends StatefulWidget {
  const TrendHome({super.key, required this.client});
  final CacheClient client;

  @override
  State<TrendHome> createState() => _TrendHomeState();
}

class _TrendHomeState extends State<TrendHome> {
  int _tab = 0;
  Snapshot? _snapshot;
  DateTime? _lastSuccess;
  String _state = 'empty';
  bool _busy = true;

  @override
  void initState() {
    super.initState();
    _readInitial();
  }

  Future<void> _readInitial() async {
    final result = await widget.client.read();
    _apply(result);
  }

  void _apply(CacheResult result) {
    if (!mounted) return;
    setState(() {
      _snapshot = result.snapshot ?? _snapshot;
      _lastSuccess = result.lastSuccessAt ?? _lastSuccess;
      _state = result.state;
      _busy = false;
    });
  }

  Future<void> _refresh() async {
    if (_busy) return;
    setState(() => _busy = true);
    final result = await widget.client.refresh(previous: _snapshot);
    _apply(result);
  }

  String _statusMessage() {
    if (_busy) return _snapshot == null ? '保存済みデータを確認中…' : '更新を確認中…';
    return switch (_state) {
      'downloaded' => '取得データを保存しました',
      'unchanged' => '前回と同じ世代です',
      'cache' => '保存済みデータを表示',
      'error' => _snapshot == null ? '取得失敗・データなし' : '取得失敗・前回データを表示',
      'throttled' => '短時間の連続取得を制限しています',
      _ => 'データ未取得',
    };
  }

  @override
  Widget build(BuildContext context) {
    final data = _snapshot;
    final scheme = Theme.of(context).colorScheme;
    return Scaffold(
      appBar: AppBar(
        title: Text('AI Trend',style: TextStyle(fontWeight: FontWeight.w700,color: scheme.onSurface)),
        actions: [
          IconButton(
            key: const Key('refresh'),
            tooltip: 'データを再取得',
            onPressed: _busy ? null : _refresh,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: SafeArea(
        top: false,
        bottom: false,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (_busy) const LinearProgressIndicator(),
            _UpdatePanel(
              snapshot: data,
              statusMessage: _statusMessage(),
              lastSuccess: _lastSuccess,
              error: _state == 'error',
            ),
            Expanded(
              child: data == null
                  ? _EmptyData(busy: _busy,onRefresh: _refresh)
                  : IndexedStack(
                    index: _tab,
                    children: [
                      _NewsOverview(snapshot: data),
                      _ComparisonOverview(snapshot: data),
                      _ModelOverview(snapshot: data),
                    ],
                  ),
            ),
          ],
        ),
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (index) => setState(() => _tab = index),
        destinations: const [
          NavigationDestination(
            key: Key('nav-news'), icon: Icon(Icons.article_outlined),
            selectedIcon: Icon(Icons.article), label: 'ニュース',
          ),
          NavigationDestination(
            key: Key('nav-comparison'), icon: Icon(Icons.table_chart_outlined),
            selectedIcon: Icon(Icons.table_chart), label: 'サービス比較',
          ),
          NavigationDestination(
            key: Key('nav-oss'), icon: Icon(Icons.memory_outlined),
            selectedIcon: Icon(Icons.memory), label: 'LLM・OSS',
          ),
        ],
      ),
    );
  }
}

class _UpdatePanel extends StatelessWidget {
  const _UpdatePanel({required this.snapshot,required this.statusMessage,required this.lastSuccess,required this.error});
  final Snapshot? snapshot;
  final String statusMessage;
  final DateTime? lastSuccess;
  final bool error;
  @override
  Widget build(BuildContext context) {
    final data = snapshot;
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    return Container(
      margin: const EdgeInsets.fromLTRB(16,4,16,10),
      padding: const EdgeInsets.fromLTRB(14,10,14,10),
      decoration: BoxDecoration(
        color: error ? scheme.errorContainer : scheme.surfaceContainerLow,
        borderRadius: BorderRadius.circular(14),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Wrap(
            spacing: 10,
            runSpacing: 4,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text('データ更新  ${jstDateTime(data?.generatedAt)}${data == null ? '' : ' JST'}',
                style: theme.textTheme.labelLarge?.copyWith(fontWeight: FontWeight.w700)),
              if (data?.status == 'partial') const _Pill('一部未確認'),
              if (data?.isDelayed() ?? false) const _Pill('更新遅れ'),
            ],
          ),
          const SizedBox(height: 4),
          Text(statusMessage, key: const Key('cache-status'),
            style: theme.textTheme.bodySmall?.copyWith(color: error ? scheme.onErrorContainer : scheme.onSurfaceVariant)),
          if (lastSuccess != null)
            Text('取得成功  ${jstDateTime(lastSuccess)}（JST）',style: theme.textTheme.bodySmall),
        ],
      ),
    );
  }
}

class _Pill extends StatelessWidget {
  const _Pill(this.label,{this.strong = false});
  final String label;
  final bool strong;
  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: strong ? scheme.primaryContainer : scheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(6),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 8,vertical: 3),
        child: Text(label,style: Theme.of(context).textTheme.labelSmall?.copyWith(
          color: strong ? scheme.onPrimaryContainer : scheme.onSurfaceVariant,
          fontWeight: FontWeight.w600,
        )),
      ),
    );
  }
}

class _EmptyData extends StatelessWidget {
  const _EmptyData({required this.busy, required this.onRefresh});
  final bool busy;
  final VoidCallback onRefresh;
  @override
  Widget build(BuildContext context) => Center(
    child: SingleChildScrollView(
      padding: const EdgeInsets.all(24),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Icon(Icons.cloud_download_outlined,size: 48,color: Theme.of(context).colorScheme.primary),
          const SizedBox(height: 16),
          Text(busy ? '読み込み中' : 'データがまだありません',style: Theme.of(context).textTheme.titleLarge,textAlign: TextAlign.center),
          const SizedBox(height: 8),
          const Text('配信済みのデータを取得すると、ニュースや比較情報を表示できます。',textAlign: TextAlign.center),
          const SizedBox(height: 18),
          FilledButton.icon(key: const Key('first-fetch'),
            onPressed: busy ? null : onRefresh,
            icon: const Icon(Icons.refresh),label: const Text('データを取得')),
        ],
      ),
    ),
  );
}

class _NewsOverview extends StatefulWidget {
  const _NewsOverview({required this.snapshot});
  final Snapshot snapshot;
  @override
  State<_NewsOverview> createState()=>_NewsOverviewState();
}

class _NewsOverviewState extends State<_NewsOverview> {
  bool _weekly = false;
  @override
  Widget build(BuildContext context) {
    final s = widget.snapshot;
    final articles = _weekly ? s.weekly : s.daily;
    final theme = Theme.of(context);
    return ListView(
      key: const PageStorageKey('news-list'),
      padding: const EdgeInsets.fromLTRB(16,4,16,24),
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 4,
          children: [
            ChoiceChip(key: const Key('daily'),label: Text('Daily  ${s.daily.length}件'),
              selected: !_weekly,onSelected: (_) => setState(() => _weekly = false)),
            ChoiceChip(key: const Key('weekly'),label: Text('Weekly  ${s.weekly.length}件'),
              selected: _weekly,onSelected: (_) => setState(() => _weekly = true)),
          ],
        ),
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 10),
          child: Text(_weekly ? '直近7日間の重要ニュース' : '直近24時間のニュース',
            style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
        ),
        if (articles.isEmpty)
          Text(s.status == 'partial' ? '対象記事なし・取得不足あり' : '重要な更新なし（取得範囲内）'),
        for (final article in articles) _NewsTile(article: article),
      ],
    );
  }
}

class _NewsTile extends StatelessWidget {
  const _NewsTile({required this.article});
  final Article article;
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isSummaryTitle = article.title.startsWith('要約：');
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        border: Border.all(color: theme.colorScheme.outlineVariant),
        borderRadius: BorderRadius.circular(14),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Wrap(
            spacing: 7, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              _Pill(categoryNames[article.category] ?? article.category),
              _Pill(article.importance == 'high' ? '重要度：高' : '重要度：中',strong: article.importance == 'high'),
              Text(jstDateTime(article.publishedAt),style: theme.textTheme.bodySmall),
            ],
          ),
          const SizedBox(height: 9),
          Text(isSummaryTitle ? article.summary : article.title,
            style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w600,height: 1.4)),
          if (!isSummaryTitle && article.title != article.summary) ...[
            const SizedBox(height: 5),
            Text(article.summary,style: theme.textTheme.bodyMedium),
          ],
          const SizedBox(height: 8),
          Text('${article.url.host}${article.summaryOrigin == 'ai' ? ' ・ AI要約' : ''}',
            style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
        ],
      ),
    );
  }
}

class _ComparisonOverview extends StatelessWidget {
  const _ComparisonOverview({required this.snapshot});
  final Snapshot snapshot;
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final byId = {for (final service in snapshot.comparison) service.serviceId: service};
    return ListView(
      key: const PageStorageKey('comparison-list'),
      padding: const EdgeInsets.fromLTRB(16,4,16,24),
      children: [
        Text('サービス一覧',style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700)),
        const SizedBox(height: 4),
        Text('${snapshot.comparison.length}サービス',style: theme.textTheme.bodySmall),
        const SizedBox(height: 12),
        for (final id in services)
          if (byId[id] != null)
            _ServiceTile(service: byId[id]!),
      ],
    );
  }
}

class _ServiceTile extends StatelessWidget {
  const _ServiceTile({required this.service});
  final Comparison service;
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final fact = service.facts['CMP-01'];
    final values = service.facts.values;
    final verified = values.where((f) => f.status == 'verified').length;
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start,children: [
          Text(service.name,style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
          const SizedBox(height: 8),
          Text(factValue(fact)),
          const SizedBox(height: 7),
          Wrap(spacing: 8,runSpacing: 4,children: [
            if (fact != null) _Pill(factState(fact.status)),
            Text('確認済み $verified/${values.length}項目'),
            Text('料金 ${service.plans.length}プラン'),
          ]),
          if (fact?.checkedAt != null) Text('確認日：${jstDateTime(fact?.checkedAt)}',style: theme.textTheme.bodySmall),
        ]),
      ),
    );
  }
}

class _ModelOverview extends StatelessWidget {
  const _ModelOverview({required this.snapshot});
  final Snapshot snapshot;
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return ListView(
      key: const PageStorageKey('model-list'),
      padding: const EdgeInsets.fromLTRB(16,4,16,24),
      children: [
        Text('モデル一覧',style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700)),
        const SizedBox(height: 4),
        Text('${snapshot.llmOss.length}モデル',style: theme.textTheme.bodySmall),
        const SizedBox(height: 12),
        if (snapshot.llmOss.isEmpty) const Text('確認済みモデル情報なし'),
        for(final model in snapshot.llmOss)
          Card(
            margin: const EdgeInsets.only(bottom: 10),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start,children: [
                Text(model.family,style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
                if(model.version != null && model.version != model.family) Text(model.version!),
                const SizedBox(height: 8),
                Text('特徴：${factValue(model.facts['OSS-03'])}'),
                const SizedBox(height: 6),
                Text('ライセンス表記：${factValue(model.licenseId)}'),
                _Pill(factState(model.licenseId.status)),
                const SizedBox(height: 6),
                Text('API：${factValue(model.api)}'),
                Text('ローカル実行：${factValue(model.localExecution)}'),
              ]),
            ),
          ),
      ],
    );
  }
}
