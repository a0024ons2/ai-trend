import 'dart:convert';
import 'dart:io';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:ai_trend/data/snapshot.dart';
import 'package:ai_trend/data/external_links.dart';
import 'package:ai_trend/ui/comparison_page.dart';
import 'package:ai_trend/ui/fact_details.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Snapshot snapshot;
  final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  final fixture = File('../fixtures/snapshot-v1.synthetic.json');
  setUpAll(() {
    snapshot = Snapshot.parseBytes(fixture.readAsBytesSync(), now: DateTime.utc(2026, 12, 24));
  });
  tearDown(() => messenger.setMockMethodCallHandler(externalLinkChannel, null));

  Future<void> page(WidgetTester tester) async {
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: ComparisonPage(snapshot: snapshot))));
    await tester.pumpAndSettle();
  }
  Future<void> tap(WidgetTester tester, Finder finder) async {
    await tester.ensureVisible(finder);
    await tester.tap(finder);
    await tester.pumpAndSettle();
  }

  testWidgets('table has 11 topic rows and five separate service headers', (tester) async {
    await page(tester);
    expect(find.text('5サービス'), findsOneWidget);
    expect(comparisonTopics.length, 11);
    expect(find.byKey(const Key('comparison-horizontal')), findsOneWidget);
    expect(find.byKey(const Key('service-chatgpt')), findsOneWidget);
    expect(find.byKey(const Key('service-microsoft_copilot')), findsOneWidget);
    expect(find.byKey(const Key('service-github_copilot')), findsOneWidget);
    expect(find.text('GitHub Copilotは別製品・別契約です。'), findsOneWidget);
  });

  testWidgets('topic opens all services and exact status of stale fact', (tester) async {
    await page(tester);
    await tap(tester, find.byKey(const Key('topic-CMP-03')));
    expect(find.text('利用制限'), findsOneWidget);
    expect(find.text('合成・旧上限'), findsOneWidget);
    expect(find.text('前回確認値'), findsOneWidget);
    expect(find.text('条件：架空の値'), findsOneWidget);
  });

  testWidgets('plan shows region currency cycle tax and conditions', (tester) async {
    await page(tester);
    await tap(tester, find.byKey(const Key('cell-chatgpt-CMP-02')));
    expect(find.text('1000 JPY'), findsOneWidget);
    expect(find.text('地域：JP'), findsOneWidget);
    expect(find.text('月額 / 税区分未確認'), findsOneWidget);
    expect(find.text('プラン条件：合成データ'), findsOneWidget);
  });

  testWidgets('source is opened only by explicit tap', (tester) async {
    final calls = <MethodCall>[];
    messenger.setMockMethodCallHandler(externalLinkChannel, (call) async {
      calls.add(call);
      return true;
    });
    await page(tester);
    await tap(tester, find.byKey(const Key('cell-chatgpt-CMP-01')));
    expect(find.text('合成基準値'), findsOneWidget);
    expect(calls, isEmpty);
    await tap(tester, find.text('出典 1件'));
    await tap(tester, find.text('出典を開く'));
    expect(calls.single.method, 'open');
    expect(calls.single.arguments, {'url': snapshot.sources['cmp:seed']!.url.toString()});
  });

  testWidgets('service header opens individual service details', (tester) async {
    await page(tester);
    await tap(tester, find.byKey(const Key('service-chatgpt')));
    expect(find.text('ChatGPT'), findsOneWidget);
    expect(find.text('概要・モデル'), findsOneWidget);
    expect(find.text('合成基準値'), findsOneWidget);
  });

  testWidgets('large text narrow viewport has no overflow', (tester) async {
    tester.view.physicalSize = const Size(360, 800);
    tester.view.devicePixelRatio = 1;
    tester.platformDispatcher.textScaleFactorTestValue = 1.6;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    await page(tester);
    expect(tester.takeException(), isNull);
    await tap(tester, find.byKey(const Key('topic-CMP-01')));
    expect(tester.takeException(), isNull);
  });

  test('null price remains unconfirmed and zero remains numeric', () {
    final raw = jsonDecode(fixture.readAsStringSync()) as Map<String, dynamic>;
    final plan = raw['comparison'][0]['plans'][0] as Map<String, dynamic>;
    plan['amount']['value'] = 0;
    final zero = Snapshot.parseBytes(utf8.encode(jsonEncode(raw)),
      now: DateTime.utc(2026, 12, 24));
    expect(planPrice(zero.comparison.first.plans.first), '0 JPY');
    plan['amount']['value'] = null;
    plan['amount']['status'] = 'needs_review';
    final unknown = Snapshot.parseBytes(utf8.encode(jsonEncode(raw)),
      now: DateTime.utc(2026, 12, 24));
    expect(planPrice(unknown.comparison.first.plans.first), '要確認');
  });

  test('benchmark candidate without conditions is not presented as numeric score', () {
    final raw = jsonDecode(fixture.readAsStringSync()) as Map<String, dynamic>;
    final row = <String, dynamic>{
      'model': 'Synthetic model', 'version': null,
      'task': 'text', 'metric': 'score',
      'value': {'value': 99, 'status': 'needs_review', 'source_ids': ['bench:seed'],
        'checked_at': '2026-12-23T00:00:00Z', 'conditions': null},
      'unit': 'points', 'dataset': 'Synthetic dataset',
      'evaluation_conditions': null, 'measurement_date': null,
      'publication_date': null, 'data_license': null, 'attribution': null,
    };
    raw['comparison'][0]['benchmarks'] = [row];
    final data = Snapshot.parseBytes(utf8.encode(jsonEncode(raw)),
      now: DateTime.utc(2026, 12, 24));
    expect(benchmarkValue(data.comparison.first.benchmarks.first), '数値の比較条件が未確認');
    row['version'] = 'v1';
    row['evaluation_conditions'] = 'same synthetic task';
    row['measurement_date'] = '2026-12-22';
    row['data_license'] = 'CC-BY-4.0';
    row['attribution'] = 'Synthetic source';
    row['value']['status'] = 'verified';
    final complete = Snapshot.parseBytes(utf8.encode(jsonEncode(raw)),
      now: DateTime.utc(2026, 12, 24));
    expect(benchmarkValue(complete.comparison.first.benchmarks.first), '99 points');
  });
}
