import 'package:material_ui/material_ui.dart';
import 'data/cache_client.dart';
import 'data/snapshot.dart';

void main() => runApp(const MaterialApp(
  debugShowCheckedModeBanner:false,
  home:CacheProbe(),
));

class CacheProbe extends StatefulWidget {
  const CacheProbe({super.key});
  @override
  State<CacheProbe> createState()=>_CacheProbeState();
}

class _CacheProbeState extends State<CacheProbe> {
  final _client=const CacheClient();
  CacheResult? _result;
  bool _busy=false;
  DateTime? _lastSuccessAt;

  @override
  void initState(){super.initState();_load(false);}
  Future<void> _load(bool refresh) async {
    if(_busy)return;
    setState(()=>_busy=true);
    final previous=_result?.snapshot;
    final value=refresh?await _client.refresh(previous:previous):await _client.read(previous:previous);
    if(!mounted)return;
    setState(() {
      _busy=false;_result=value;
      if(value.lastSuccessAt!=null)_lastSuccessAt=value.lastSuccessAt;
    });
  }
  String _jst(DateTime? at){
    if(at==null)return '—';
    return '${at.toUtc().add(const Duration(hours:9)).toIso8601String().substring(0,19).replaceAll('T',' ')} JST';
  }
  String _state(){
    if(_busy)return '確認中…';
    return switch(_result?.state){
      'downloaded'=>'取得・保存成功',
      'unchanged'=>'前回と同じデータ',
      'cache'=>'端末キャッシュを読み込み',
      'empty'=>'未取得',
      'throttled'=>'再取得まで少しお待ちください',
      'error'=>_result?.snapshot==null?'取得失敗・データなし':'取得失敗・前回データを表示',
      _=>'未取得',
    };
  }
  @override
  Widget build(BuildContext context){
    final Snapshot? s=_result?.snapshot;
    return Scaffold(
      appBar:AppBar(title:const Text('AI Trend 接続確認')),
      body:SafeArea(child:ListView(padding:const EdgeInsets.all(20),children:[
        Text(_state(),style:Theme.of(context).textTheme.headlineSmall),
        const SizedBox(height:12),
        if(_result?.reason!=null) Text('状態コード：${_result!.reason}'),
        if(s!=null)...[
          Text('生成日時：${_jst(s.generatedAt)}'),
          Text('最終取得成功：${_jst(_lastSuccessAt)}'),
          Text('配信状態：${s.status}${s.isDelayed()? "（更新遅れ）" : ""}'),
          const SizedBox(height:16),
          Text('Daily：${s.daily.length}件 / Weekly：${s.weekly.length}件'),
          Text('比較：${s.comparison.length}サービス / LLM：${s.llmOss.length}モデル'),
          const SizedBox(height:12),
          for(final a in s.daily) ListTile(title:Text(a.title),subtitle:Text('${a.category} ・ ${a.importance}')),
        ],
        const SizedBox(height:20),
        FilledButton(onPressed:_busy?null:()=>_load(true),child:const Text('本番データを取得')),
        OutlinedButton(onPressed:_busy?null:()=>_load(false),child:const Text('保存済みデータを読み込む')),
        const SizedBox(height:12),
        const Text('接続確認用画面です。手動取得は配信済みJSONのみ。AI APIは呼び出しません。'),
      ])),
    );
  }
}
