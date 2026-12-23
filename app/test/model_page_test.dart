import 'dart:convert';
import 'dart:io';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:ai_trend/data/snapshot.dart';
import 'package:ai_trend/data/external_links.dart';
import 'package:ai_trend/ui/model_page.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Snapshot snapshot;
  final fixture = File('../fixtures/snapshot-v1.synthetic.json');
  final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  setUpAll(() {
    snapshot = Snapshot.parseBytes(fixture.readAsBytesSync(), now: DateTime.utc(2026, 12, 24));
  });
  tearDown(() => messenger.setMockMethodCallHandler(externalLinkChannel, null));

  Snapshot altered(void Function(Map<String, dynamic>) edit) {
    final raw = jsonDecode(fixture.readAsStringSync()) as Map<String, dynamic>;
    edit(raw);
    return Snapshot.parseBytes(utf8.encode(jsonEncode(raw)), now: DateTime.utc(2026, 12, 24));
  }

  Future<void> page(WidgetTester tester, [Snapshot? data]) async {
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: ModelPage(snapshot: data ?? snapshot))));
    await tester.pumpAndSettle();
  }

  Future<void> openModel(WidgetTester tester) async {
    final finder = find.byKey(Key('model-${snapshot.llmOss.first.modelId}'));
    await tester.scrollUntilVisible(finder, 120,
      scrollable: find.descendant(of: find.byKey(const PageStorageKey('model-list')),
        matching: find.byType(Scrollable)).first);
    await tester.tap(finder);
    await tester.pumpAndSettle();
  }

  Future<void> showSection(WidgetTester tester, String id) async {
    await tester.scrollUntilVisible(find.byKey(Key('oss-section-$id')), 160,
      scrollable: find.descendant(of: find.byKey(const Key('model-detail-list')),
        matching: find.byType(Scrollable)).first);
    await tester.pumpAndSettle();
  }

  testWidgets('model list count and mixed licensing scope', (tester) async {
    await page(tester);
    expect(find.text('モデル一覧'), findsOneWidget);
    expect(find.text('1モデル'), findsOneWidget);
    expect(find.textContaining('すべてがOSSという意味ではありません'), findsOneWidget);
  });

  testWidgets('search version and clear no match', (tester) async {
    await page(tester);
    await tester.enterText(find.byKey(const Key('model-search')), 'SYNTHETIC-V1');
    await tester.pumpAndSettle();
    expect(find.text('表示 1 / 1モデル'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('model-search')), 'no-matching-model');
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('model-empty')), findsOneWidget);
    await tester.tap(find.byKey(const Key('clear-model-search')));
    await tester.pumpAndSettle();
    expect(find.text('1モデル'), findsOneWidget);
  });

  testWidgets('local filter does not treat unknown as unsupported or available', (tester) async {
    await page(tester);
    final filter = find.byKey(const Key('model-filter-local'));
    await tester.ensureVisible(filter);
    await tester.tap(filter);
    await tester.pumpAndSettle();
    expect(find.text('表示 0 / 1モデル'), findsOneWidget);
    expect(find.textContaining('未確認は非対応を意味しません'), findsOneWidget);
  });

  test('filters require verified evidence and local availability boolean', () {
    final model = snapshot.llmOss.first;
    expect(matchesModel(model, '架空 synthetic-v1', 'all'), isTrue);
    expect(matchesModel(model, '', 'local'), isFalse);
    expect(matchesModel(model, '', 'api'), isFalse);
    expect(matchesModel(model, '', 'license'), isFalse);
    Map<String, dynamic> fact(dynamic value, String status) => {
      'value': value, 'status': status, 'source_ids': ['model:seed'],
      'checked_at': '2026-12-23T00:00:00Z', 'conditions': null,
    };
    final verified = altered((raw) {
      final m = raw['llm_oss'][0];
      m['local_execution'] = fact(true, 'verified');
      m['api'] = fact('提供案内', 'verified');
      m['license_id'] = fact('synthetic-license', 'verified');
    }).llmOss.first;
    expect(matchesModel(verified, '', 'local'), isTrue);
    expect(matchesModel(verified, '', 'api'), isTrue);
    expect(matchesModel(verified, '', 'license'), isTrue);
    final uncertain = altered((raw) {
      raw['llm_oss'][0]['local_execution'] = fact(true, 'stale');
    }).llmOss.first;
    expect(matchesModel(uncertain, '', 'local'), isFalse);
  });

  test('free value does not infer free from numeric zero or unknown', () {
    expect(modelFreeValue(snapshot.llmOss.first.facts['OSS-04']), '0');
    expect(modelFreeValue(null), '未確認');
  });

  testWidgets('detail shows 8 requirement areas and unknown release date', (tester) async {
    expect(modelTopics.length, 8);
    await page(tester);
    await openModel(tester);
    expect(find.text('モデル詳細'), findsOneWidget);
    expect(find.text('公開日：未確認'), findsOneWidget);
    await showSection(tester, 'OSS-04');
    expect(find.text('無料利用・条件'), findsOneWidget);
    expect(find.text('条件：架空の数値0'), findsOneWidget);
    await showSection(tester, 'OSS-08');
    expect(find.text('性能・ベンチマーク'), findsOneWidget);
    expect(find.text('評価記録なし・同条件データ未確認'), findsOneWidget);
  });

  testWidgets('license URL opens only by explicit tap', (tester) async {
    final data = altered((raw) {
      raw['llm_oss'][0]['license_url'] = 'https://models.example.com/license';
    });
    final calls = <MethodCall>[];
    messenger.setMockMethodCallHandler(externalLinkChannel, (call) async {
      calls.add(call);
      return true;
    });
    await page(tester, data);
    await openModel(tester);
    await showSection(tester, 'OSS-07');
    final link = find.byKey(const Key('open-license'));
    await tester.scrollUntilVisible(link, 100,
      scrollable: find.descendant(of: find.byKey(const Key('model-detail-list')),
        matching: find.byType(Scrollable)).first);
    expect(calls, isEmpty);
    await tester.tap(link);
    await tester.pumpAndSettle();
    expect(calls.single.method, 'open');
    expect(calls.single.arguments, {'url': 'https://models.example.com/license'});
  });

  testWidgets('narrow large-text list and detail have no overflow', (tester) async {
    tester.view.physicalSize = const Size(360, 800);
    tester.view.devicePixelRatio = 1;
    tester.platformDispatcher.textScaleFactorTestValue = 1.6;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    await page(tester);
    expect(tester.takeException(), isNull);
    await openModel(tester);
    expect(tester.takeException(), isNull);
  });
}
