import 'dart:io';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:ai_trend/data/snapshot.dart';
import 'package:ai_trend/data/external_links.dart';
import 'package:ai_trend/ui/news_page.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Snapshot snapshot;
  final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  setUpAll(() {
    snapshot = Snapshot.parseBytes(
      File('../fixtures/snapshot-v1.synthetic.json').readAsBytesSync(),
      now: DateTime.utc(2026, 12, 24),
    );
  });
  tearDown(() => messenger.setMockMethodCallHandler(externalLinkChannel, null));

  Future<void> page(WidgetTester tester) async {
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: NewsPage(snapshot: snapshot))));
    await tester.pumpAndSettle();
  }
  Future<void> tapKey(WidgetTester tester, String key) async {
    final finder = find.byKey(Key(key));
    await tester.ensureVisible(finder);
    await tester.tap(finder);
    await tester.pumpAndSettle();
  }

  testWidgets('filter selected Daily articles without changing ranking', (tester) async {
    await page(tester);
    await tapKey(tester, 'filter-gpt');
    expect(find.text('表示 3件 / 9件'), findsOneWidget);
    expect(find.byKey(Key('article-${snapshot.daily.first.id}')), findsOneWidget);
    final gemini = snapshot.daily.firstWhere((a) => a.category == 'gemini');
    expect(find.byKey(Key('article-${gemini.id}')), findsNothing);
    await tapKey(tester, 'filter-all');
    expect(find.text('表示 9件 / 9件'), findsOneWidget);
  });

  testWidgets('Daily distinguishes no update and unconfirmed', (tester) async {
    await page(tester);
    await tapKey(tester, 'filter-copilot');
    expect(find.text('重要な更新なし（取得・処理範囲内）'), findsOneWidget);
    await tapKey(tester, 'filter-llm_oss');
    expect(find.text('未確認・収集不足'), findsOneWidget);
    await tapKey(tester, 'filter-claude');
    expect(find.text('収集・処理に不足あり'), findsOneWidget);
  });

  testWidgets('Weekly never uses Daily coverage as a weekly assertion', (tester) async {
    await page(tester);
    await tapKey(tester, 'weekly');
    await tapKey(tester, 'filter-copilot');
    expect(find.text('表示 0件 / 5件'), findsOneWidget);
    expect(find.byKey(const Key('category-coverage')), findsNothing);
    expect(find.byKey(const Key('news-empty')), findsOneWidget);
  });

  testWidgets('details open original only after explicit tap', (tester) async {
    final calls = <MethodCall>[];
    messenger.setMockMethodCallHandler(externalLinkChannel, (call) async {
      calls.add(call);
      return true;
    });
    await page(tester);
    final article = snapshot.daily.first;
    await tapKey(tester, 'article-${article.id}');
    expect(find.text('記事詳細'), findsOneWidget);
    expect(find.text(article.summary), findsOneWidget);
    expect(calls, isEmpty);
    await tapKey(tester, 'open-original');
    expect(calls.single.method, 'open');
    expect(calls.single.arguments, {'url': article.url.toString()});
  });

  testWidgets('external failure is visible and keeps article detail', (tester) async {
    messenger.setMockMethodCallHandler(externalLinkChannel, (_) async => false);
    await page(tester);
    await tapKey(tester, 'article-${snapshot.daily.first.id}');
    await tapKey(tester, 'open-original');
    expect(find.text('リンクを開けませんでした。'), findsOneWidget);
    expect(find.text('記事詳細'), findsOneWidget);
  });

  testWidgets('source status view explains coverage limitations', (tester) async {
    await page(tester);
    await tapKey(tester, 'source-status');
    expect(find.text('情報源の取得状況'), findsOneWidget);
    expect(find.textContaining('すべての記事の収集・要約完了を意味しません'), findsOneWidget);
    expect(find.text('取得成功'), findsWidgets);
  });

  test('external link guard rejects non-HTTPS and local destinations', () async {
    var calls = 0;
    messenger.setMockMethodCallHandler(externalLinkChannel, (_) async {
      calls++;
      return true;
    });
    for (final raw in [
      'http://example.com/', 'https://127.0.0.1/', 'https://[::1]/',
      'https://host.local/', 'https://example.com:8443/',
      'https://user@example.com/', 'intent://example.com/', 'https://example.com/#fragment',
    ]) {
      expect(await openExternalLink(Uri.parse(raw)), isFalse, reason: raw);
    }
    expect(calls, 0);
    expect(await openExternalLink(Uri.parse('https://example.com/news?q=1')), isTrue);
    expect(calls, 1);
  });
}
