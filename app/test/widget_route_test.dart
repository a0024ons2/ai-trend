import 'dart:io';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:ai_trend/data/cache_client.dart';
import 'package:ai_trend/data/snapshot.dart';
import 'package:ai_trend/ui/trend_app.dart';

class _Cached extends CacheClient {
  _Cached(this.snapshot);
  final Snapshot snapshot;
  int refreshes = 0;
  @override
  Future<CacheResult> read({Snapshot? previous, DateTime? now}) async =>
    CacheResult(state: 'cache', snapshot: snapshot);
  @override
  Future<CacheResult> refresh({Snapshot? previous, DateTime? now}) async {
    refreshes++;
    return CacheResult(state: 'unchanged', snapshot: snapshot);
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('com.a0024ons2.ai_trend/widget-route');
  final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  late Snapshot snapshot;
  setUpAll(() {
    snapshot = Snapshot.parseBytes(File('../fixtures/snapshot-v1.synthetic.json').readAsBytesSync(),
      now: DateTime.utc(2026, 12, 24));
  });
  tearDown(() => messenger.setMockMethodCallHandler(channel, null));

  for (final entry in {'news': 0, 'comparison': 1, 'oss': 2, 'invalid': 0}.entries) {
    testWidgets('cold route ${entry.key} selects only allowed tab', (tester) async {
      messenger.setMockMethodCallHandler(channel, (_) async => entry.key);
      final cache = _Cached(snapshot);
      await tester.pumpWidget(AiTrendApp(client: cache));
      await tester.pumpAndSettle();
      expect(tester.widget<NavigationBar>(find.byType(NavigationBar)).selectedIndex, entry.value);
      expect(cache.refreshes, 0);
    });
  }

  testWidgets('warm widget route changes existing tab without refreshing', (tester) async {
    String? pending;
    messenger.setMockMethodCallHandler(channel, (_) async {
      final route = pending;
      pending = null;
      return route;
    });
    final cache = _Cached(snapshot);
    await tester.pumpWidget(AiTrendApp(client: cache));
    await tester.pumpAndSettle();
    pending = 'oss';
    await messenger.handlePlatformMessage(
      channel.name, const StandardMethodCodec().encodeMethodCall(const MethodCall('routeAvailable')),
      (_) {});
    await tester.pumpAndSettle();
    expect(tester.widget<NavigationBar>(find.byType(NavigationBar)).selectedIndex, 2);
    expect(cache.refreshes, 0);
  });
}
