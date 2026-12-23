import 'package:material_ui/material_ui.dart';
import '../data/snapshot.dart';
import '../data/external_links.dart';
import 'presentation.dart';

String dailyCoverage(WidgetSelection? item) => switch (item?.status) {
  'ok' => '代表ニュース取得済み',
  'no_update' => '重要な更新なし（取得・処理範囲内）',
  'partial' => '収集・処理に不足あり',
  _ => '未確認・収集不足',
};

String sourceStatus(String status) => switch (status) {
  'ok' => '取得成功',
  'partial' => '一部取得',
  _ => '取得失敗',
};

String _headline(Article article) =>
    article.title.startsWith('要約：') ? article.summary : article.title;

String _importance(Article article) => switch (article.importance) {
  'high' => '高',
  'medium' => '中',
  _ => '低',
};

class NewsPage extends StatefulWidget {
  const NewsPage({super.key, required this.snapshot});
  final Snapshot snapshot;

  @override
  State<NewsPage> createState() => _NewsPageState();
}

class _NewsPageState extends State<NewsPage> {
  bool _weekly = false;
  String _category = 'all';

  @override
  Widget build(BuildContext context) {
    final s = widget.snapshot;
    final selected = _weekly ? s.weekly : s.daily;
    final articles = selected
        .where((a) => _category == 'all' || a.category == _category)
        .toList();
    final theme = Theme.of(context);
    final coverage = s.widget[_category];
    return ListView(
      key: const PageStorageKey('news-list'),
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
      children: [
        Wrap(spacing: 8, runSpacing: 4, children: [
          ChoiceChip(key: const Key('daily'), label: Text('Daily  ${s.daily.length}件'),
            selected: !_weekly, onSelected: (_) => setState(() => _weekly = false)),
          ChoiceChip(key: const Key('weekly'), label: Text('Weekly  ${s.weekly.length}件'),
            selected: _weekly, onSelected: (_) => setState(() => _weekly = true)),
        ]),
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 10),
          child: Text(_weekly ? '直近7日間の重要ニュース' : '直近24時間のニュース',
            style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
        ),
        Wrap(
          spacing: 6, runSpacing: 2,
          children: [
            ChoiceChip(key: const Key('filter-all'), label: const Text('すべて'),
              selected: _category == 'all', onSelected: (_) => setState(() => _category = 'all')),
            for (final entry in categoryNames.entries)
              ChoiceChip(key: Key('filter-${entry.key}'), label: Text(entry.value),
                selected: _category == entry.key,
                onSelected: (_) => setState(() => _category = entry.key)),
          ],
        ),
        Wrap(spacing: 12, crossAxisAlignment: WrapCrossAlignment.center, children: [
          Text('表示 ${articles.length}件 / ${selected.length}件', key: const Key('news-count')),
          TextButton.icon(
            key: const Key('source-status'),
            onPressed: () => Navigator.of(context).push(MaterialPageRoute<void>(
              builder: (_) => _SourcesPage(snapshot: s))),
            icon: const Icon(Icons.info_outline), label: const Text('取得状況'),
          ),
        ]),
        if (!_weekly && _category != 'all')
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: Text(dailyCoverage(coverage), key: const Key('category-coverage'),
              style: theme.textTheme.bodyMedium),
          ),
        if (articles.isEmpty)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 16),
            child: Text(
              !_weekly && _category != 'all' && coverage?.articleId != null
                  ? '代表ニュースはありますが、Daily掲載対象には含まれていません。'
                  : 'この条件での掲載記事なし。${s.status == 'partial' && (_weekly || _category == 'all') ? ' 一部の情報は未確認です。' : ''}',
              key: const Key('news-empty')),
          ),
        for (final article in articles)
          _NewsTile(article: article, snapshot: s),
      ],
    );
  }
}

class _NewsTile extends StatelessWidget {
  const _NewsTile({required this.article, required this.snapshot});
  final Article article;
  final Snapshot snapshot;
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: InkWell(
        key: Key('article-${article.id}'),
        borderRadius: BorderRadius.circular(12),
        onTap: () => Navigator.of(context).push(MaterialPageRoute<void>(
          builder: (_) => _ArticlePage(article: article, snapshot: snapshot))),
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            _ArticleMeta(article: article),
            const SizedBox(height: 8),
            Text(_headline(article), maxLines: 4, overflow: TextOverflow.ellipsis,
              style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
            if (_headline(article) != article.summary) ...[
              const SizedBox(height: 5),
              Text(article.summary, maxLines: 3, overflow: TextOverflow.ellipsis),
            ],
            const SizedBox(height: 8),
            Row(children: [
              Expanded(child: Text(article.url.host,
                style: theme.textTheme.bodySmall, overflow: TextOverflow.ellipsis)),
              const Icon(Icons.chevron_right),
            ]),
          ]),
        ),
      ),
    );
  }
}

class _ArticleMeta extends StatelessWidget {
  const _ArticleMeta({required this.article});
  final Article article;
  @override
  Widget build(BuildContext context) => Wrap(
    spacing: 8, runSpacing: 5, crossAxisAlignment: WrapCrossAlignment.center,
    children: [
      Text(categoryNames[article.category] ?? article.category,
        style: TextStyle(color: Theme.of(context).colorScheme.primary, fontWeight: FontWeight.w700)),
      Text('重要度：${_importance(article)}'),
      Text('${jstDateTime(article.publishedAt)} JST'),
      if (article.summaryOrigin == 'ai') const Text('AI要約'),
    ],
  );
}

Future<void> _open(BuildContext context, Uri uri) async {
  final ok = await openExternalLink(uri);
  if (!ok && context.mounted) {
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('リンクを開けませんでした。')));
  }
}

class _ArticlePage extends StatelessWidget {
  const _ArticlePage({required this.article, required this.snapshot});
  final Article article;
  final Snapshot snapshot;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final sources = snapshot.sources;
    return Scaffold(
      appBar: AppBar(title: const Text('記事詳細')),
      body: SafeArea(child: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          _ArticleMeta(article: article),
          const SizedBox(height: 16),
          Text(_headline(article), style: theme.textTheme.headlineSmall),
          if (_headline(article) != article.summary) ...[
            const SizedBox(height: 16),
            Text(article.summary, style: theme.textTheme.bodyLarge),
          ],
          const SizedBox(height: 20),
          FilledButton.icon(
            key: const Key('open-original'),
            onPressed: () => _open(context, article.url),
            icon: const Icon(Icons.open_in_new), label: const Text('原文を開く'),
          ),
          Text(article.url.toString(), style: theme.textTheme.bodySmall),
          const Divider(height: 32),
          Text('参照情報源', style: theme.textTheme.titleMedium),
          for (final id in article.sourceIds)
            if (sources[id] != null)
              _SourceTile(source: sources[id]!),
        ],
      )),
    );
  }
}

class _SourcesPage extends StatelessWidget {
  const _SourcesPage({required this.snapshot});
  final Snapshot snapshot;

  @override
  Widget build(BuildContext context) {
    final sources = snapshot.sources.values.where((s) => s.kind == 'news').toList();
    return Scaffold(
      appBar: AppBar(title: const Text('情報源の取得状況')),
      body: SafeArea(child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Text('配信世代：${jstDateTime(snapshot.generatedAt)} JST'),
          const SizedBox(height: 8),
          const Text('代表ニュースの状態はDailyの収集・処理状況です。情報源の取得成功は、すべての記事の収集・要約完了を意味しません。'),
          for (final entry in categoryNames.entries) ...[
            const Divider(height: 28),
            Text(entry.value, style: Theme.of(context).textTheme.titleMedium),
            Text(dailyCoverage(snapshot.widget[entry.key])),
            if (!sources.any((s) => s.category == entry.key))
              const Text('情報源の取得記録なし'),
            for (final source in sources.where((s) => s.category == entry.key))
              _SourceTile(source: source),
          ],
        ],
      )),
    );
  }
}

class _SourceTile extends StatelessWidget {
  const _SourceTile({required this.source});
  final Source source;
  @override
  Widget build(BuildContext context) => Card(
    child: Padding(
      padding: const EdgeInsets.all(12),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(source.url.toString()),
        Text(sourceStatus(source.status), style: const TextStyle(fontWeight: FontWeight.w700)),
        Text('確認：${jstDateTime(source.checkedAt)} JST'),
        Text('前回成功：${jstDateTime(source.lastSuccessAt)}${source.lastSuccessAt == null ? '' : ' JST'}'),
        TextButton.icon(onPressed: () => _open(context, source.url),
          icon: const Icon(Icons.open_in_new), label: const Text('情報源を開く')),
      ]),
    ),
  );
}
