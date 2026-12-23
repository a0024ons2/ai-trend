import 'dart:io';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:ai_trend/data/cache_client.dart';
import 'package:ai_trend/data/settings_client.dart';
import 'package:ai_trend/data/snapshot.dart';
import 'package:ai_trend/ui/trend_app.dart';

class _FakeCache extends CacheClient {
  _FakeCache(this.initial, this.next);
  final CacheResult initial;
  final CacheResult next;
  int readCount = 0;
  int refreshCount = 0;
  @override
  Future<CacheResult> read({Snapshot? previous, DateTime? now}) async {
    readCount++;
    return initial;
  }
  @override
  Future<CacheResult> refresh({Snapshot? previous, DateTime? now}) async {
    refreshCount++;
    return next;
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  late Snapshot snapshot;
  String saved = 'system';
  bool writeOk = true;
  setUpAll(() {
    snapshot = Snapshot.parseBytes(File('../fixtures/snapshot-v1.synthetic.json').readAsBytesSync(),
      now: DateTime.utc(2026, 12, 24));
  });
  setUp(() {
    saved = 'system';
    writeOk = true;
    messenger.setMockMethodCallHandler(settingsChannel, (call) async {
      if (call.method == 'read') return {'theme': saved, 'version': '0.1.0 (1)'};
      if (call.method == 'setTheme') {
        if (!writeOk) return false;
        saved = (call.arguments as Map)['theme'] as String;
        return true;
      }
      throw MissingPluginException();
    });
  });
  tearDown(() => messenger.setMockMethodCallHandler(settingsChannel, null));

  CacheResult cached() => CacheResult(state: 'cache', snapshot: snapshot,
    lastSuccessAt: DateTime.utc(2026, 12, 23, 1));
  Future<void> openSettings(WidgetTester tester, _FakeCache cache) async {
    await tester.pumpWidget(AiTrendApp(client: cache));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('open-settings')));
    await tester.pumpAndSettle();
  }
  Future<void> scrollTap(WidgetTester tester, String key) async {
    final finder = find.byKey(Key(key));
    await tester.scrollUntilVisible(finder, 110,
      scrollable: find.descendant(of: find.byKey(const Key('settings-list')),
        matching: find.byType(Scrollable)).first);
    await tester.tap(finder);
    await tester.pumpAndSettle();
  }
  ThemeMode? mode(WidgetTester tester) =>
    tester.widget<MaterialApp>(find.byType(MaterialApp)).themeMode;

  test('settings read/write and invalid mode rejected', () async {
    const client = SettingsClient();
    expect((await client.read()).theme, 'system');
    expect(await client.setTheme('invalid'), isFalse);
    expect(await client.setTheme('dark'), isTrue);
    expect((await client.read()).theme, 'dark');
  });

  test('invalid stored setting uses system default', () async {
    saved = 'invalid';
    expect((await const SettingsClient().read()).theme, 'system');
  });

  testWidgets('settings opens without network refresh', (tester) async {
    final cache = _FakeCache(cached(), cached());
    await openSettings(tester, cache);
    expect(find.text('設定'), findsOneWidget);
    expect(find.byKey(const Key('theme-system')), findsOneWidget);
    expect(cache.readCount, 1);
    expect(cache.refreshCount, 0);
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('nav-news')), findsOneWidget);
  });

  testWidgets('theme change saves and survives new app startup', (tester) async {
    final cache = _FakeCache(cached(), cached());
    await openSettings(tester, cache);
    await scrollTap(tester, 'theme-dark');
    expect(saved, 'dark');
    expect(mode(tester), ThemeMode.dark);
    await tester.pumpWidget(const SizedBox());
    await tester.pumpAndSettle();
    await tester.pumpWidget(AiTrendApp(client: cache));
    await tester.pumpAndSettle();
    expect(mode(tester), ThemeMode.dark);
    await tester.tap(find.byKey(const Key('open-settings')));
    await tester.pumpAndSettle();
    expect(tester.widget<ChoiceChip>(find.byKey(const Key('theme-dark'))).selected, isTrue);
  });

  testWidgets('save failure leaves previous theme intact', (tester) async {
    final cache = _FakeCache(cached(), cached());
    await openSettings(tester, cache);
    writeOk = false;
    await scrollTap(tester, 'theme-light');
    expect(mode(tester), ThemeMode.system);
    expect(find.text('表示設定を保存できませんでした。'), findsOneWidget);
  });

  testWidgets('manual refresh failure keeps cached data in both screens', (tester) async {
    final cache = _FakeCache(cached(), CacheResult(state: 'error', snapshot: snapshot));
    await openSettings(tester, cache);
    await scrollTap(tester, 'settings-refresh');
    expect(cache.refreshCount, 1);
    expect(find.text('取得失敗・前回データを表示'), findsOneWidget);
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.text('取得失敗・前回データを表示'), findsOneWidget);
    expect(find.text('Daily  9件'), findsOneWidget);
  });

  testWidgets('settings can retrieve first snapshot and retain it on back', (tester) async {
    final cache = _FakeCache(const CacheResult(state: 'empty'),
      CacheResult(state: 'downloaded', snapshot: snapshot));
    await openSettings(tester, cache);
    await scrollTap(tester, 'settings-refresh');
    expect(cache.refreshCount, 1);
    expect(find.text('取得データを保存しました'), findsOneWidget);
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.text('Daily  9件'), findsOneWidget);
  });

  testWidgets('settings shows source status and actual package version', (tester) async {
    final cache = _FakeCache(cached(), cached());
    await openSettings(tester, cache);
    final version = find.text('アプリ版：0.1.0 (1)');
    await tester.scrollUntilVisible(version, 140,
      scrollable: find.descendant(of: find.byKey(const Key('settings-list')),
        matching: find.byType(Scrollable)).first);
    expect(version, findsOneWidget);
    expect(find.text('データ形式：v1'), findsOneWidget);
  });

  testWidgets('narrow large text has no settings overflow', (tester) async {
    tester.view.physicalSize = const Size(360, 800);
    tester.view.devicePixelRatio = 1;
    tester.platformDispatcher.textScaleFactorTestValue = 1.6;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    await openSettings(tester, _FakeCache(cached(), cached()));
    expect(tester.takeException(), isNull);
  });
}
