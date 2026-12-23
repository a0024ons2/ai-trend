import 'package:material_ui/material_ui.dart';
import '../data/snapshot.dart';
import 'presentation.dart';

class SettingsStatus {
  const SettingsStatus({required this.snapshot, required this.lastSuccess, required this.message});
  final Snapshot? snapshot;
  final DateTime? lastSuccess;
  final String message;
}

const _themeLabels = <String, String>{
  'system': '端末設定に合わせる', 'light': 'ライト', 'dark': 'ダーク',
};

class SettingsPage extends StatefulWidget {
  const SettingsPage({super.key, required this.theme, required this.version,
    required this.status, required this.onTheme, required this.onRefresh});
  final String theme;
  final String? version;
  final SettingsStatus status;
  final Future<bool> Function(String) onTheme;
  final Future<SettingsStatus> Function() onRefresh;

  @override
  State<SettingsPage> createState() => _SettingsPageState();
}

class _SettingsPageState extends State<SettingsPage> {
  late String _theme;
  late SettingsStatus _status;
  bool _saving = false;
  bool _refreshing = false;

  @override
  void initState() {
    super.initState();
    _theme = widget.theme;
    _status = widget.status;
  }

  Future<void> _setTheme(String value) async {
    if (_saving || value == _theme) return;
    setState(() => _saving = true);
    final ok = await widget.onTheme(value);
    if (!mounted) return;
    setState(() {
      if (ok) _theme = value;
      _saving = false;
    });
    if (!ok) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('表示設定を保存できませんでした。')));
    }
  }

  Future<void> _refresh() async {
    if (_refreshing) return;
    setState(() => _refreshing = true);
    final result = await widget.onRefresh();
    if (!mounted) return;
    setState(() { _status = result; _refreshing = false; });
  }

  @override
  Widget build(BuildContext context) {
    final data = _status.snapshot;
    final sources = data?.sources.values.toList() ?? <Source>[];
    return Scaffold(
      appBar: AppBar(title: const Text('設定')),
      body: SafeArea(child: ListView(
        key: const Key('settings-list'),
        padding: const EdgeInsets.all(16),
        children: [
          _Section(title: '表示', children: [
            Wrap(spacing: 8, runSpacing: 6, children: [
              for (final option in _themeLabels.entries)
                ChoiceChip(
                  key: Key('theme-${option.key}'),
                  label: Text(option.value),
                  selected: _theme == option.key,
                  onSelected: _saving ? null : (_) => _setTheme(option.key),
                ),
            ]),
            const SizedBox(height: 8),
            const Text('文字サイズはAndroidの文字サイズ設定に連動します。'),
          ]),
          _Section(title: 'データ・更新', children: [
            Text(_refreshing ? '更新を確認中…' : _status.message,
              key: const Key('settings-cache-status')),
            Text('生成日時：${jstDateTime(data?.generatedAt)}${data == null ? '' : ' JST'}'),
            Text('対象期間の基準：${jstDateTime(data?.windowEnd)}${data == null ? '' : ' JST'}'),
            Text('取得成功：${jstDateTime(_status.lastSuccess)}${_status.lastSuccess == null ? '' : ' JST'}'),
            if (data?.status == 'partial') const Text('一部未確認'),
            if (data?.isDelayed() ?? false) const Text('更新遅れ'),
            const SizedBox(height: 8),
            if (_refreshing) const LinearProgressIndicator(),
            FilledButton.icon(key: const Key('settings-refresh'),
              onPressed: _refreshing ? null : _refresh,
              icon: const Icon(Icons.refresh), label: const Text('データを再取得')),
            const Text('自動取得：6時間間隔の定期処理と起動時。直近30分以内の取得は省略し、24時間あたり最大4回（手動を除く）。OS・通信状況により遅れることがあります。'),
            const SizedBox(height: 8),
            const Text('配信済みデータのみを取得します。AIによる再調査・再生成は行いません。取得失敗時は前回の正常データを保持します。'),
          ]),
          _Section(title: '情報源・AI要約', children: [
            const Text('ニュース：GPT・Claude・Gemini・Copilot・その他LLM／OSS。比較：主要4製品とGitHub Copilot。'),
            const SizedBox(height: 8),
            if (data == null) const Text('情報源の記録はデータ取得後に表示します。')
            else ...[
              Text('この配信世代の情報源：${sources.length}件'),
              for (final entry in const {
                'news': 'ニュース', 'comparison': 'サービス比較',
                'benchmark': 'ベンチマーク', 'model': 'モデル',
              }.entries)
                _SourceSummary(label: entry.value,
                  sources: sources.where((s) => s.kind == entry.key).toList()),
            ],
            const SizedBox(height: 8),
            const Text('AI要約は原文の代替ではありません。重要な判断には記事・比較詳細の出典をご確認ください。情報源の取得成功は全項目の確認完了を意味しません。'),
          ]),
          _Section(title: 'アプリ情報', children: [
            Text('アプリ版：${widget.version ?? '未確認'}'),
            Text('データ形式：${data == null ? '未取得' : 'v${data.schemaVersion}'}'),
            const Text('設定はアプリの端末内領域に保存します。本アプリにログインやAPIキーの登録は不要です。'),
          ]),
        ],
      )),
    );
  }
}

class _SourceSummary extends StatelessWidget {
  const _SourceSummary({required this.label, required this.sources});
  final String label;
  final List<Source> sources;
  @override
  Widget build(BuildContext context) {
    final ok = sources.where((s) => s.status == 'ok').length;
    final partial = sources.where((s) => s.status == 'partial').length;
    final failed = sources.where((s) => s.status == 'failed').length;
    return Padding(
      padding: const EdgeInsets.only(top: 4),
      child: Text('$label：${sources.length}件（成功$ok・一部$partial・失敗$failed）'),
    );
  }
}

class _Section extends StatelessWidget {
  const _Section({required this.title, required this.children});
  final String title;
  final List<Widget> children;
  @override
  Widget build(BuildContext context) => Card(
    margin: const EdgeInsets.only(bottom: 12),
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(title, style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
        const SizedBox(height: 10),
        ...children,
      ]),
    ),
  );
}
