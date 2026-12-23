import 'dart:convert';
import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:ai_trend/data/snapshot.dart';

final clock = DateTime.utc(2026,12,24);
late List<int> fixture;
Map<String,dynamic> data() => jsonDecode(utf8.decode(fixture)) as Map<String,dynamic>;
List<int> encode(Map<String,dynamic> s) => utf8.encode(jsonEncode(s));
Snapshot parse(List<int> bytes,{Snapshot? previous,DateTime? now}) =>
    Snapshot.parseBytes(bytes,now:now??clock,previous:previous);
void reject(void Function(Map<String,dynamic>) mutate) {
  final s=data();mutate(s);
  expect(()=>parse(encode(s)),throwsFormatException);
}
void main() {
  setUpAll(() {
    fixture=File('../fixtures/snapshot-v1.synthetic.json').readAsBytesSync();
  });
  test('synthetic fixture, all categories and service IDs',(){
    final s=parse(fixture);
    expect(s.schemaVersion,1);
    expect(s.status,'partial');
    expect(s.articles.length,9);
    expect(s.daily.length,9);
    expect(s.weekly.length,5);
    expect(s.widget.keys.toSet(),categories.toSet());
    expect(s.comparison.map((x)=>x.serviceId).toSet(),services.toSet());
    expect(s.llmOss.length,1);
    expect(s.generatedAt,DateTime.utc(2026,12,23));
  });
  test('widget states distinguish empty and unconfirmed',(){
    final s=parse(fixture);
    expect(s.widget['gpt']!.status,'ok');
    expect(s.widget['claude']!.status,'partial');
    expect(s.widget['copilot']!.status,'no_update');
    expect(s.widget['copilot']!.articleId,isNull);
    expect(s.widget['llm_oss']!.status,'unconfirmed');
    expect(s.widget['llm_oss']!.articleId,isNull);
  });
  test('values distinguish false, zero, null and stale',(){
    final s=parse(fixture);
    final c={for(final x in s.comparison)x.serviceId:x};
    expect(c['github_copilot']!.facts['CMP-04']!.value,false);
    expect(s.llmOss.first.facts['OSS-04']!.value,0);
    expect(c['chatgpt']!.facts['CMP-03']!.status,'stale');
    expect(c['chatgpt']!.facts['CMP-03']!.checkedAt,DateTime.utc(2026,12,22));
    expect(c['gemini']!.facts['CMP-05']!.status,'not_applicable');
    expect(c['gemini']!.facts['CMP-05']!.value,isNull);
    expect(c['microsoft_copilot']!.facts['CMP-09']!.status,'needs_review');
    expect(c['microsoft_copilot']!.facts['CMP-09']!.value,isNull);
  });
  test('resolved article and evidence links',(){
    final s=parse(fixture);
    for(final a in [...s.daily,...s.weekly]){
      expect(s.articles[a.id]!.title,a.title);
      expect(a.url.scheme,'https');
      for(final id in a.sourceIds){expect(s.sources[id],isNotNull);}
    }
  });
  test('time freshness at 36 hours',(){
    final s=parse(fixture);
    expect(s.isDelayed(now:DateTime.utc(2026,12,24,11,59)),false);
    expect(s.isDelayed(now:DateTime.utc(2026,12,24,12)),true);
  });
  test('same bytes same generation reuse',(){
    final s=parse(fixture);
    expect(identical(parse(fixture,previous:s),s),true);
  });
  test('same generation different bytes rejected',(){
    final s=parse(fixture);final b=data();b['comparison'][0]['name']='changed';
    expect(()=>parse(encode(b),previous:s),throwsFormatException);
  });
  test('older generation rejected against cache',(){
    final b=data();b['generated_at']='2026-12-23T01:00:00Z';b['window_end']='2026-12-23T00:00:01Z';
    final newer=parse(encode(b));
    expect(()=>parse(fixture,previous:newer),throwsFormatException);
  });
  test('missing root key',()=>reject((s)=>s.remove('sources')));
  test('unknown root key',()=>reject((s)=>s['unexpected']=true));
  test('noninteger schema',()=>reject((s)=>s['schema_version']=1.0));
  test('unsupported schema',()=>reject((s)=>s['schema_version']=2));
  test('failed generation',()=>reject((s)=>s['status']='failed'));
  test('future generation',()=>reject((s)=>s['generated_at']='2026-12-25T00:00:00Z'));
  test('invalid calendar timestamp',()=>reject((s)=>s['generated_at']='2026-11-31T00:00:00Z'));
  test('window after generation',()=>reject((s)=>s['window_end']='2026-12-23T00:00:01Z'));
  test('dangling selection',()=>reject((s)=>s['daily_ids'][0]='a_000000000000000000000000'));
  test('duplicate selection',()=>reject((s)=>s['daily_ids'][1]=s['daily_ids'][0]));
  test('noncanonical selection order',()=>reject((s){final a=s['daily_ids'];final t=a[0];a[0]=a[1];a[1]=t;}));
  test('article source mismatch',()=>reject((s)=>s['articles'].values.first['source_ids']=['cmp:seed']));
  test('article identity mismatch',()=>reject((s)=>s['articles'].values.first['url']='https://news.example.com/other'));
  test('article period boundary',()=>reject((s)=>s['articles'].values.first['published_at']='2026-12-16T00:00:00Z'));
  test('non HTTPS source URL',()=>reject((s)=>s['sources']['cmp:seed']['url']='http://info.example.com/plan'));
  test('credentials in source URL',()=>reject((s)=>s['sources']['cmp:seed']['url']='https://user@info.example.com/plan'));
  test('private-looking source URL',()=>reject((s)=>s['sources']['cmp:seed']['url']='https://127.0.0.1/plan'));
  test('duplicate service',()=>reject((s)=>s['comparison'][1]['service_id']=s['comparison'][0]['service_id']));
  test('duplicate model',()=>reject((s)=>s['llm_oss'].add(s['llm_oss'][0])));
  test('unknown fact cannot contain value',()=>reject((s)=>s['comparison'][0]['facts']['CMP-04']['value']='bad'));
  test('verified value requires evidence',()=>reject((s)=>s['comparison'][0]['facts']['CMP-01']['source_ids']=[]));
  test('negative price',()=>reject((s)=>s['comparison'][0]['plans'][0]['amount']['value']=-1));
  test('widget mismatch',()=>reject((s)=>s['widget']['gpt']['article_id']=null));
  test('oversize response',()=>expect(()=>parse(List.filled(maxSnapshotBytes+1,32)),throwsFormatException));
  test('invalid UTF8',()=>expect(()=>parse([0xff]),throwsFormatException));
  test('invalid JSON',()=>expect(()=>parse(utf8.encode('{')),throwsFormatException));
  test('duplicate JSON key',()=>expect(()=>parse(utf8.encode('{"schema_version":1,"schema_version":1}')),throwsFormatException));
  test('escaped duplicate key',()=>expect(()=>parse(utf8.encode(r'{"a":1,"\u0061":2}')),throwsFormatException));
  test('nonfinite number',()=>expect(()=>parse(utf8.encode('{"a":1e999}')),throwsFormatException));
  test('deep nesting',()=>expect(()=>parse(utf8.encode('{"a":${List.filled(65,'[').join()}0${List.filled(65,']').join()}}')),throwsFormatException));
  test('legitimate empty news',(){
    final b=data();b['articles']={};b['daily_ids']=[];b['weekly_ids']=[];
    for(final w in b['widget'].values){w['article_id']=null;if(w['status']=='ok')w['status']='no_update';}
    expect(parse(encode(b)).daily,isEmpty);
  });
}
