import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ai_trend/data/cache_client.dart';
import 'package:ai_trend/data/snapshot.dart';

void main(){
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel=MethodChannel('com.a0024ons2.ai_trend/cache');
  const client=CacheClient(channel:channel);
  final messenger=TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  final now=DateTime.utc(2026,12,24);
  late Uint8List fixture;
  late Snapshot previous;
  setUpAll((){
    fixture=File('../fixtures/snapshot-v1.synthetic.json').readAsBytesSync();
    previous=Snapshot.parseBytes(fixture,now:now);
  });
  tearDown(()=>messenger.setMockMethodCallHandler(channel,null));
  Map<String,dynamic> result(String state,{Uint8List? bytes,String? reason})=> {
    'state':state,'bytes':bytes,'reason':reason,
    'generatedAt':bytes==null?null:'2026-12-23T00:00:00Z',
    'lastSuccessAt':bytes==null?null:'2026-12-23T01:00:00Z'
  };
  test('read cache',()async{
    messenger.setMockMethodCallHandler(channel,(call)async{
      expect(call.method,'read');return result('cache',bytes:fixture);
    });
    final value=await client.read(now:now);
    expect(value.state,'cache');expect(value.snapshot!.daily.length,9);
  });
  test('empty',()async{
    messenger.setMockMethodCallHandler(channel,(_)async=>result('empty'));
    expect((await client.read(now:now)).snapshot,isNull);
  });
  test('manual refresh',()async{
    messenger.setMockMethodCallHandler(channel,(call)async{
      expect(call.method,'refresh');return result('downloaded',bytes:fixture);
    });
    expect((await client.refresh(now:now)).state,'downloaded');
  });
  test('unchanged preserves identity',()async{
    messenger.setMockMethodCallHandler(channel,(_)async=>result('unchanged',bytes:fixture));
    expect(identical((await client.refresh(previous:previous,now:now)).snapshot,previous),true);
  });
  test('offline returns cache',()async{
    messenger.setMockMethodCallHandler(channel,(_)async=>result('error',bytes:fixture,reason:'network_or_storage'));
    final value=await client.refresh(previous:previous,now:now);
    expect(value.state,'error');expect(value.snapshot,previous);
  });
  test('channel exception preserves memory cache',()async{
    messenger.setMockMethodCallHandler(channel,(_)async=>throw PlatformException(code:'cache_error'));
    final value=await client.refresh(previous:previous,now:now);
    expect(value.state,'error');expect(value.snapshot,previous);
  });
  test('invalid bytes preserve memory cache',()async{
    messenger.setMockMethodCallHandler(channel,(_)async=>result('downloaded',bytes:Uint8List.fromList([0xff])));
    expect((await client.refresh(previous:previous,now:now)).snapshot,previous);
  });
  test('same generation different data rejected',()async{
    final d=jsonDecode(utf8.decode(fixture));d['comparison'][0]['name']='changed';
    final bytes=Uint8List.fromList(utf8.encode(jsonEncode(d)));
    messenger.setMockMethodCallHandler(channel,(_)async=>result('downloaded',bytes:bytes));
    expect((await client.refresh(previous:previous,now:now)).state,'error');
  });
  test('invalid generation metadata rejected',()async{
    messenger.setMockMethodCallHandler(channel,(_)async{
      final x=result('cache',bytes:fixture);x['generatedAt']='bad';return x;
    });
    expect((await client.read(now:now)).state,'error');
  });
  test('throttled displays old cache',()async{
    messenger.setMockMethodCallHandler(channel,(_)async=>result('throttled',bytes:fixture,reason:'manual_interval'));
    expect((await client.refresh(previous:previous,now:now)).state,'throttled');
  });
}
