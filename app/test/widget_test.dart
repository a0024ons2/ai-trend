import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:ai_trend/data/cache_client.dart';
import 'package:ai_trend/data/snapshot.dart';
import 'package:ai_trend/ui/trend_app.dart';

class FakeClient extends CacheClient {
  FakeClient({required this.initial,required this.updated});
  final CacheResult initial;
  final CacheResult updated;
  int reads=0;
  int refreshes=0;
  @override
  Future<CacheResult> read({Snapshot? previous,DateTime? now}) async {
    reads++;return initial;
  }
  @override
  Future<CacheResult> refresh({Snapshot? previous,DateTime? now}) async {
    refreshes++;
    return updated;
  }
}
void main(){
  late Snapshot fixture;
  setUpAll((){
    fixture=Snapshot.parseBytes(File('../fixtures/snapshot-v1.synthetic.json').readAsBytesSync(),
      now:DateTime.utc(2026,12,24));
  });
  CacheResult cached()=>CacheResult(state:'cache',snapshot:fixture,lastSuccessAt:DateTime.utc(2026,12,23,1));
  testWidgets('startup shows cached news and no automatic refresh',(tester)async{
    final client=FakeClient(initial:cached(),updated:cached());
    await tester.pumpWidget(AiTrendApp(client:client));await tester.pumpAndSettle();
    expect(client.reads,1);expect(client.refreshes,0);
    expect(find.text('AI Trend'),findsOneWidget);
    expect(find.byKey(const Key('daily')),findsOneWidget);
    expect(find.text('保存済みデータを表示'),findsOneWidget);
    expect(find.text('Daily  9件'),findsOneWidget);
  });
  testWidgets('switch weekly and back',(tester)async{
    final client=FakeClient(initial:cached(),updated:cached());
    await tester.pumpWidget(AiTrendApp(client:client));await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('weekly')));await tester.pumpAndSettle();
    expect(find.text('直近7日間の重要ニュース'),findsOneWidget);
    await tester.tap(find.byKey(const Key('daily')));await tester.pumpAndSettle();
    expect(find.text('直近24時間のニュース'),findsOneWidget);
  });
  testWidgets('three destinations preserve same cache',(tester)async{
    final client=FakeClient(initial:cached(),updated:cached());
    await tester.pumpWidget(AiTrendApp(client:client));await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('nav-comparison')));await tester.pumpAndSettle();
    expect(find.text('サービス一覧'),findsOneWidget);
    expect(find.text('5サービス'),findsOneWidget);
    await tester.tap(find.byKey(const Key('nav-oss')));await tester.pumpAndSettle();
    expect(find.text('モデル一覧'),findsOneWidget);
    expect(find.text('1モデル'),findsOneWidget);
    await tester.tap(find.byKey(const Key('nav-news')));await tester.pumpAndSettle();
    expect(find.byKey(const Key('daily')),findsOneWidget);
    expect(client.reads,1);expect(client.refreshes,0);
  });
  testWidgets('empty cache offers fetch on all tabs',(tester)async{
    const empty=CacheResult(state:'empty');
    final client=FakeClient(initial:empty,updated:CacheResult(state:'downloaded',snapshot:fixture));
    await tester.pumpWidget(AiTrendApp(client:client));await tester.pumpAndSettle();
    expect(find.text('データがまだありません'),findsOneWidget);
    await tester.tap(find.byKey(const Key('nav-comparison')));await tester.pumpAndSettle();
    expect(find.byKey(const Key('first-fetch')),findsOneWidget);
    await tester.tap(find.byKey(const Key('first-fetch')));await tester.pumpAndSettle();
    expect(find.text('サービス一覧'),findsOneWidget);expect(client.refreshes,1);
  });
  testWidgets('network failure keeps visible cached news',(tester)async{
    final client=FakeClient(initial:cached(),updated:CacheResult(state:'error',snapshot:fixture));
    await tester.pumpWidget(AiTrendApp(client:client));await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('refresh')));await tester.pumpAndSettle();
    expect(find.text('取得失敗・前回データを表示'),findsOneWidget);
    expect(find.text('Daily  9件'),findsOneWidget);
  });
  testWidgets('large text on narrow screen has no layout exception',(tester)async{
    tester.view.physicalSize=const Size(360,800);
    tester.view.devicePixelRatio=1;
    tester.platformDispatcher.textScaleFactorTestValue=1.6;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    final client=FakeClient(initial:cached(),updated:cached());
    await tester.pumpWidget(AiTrendApp(client:client));await tester.pumpAndSettle();
    expect(tester.takeException(),isNull);
  });
  test('fact states and false/zero/null distinct',(){
    final comp={for(final c in fixture.comparison)c.serviceId:c};
    expect(factValue(comp['github_copilot']!.facts['CMP-04']),'非対応');
    expect(factValue(fixture.llmOss.first.facts['OSS-04']),'0');
    expect(factValue(comp['gemini']!.facts['CMP-05']),'対象外');
    expect(factState('needs_review'),'要確認');
  });
}
