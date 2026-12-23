import 'dart:typed_data';
import 'package:flutter/services.dart';
import 'snapshot.dart';

class CacheResult {
  const CacheResult({required this.state, this.snapshot, this.reason, this.lastSuccessAt});
  final String state;
  final Snapshot? snapshot;
  final String? reason;
  final DateTime? lastSuccessAt;
}

/// Android is the only writer. Flutter validates returned bytes before display.
class CacheClient {
  const CacheClient({this.channel = const MethodChannel('com.a0024ons2.ai_trend/cache')});
  final MethodChannel channel;
  Future<CacheResult> read({Snapshot? previous,DateTime? now}) => _call('read',previous,now);
  Future<CacheResult> refresh({Snapshot? previous,DateTime? now}) => _call('refresh',previous,now);

  Future<CacheResult> _call(String method,Snapshot? previous,DateTime? now) async {
    try {
      final value = await channel.invokeMapMethod<String,dynamic>(method);
      if (value == null) throw const FormatException('Empty channel result');
      final state = value['state'];
      if (!const ['empty','cache','downloaded','unchanged','error','throttled'].contains(state)) {
        throw const FormatException('Unknown cache state');
      }
      final raw = value['bytes'];
      if (raw != null && raw is! Uint8List) throw const FormatException('Invalid bytes');
      final data = raw == null ? null : Snapshot.parseBytes(raw as Uint8List,previous:previous,now:now);
      if (data == null && const ['cache','downloaded','unchanged'].contains(state)) {
        throw const FormatException('Missing cache data');
      }
      if (data != null && value['generatedAt'] != data.generatedAt.toIso8601String().replaceFirst('.000Z','Z')) {
        throw const FormatException('Generation metadata mismatch');
      }
      final last = value['lastSuccessAt'];
      final reason = value['reason'];
      if (last != null && last is! String) throw const FormatException('Invalid fetch time');
      if (reason != null && reason is! String) throw const FormatException('Invalid error reason');
      return CacheResult(state: state as String,snapshot:data??previous,
        reason:reason as String?,lastSuccessAt:last==null?null:DateTime.parse(last as String).toUtc());
    } catch (_) {
      return CacheResult(state:'error',snapshot:previous,reason:'channel_or_validation');
    }
  }
}
