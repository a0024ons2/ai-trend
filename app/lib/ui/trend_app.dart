import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import '../data/cache_client.dart';
import '../data/settings_client.dart';
import '../data/snapshot.dart';
import 'news_page.dart';
import 'comparison_page.dart';
import 'model_page.dart';
import 'settings_page.dart';
import 'presentation.dart';
export 'presentation.dart';

class AiTrendApp extends StatefulWidget {
  const AiTrendApp({super.key, this.client = const CacheClient(),
    this.settingsClient = const SettingsClient()});
  final CacheClient client;
  final SettingsClient settingsClient;

  @override
  State<AiTrendApp> createState() => _AiTrendAppState();
}

class _AiTrendAppState extends State<AiTrendApp> {
  AppSettings _settings = const AppSettings();
  bool _settingsReady = false;
  @override
  void initState() {
    super.initState();
    _loadSettings();
  }

  Future<void> _loadSettings() async {
    final value = await widget.settingsClient.read();
    if (!mounted) return;
    setState(() { _settings = value; _settingsReady = true; });
  }

  Future<bool> _changeTheme(String mode) async {
    final ok = await widget.settingsClient.setTheme(mode);
    if (ok && mounted) {
      setState(() => _settings = AppSettings(theme: mode, version: _settings.version));
    }
    return ok;
  }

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
    themeMode: switch (_settings.theme) {
      'light' => ThemeMode.light,
      'dark' => ThemeMode.dark,
      _ => ThemeMode.system,
    },
    home: TrendHome(client: widget.client, settings: _settings,
      settingsReady: _settingsReady, onTheme: _changeTheme),
  );
}

class TrendHome extends StatefulWidget {
  const TrendHome({super.key, required this.client, required this.settings,
    required this.settingsReady, required this.onTheme});
  final CacheClient client;
  final AppSettings settings;
  final bool settingsReady;
  final Future<bool> Function(String) onTheme;

  @override
  State<TrendHome> createState() => _TrendHomeState();
}

class _TrendHomeState extends State<TrendHome> with WidgetsBindingObserver {
  static const _widgetRoute = MethodChannel('com.a0024ons2.ai_trend/widget-route');
  int _tab = 0;
  Snapshot? _snapshot;
  DateTime? _lastSuccess;
  String _state = 'empty';
  bool _busy = true;
  bool _pendingCacheRead = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    widget.client.channel.setMethodCallHandler((call) async {
      if (call.method == 'cacheChanged') await _syncCache();
    });
    _readInitial();
    _widgetRoute.setMethodCallHandler((call) async {
      if (call.method == 'routeAvailable') await _takeWidgetRoute();
    });
    _takeWidgetRoute();
  }

  Future<void> _takeWidgetRoute() async {
    try {
      final route = await _widgetRoute.invokeMethod<String>('takeRoute');
      final index = switch (route) {
        'news' => 0, 'comparison' => 1, 'oss' => 2, _ => null,
      };
      if (index != null && mounted) {
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (!mounted) return;
          Navigator.of(context).popUntil((r) => r.isFirst);
          setState(() => _tab = index);
        });
        WidgetsBinding.instance.ensureVisualUpdate();
      }
    } catch (_) {
      // Unsupported channel or invalid route is ignored.
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    widget.client.channel.setMethodCallHandler(null);
    _widgetRoute.setMethodCallHandler(null);
    super.dispose();
  }

  Future<void> _readInitial() async {
    final result = await widget.client.read();
    _apply(result);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _syncCache();
  }

  Future<void> _syncCache() async {
    if (!mounted) return;
    if (_busy) {
      _pendingCacheRead = true;
      return;
    }
    setState(() => _busy = true);
    final result = await widget.client.read(previous: _snapshot);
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
    if (_pendingCacheRead) {
      _pendingCacheRead = false;
      _syncCache();
    }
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

  SettingsStatus _settingsStatus() => SettingsStatus(
    snapshot: _snapshot, lastSuccess: _lastSuccess, message: _statusMessage(),
  );

  Future<void> _openSettings() async {
    await Navigator.of(context).push(MaterialPageRoute<void>(
      builder: (_) => SettingsPage(
        theme: widget.settings.theme,
        version: widget.settings.version,
        status: _settingsStatus(),
        onTheme: widget.onTheme,
        onRefresh: () async {
          await _refresh();
          return _settingsStatus();
        },
      ),
    ));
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
          IconButton(
            key: const Key('open-settings'),
            tooltip: '設定',
            onPressed: _busy || !widget.settingsReady ? null : _openSettings,
            icon: const Icon(Icons.settings_outlined),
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
                      NewsPage(snapshot: data),
                      ComparisonPage(snapshot: data),
                      ModelPage(snapshot: data),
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
