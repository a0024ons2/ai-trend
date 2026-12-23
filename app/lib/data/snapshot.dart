import 'dart:convert';
import 'package:crypto/crypto.dart';
import 'snapshot_schema.dart';

typedef Json = Map<String, dynamic>;
const maxSnapshotBytes = 500000;
const categories = ['gpt', 'claude', 'gemini', 'copilot', 'llm_oss'];
const services = [
  'chatgpt', 'claude', 'gemini', 'microsoft_copilot', 'github_copilot'
];
final Json _schema = jsonDecode(snapshotSchemaJson) as Json;

Never _bad(String reason) => throw FormatException('Snapshot v1: $reason');
void _need(bool value, String reason) {
  if (!value) _bad(reason);
}

Json _map(dynamic v) => v is Json ? v : _bad('object');
List<dynamic> _list(dynamic v) => v is List ? v : _bad('array');
List<String> _strings(dynamic v) => List<String>.unmodifiable(_list(v).cast<String>());
bool _sameList(List<dynamic> a, List<dynamic> b) =>
    a.length == b.length && List.generate(a.length, (i) => a[i] == b[i]).every((x) => x);
bool _sameSet(Set<String> a, Set<String> b) =>
    a.length == b.length && a.containsAll(b);

/// A bounded JSON parser, rejecting duplicate object keys before map insertion.
/// Strings and scalar syntax are delegated to Dart's JSON decoder.
class _StrictJson {
  _StrictJson(this.text);
  final String text;
  int pos = 0;
  void _space() {
    while (pos < text.length && const [9, 10, 13, 32].contains(text.codeUnitAt(pos))) {
      pos++;
    }
  }

  bool _take(String token) {
    _space();
    if (!text.startsWith(token, pos)) return false;
    pos += token.length;
    return true;
  }

  String _string() {
    _space();
    if (pos >= text.length || text.codeUnitAt(pos) != 34) _bad('string');
    final start = pos++;
    while (pos < text.length) {
      final c = text.codeUnitAt(pos++);
      if (c == 92) {
        if (pos >= text.length) _bad('escape');
        pos++;
      } else if (c == 34) {
        final value = jsonDecode(text.substring(start, pos)) as String;
        final units = value.codeUnits;
        for (var i = 0; i < units.length; i++) {
          if (units[i] >= 0xd800 && units[i] <= 0xdbff) {
            if (++i >= units.length || units[i] < 0xdc00 || units[i] > 0xdfff) {
              _bad('unpaired surrogate');
            }
          } else if (units[i] >= 0xdc00 && units[i] <= 0xdfff) {
            _bad('unpaired surrogate');
          }
        }
        return value;
      }
    }
    _bad('unterminated string');
  }

  dynamic _value(int depth) {
    _need(depth <= 64, 'nesting depth');
    _space();
    if (pos >= text.length) _bad('missing value');
    if (_take('{')) {
      final result = <String, dynamic>{};
      if (_take('}')) return result;
      do {
        final key = _string();
        _need(!result.containsKey(key), 'duplicate JSON key');
        _need(_take(':'), 'missing colon');
        result[key] = _value(depth + 1);
        if (_take('}')) return result;
        _need(_take(','), 'object delimiter');
      } while (true);
    }
    if (_take('[')) {
      final result = <dynamic>[];
      if (_take(']')) return result;
      do {
        result.add(_value(depth + 1));
        if (_take(']')) return result;
        _need(_take(','), 'array delimiter');
      } while (true);
    }
    if (text.codeUnitAt(pos) == 34) return _string();
    if (_take('true')) return true;
    if (_take('false')) return false;
    if (_take('null')) return null;
    final match = RegExp(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?').matchAsPrefix(text, pos);
    if (match == null) _bad('invalid JSON scalar');
    pos = match.end;
    final token = match.group(0)!;
    final n = jsonDecode(token);
    _need(n is num && n.isFinite, 'nonfinite number');
    return n;
  }

  Json parse() {
    final result = _map(_value(0));
    _space();
    _need(pos == text.length, 'trailing data');
    return result;
  }
}

/// The closed subset of JSON Schema used by the server schema v1.
void _shape(dynamic v, Json s) {
  if (s.containsKey(r'$ref')) {
    _shape(v, _map(_map(_schema[r'$defs'])[(s[r'$ref'] as String).split('/').last]));
    return;
  }
  if (s.containsKey('anyOf')) {
    for (final branch in _list(s['anyOf'])) {
      try {
        _shape(v, _map(branch));
        return;
      } on FormatException {
        // Try the next alternative.
      }
    }
    _bad('anyOf');
  }
  if (s.containsKey('const')) {
    _need(v.runtimeType == s['const'].runtimeType && v == s['const'], 'constant');
  }
  if (s.containsKey('enum')) {
    _need(_list(s['enum']).any((x) => x.runtimeType == v.runtimeType && x == v), 'enum');
  }
  final type = s['type'];
  if (type != null) {
    final types = type is List ? type : [type];
    _need(types.any((t) => switch (t) {
      'object' => v is Json,
      'array' => v is List,
      'string' => v is String,
      'number' => v is num && v.isFinite,
      'boolean' => v is bool,
      'null' => v == null,
      _ => false,
    }), 'type');
  }
  if (v is String) {
    final length = v.runes.length;
    _need(length >= (s['minLength'] ?? 0) && length <= (s['maxLength'] ?? 1000000000), 'string bounds');
    if (s['pattern'] != null) _need(RegExp(s['pattern'] as String).hasMatch(v), 'pattern');
    _need(!v.runes.any((c) => c < 32 || c == 127), 'control character');
  }
  if (v is List) {
    _need(v.length <= (s['maxItems'] ?? 1000000000), 'array bounds');
    if (s['items'] != null) {
      for (final x in v) { _shape(x, _map(s['items'])); }
    }
  }
  if (v is Json) {
    _need(v.length <= (s['maxProperties'] ?? 1000000000), 'object bounds');
    final props = _map(s['properties'] ?? <String, dynamic>{});
    _need(v.keys.toSet().containsAll(_list(s['required'] ?? [])), 'required keys');
    for (final e in v.entries) {
      if (props.containsKey(e.key)) {
        _shape(e.value, _map(props[e.key]));
      } else if (s['additionalProperties'] == false) {
        _bad('unexpected key');
      } else if (s['additionalProperties'] is Json) {
        _shape(e.value, _map(s['additionalProperties']));
      }
    }
  }
}

DateTime _time(dynamic s) {
  if (s is! String || !RegExp(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$').hasMatch(s)) {
    _bad('timestamp');
  }
  final t = DateTime.tryParse(s);
  if (t == null || t.year < 1 || t.toIso8601String().replaceFirst('.000Z', 'Z') != s) {
    _bad('timestamp');
  }
  return t;
}
DateTime? _nullableTime(dynamic s) => s == null ? null : _time(s);
void _day(dynamic s, DateTime limit) {
  if (s == null) return;
  _need(s is String && RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(s), 'date');
  final d = _time('${s}T00:00:00Z');
  _need(!d.isAfter(limit), 'future date');
}
Uri _url(String raw) {
  final u = Uri.tryParse(raw);
  _need(raw.startsWith('https://') && u != null &&
      !RegExp(r'\s|\\').hasMatch(raw) && !raw.contains('#'), 'HTTPS URL');
  final uri = u!;
  final h = uri.host.toLowerCase();
  _need(uri.scheme == 'https' && !uri.authority.contains('@') &&
      uri.port == 443 && h.contains('.') && !h.endsWith('.') &&
      !RegExp(r'^[0-9.]+$').hasMatch(h) && !h.contains(':') &&
      !['.local', '.internal', '.localhost'].any(h.endsWith), 'URL host');
  return uri;
}
bool _inWindow(DateTime t, DateTime end, int hours) =>
    t.isAfter(end.subtract(Duration(hours: hours))) && !t.isAfter(end);
void _refs(List<String> ids, Json sources) {
  _need(ids.toSet().length == ids.length && ids.every(sources.containsKey), 'source reference');
}
void _fact(Json f, Json sources, DateTime generated) {
  final ids = _strings(f['source_ids']);
  _refs(ids, sources);
  final at = _nullableTime(f['checked_at']);
  _need(at == null || !at.isAfter(generated), 'fact future');
  final state = f['status'];
  if (state == 'unknown' || state == 'not_applicable') _need(f['value'] == null, 'unknown value');
  if (state == 'verified' || state == 'stale') {
    _need(f['value'] != null && ids.isNotEmpty && at != null, 'missing evidence');
  }
  if (state == 'verified') {
    _need(ids.every((i) => _map(sources[i])['status'] == 'ok'), 'verified source unavailable');
  }
}
void _bench(dynamic rows, Json sources, DateTime generated) {
  for (final item in _list(rows)) {
    final b = _map(item), f = _map(_map(item)['value']);
    _fact(f, sources, generated);
    _day(b['measurement_date'], generated);
    _day(b['publication_date'], generated);
    if (f['status'] == 'verified') {
      _need(['version','measurement_date','evaluation_conditions','data_license','attribution'].every((k) => b[k] != null), 'benchmark conditions');
    }
    _need(f['value'] == null || f['value'] is num, 'benchmark number');
  }
}

void _validate(Json s, DateTime now) {
  _shape(s, _schema);
  _need(s['status'] != 'failed', 'failed generation');
  final generated = _time(s['generated_at']), window = _time(s['window_end']);
  _need(!generated.isAfter(now.toUtc()) && !window.isAfter(generated), 'generation chronology');
  final sources = _map(s['sources']), articles = _map(s['articles']);
  final sourceIdPattern = RegExp(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$');
  for (final e in sources.entries) {
    _need(sourceIdPattern.hasMatch(e.key), 'source ID');
    final src = _map(e.value);
    _url(src['url'] as String);
    final checked = _time(src['checked_at']), last = _nullableTime(src['last_success_at']);
    _need(!checked.isAfter(generated) && (last == null || !last.isAfter(checked)), 'source chronology');
    _need(src['status'] != 'ok' || last != null, 'source success missing');
  }
  if (s['status'] == 'ok') {
    _need(sources.values.every((x) => _map(x)['status'] == 'ok'), 'overall status');
  }
  _need(articles.length <= 40, 'article retention bound');
  for (final e in articles.entries) {
    final a = _map(e.value);
    final ids = _strings(a['source_ids']);
    _refs(ids, sources);
    final raw = a['url'] as String;
    _url(raw);
    final id = 'a_${sha256.convert(utf8.encode(raw)).toString().substring(0,24)}';
    _need(ids.isNotEmpty && a['id'] == e.key && e.key == id, 'article identity');
    _need(_inWindow(_time(a['published_at']), window, 168), 'article window');
    _need(ids.every((i) => _map(sources[i])['kind'] == 'news' && _map(sources[i])['category'] == a['category']), 'article source category');
  }
  final ranked = articles.values.map(_map).toList()
    ..sort((a, b) {
      final important = (b['importance'] == 'high' ? 1 : 0) - (a['importance'] == 'high' ? 1 : 0);
      if (important != 0) return important;
      final time = (b['published_at'] as String).compareTo(a['published_at'] as String);
      return time != 0 ? time : (b['id'] as String).compareTo(a['id'] as String);
    });
  final daily = ranked.where((a) => _inWindow(_time(a['published_at']),window,24)).toList();
  final weekly = ranked.where((a) => _inWindow(_time(a['published_at']),window,168)).toList();
  _need(_sameList(_strings(s['daily_ids']),daily.take(10).map((a) => a['id']).toList()), 'daily selection');
  _need(_sameList(_strings(s['weekly_ids']),weekly.take(5).map((a) => a['id']).toList()), 'weekly selection');
  for (final c in categories) {
    final w = _map(_map(s['widget'])[c]);
    final matches = daily.where((a) => a['category'] == c);
    final rep = matches.isEmpty ? null : matches.first['id'];
    _need(w['article_id'] == rep, 'widget selection');
    if (w['status'] == 'ok' || w['status'] == 'no_update') {
      final ss = sources.values.map(_map).where((a) => a['kind'] == 'news' && a['category'] == c);
      _need(ss.isNotEmpty && ss.every((a) => a['status'] == 'ok'), 'widget source completeness');
      _need(w['status'] == (rep == null ? 'no_update' : 'ok'), 'widget status');
    } else if (w['status'] == 'unconfirmed') {
      _need(rep == null, 'widget status');
    }
  }
  final comps = _list(s['comparison']).map(_map).toList();
  _need(comps.length == services.length && _sameSet(comps.map((x) => x['service_id'] as String).toSet(), services.toSet()), 'service coverage');
  for (final c in comps) {
    for (final f in _map(c['facts']).values) { _fact(_map(f), sources, generated); }
    final plans = _list(c['plans']).map(_map).toList();
    _need(plans.map((p) => p['plan_id']).toSet().length == plans.length, 'duplicate plan');
    for (final p in plans) {
      final f = _map(p['amount']);
      _fact(f,sources,generated);
      final amount = f['value'];
      _need(amount == null || (amount is num && amount >= 0), 'price');
      if (f['status'] == 'verified') {
        _need(p['region'] != null && p['currency'] != null && p['billing_cycle'] != 'unknown', 'price conditions');
      }
    }
    _bench(c['benchmarks'],sources,generated);
  }
  final models = _list(s['llm_oss']).map(_map).toList();
  _need(models.map((m) => m['model_id']).toSet().length == models.length, 'duplicate model');
  for (final m in models) {
    for (final f in _map(m['facts']).values) { _fact(_map(f), sources, generated); }
    for (final k in ['license_id','local_execution','api']) { _fact(_map(m[k]), sources, generated); }
    _day(m['release_date'], generated);
    if (m['license_url'] != null) _url(m['license_url'] as String);
    _bench(m['benchmarks'],sources,generated);
  }
}

/// Read-only representation. Nested collections are frozen as well.
dynamic _freeze(dynamic v) {
  if (v is Json) return Map<String,dynamic>.unmodifiable(v.map((k,x) => MapEntry(k,_freeze(x))));
  if (v is List) return List<dynamic>.unmodifiable(v.map(_freeze));
  return v;
}

class Snapshot {
  Snapshot._(this._data,this._bytes);
  final Json _data;
  final List<int> _bytes;
  static Snapshot parseBytes(List<int> bytes,{DateTime? now,Snapshot? previous}) {
    _need(bytes.isNotEmpty && bytes.length<=maxSnapshotBytes, 'byte bounds');
    final data = _StrictJson(utf8.decode(bytes,allowMalformed:false)).parse();
    _validate(data,now ?? DateTime.now());
    final s = Snapshot._(_freeze(data) as Json,List<int>.unmodifiable(bytes));
    if (previous != null) {
      _need(!s.generatedAt.isBefore(previous.generatedAt),'generation rollback');
      if (s.generatedAt == previous.generatedAt) {
        _need(_sameList(s._bytes,previous._bytes),'same generation different bytes');
        return previous;
      }
      _need(s.windowEnd.isAfter(previous.windowEnd),'window rollback');
    }
    return s;
  }
  int get schemaVersion => _data['schema_version'] as int;
  DateTime get generatedAt => _time(_data['generated_at']);
  DateTime get windowEnd => _time(_data['window_end']);
  String get status => _data['status'] as String;
  Map<String,Source> get sources => Map.unmodifiable(_map(_data['sources']).map((k,v)=>MapEntry(k,Source._(_map(v)))));
  Map<String,Article> get articles => Map.unmodifiable(_map(_data['articles']).map((k,v)=>MapEntry(k,Article._(_map(v)))));
  List<Article> get daily => List.unmodifiable(_strings(_data['daily_ids']).map((i)=>articles[i]!));
  List<Article> get weekly => List.unmodifiable(_strings(_data['weekly_ids']).map((i)=>articles[i]!));
  Map<String,WidgetSelection> get widget => Map.unmodifiable(_map(_data['widget']).map((k,v)=>MapEntry(k,WidgetSelection._(_map(v)))));
  List<Comparison> get comparison => List.unmodifiable(_list(_data['comparison']).map((v)=>Comparison._(_map(v))));
  List<LlmModel> get llmOss => List.unmodifiable(_list(_data['llm_oss']).map((v)=>LlmModel._(_map(v))));
  bool isDelayed({DateTime? now}) => (now ?? DateTime.now()).toUtc().difference(generatedAt)>=const Duration(hours:36);
}

class Source {
  Source._(this._d);
  final Json _d;
  Uri get url => _url(_d['url'] as String);
  String get kind => _d['kind'] as String;
  String? get category => _d['category'] as String?;
  String get status => _d['status'] as String;
  DateTime get checkedAt => _time(_d['checked_at']);
  DateTime? get lastSuccessAt => _nullableTime(_d['last_success_at']);
  String? get documentHash => _d['document_hash'] as String?;
}
class Article {
  Article._(this._d);
  final Json _d;
  String get id => _d['id'] as String;
  String get category => _d['category'] as String;
  String get title => _d['title_ja'] as String;
  String get summary => _d['summary_ja'] as String;
  DateTime get publishedAt => _time(_d['published_at']);
  String get importance => _d['importance'] as String;
  String get summaryOrigin => _d['summary_origin'] as String;
  List<String> get sourceIds => _strings(_d['source_ids']);
  Uri get url => _url(_d['url'] as String);
}
class WidgetSelection {
  WidgetSelection._(this._d);
  final Json _d;
  String? get articleId => _d['article_id'] as String?;
  String get status => _d['status'] as String;
}
class Fact {
  Fact._(this._d);
  final Json _d;
  Object? get value => _d['value'];
  String get status => _d['status'] as String;
  List<String> get sourceIds => _strings(_d['source_ids']);
  DateTime? get checkedAt => _nullableTime(_d['checked_at']);
  String? get conditions => _d['conditions'] as String?;
}
Map<String,Fact> _facts(dynamic v) => Map.unmodifiable(_map(v).map((k,x)=>MapEntry(k,Fact._(_map(x)))));
List<Benchmark> _benchmarks(dynamic v) => List.unmodifiable(_list(v).map((x)=>Benchmark._(_map(x))));
class Plan {
  Plan._(this._d);
  final Json _d;
  String get id => _d['plan_id'] as String;
  String? get region => _d['region'] as String?;
  String? get currency => _d['currency'] as String?;
  String get tax => _d['tax'] as String;
  String get billingCycle => _d['billing_cycle'] as String;
  Fact get amount => Fact._(_map(_d['amount']));
  String? get conditions => _d['conditions'] as String?;
}
class Benchmark {
  Benchmark._(this._d);
  final Json _d;
  String get model => _d['model'] as String;
  String? get version => _d['version'] as String?;
  String get task => _d['task'] as String;
  String get metric => _d['metric'] as String;
  Fact get value => Fact._(_map(_d['value']));
  String get unit => _d['unit'] as String;
  String get dataset => _d['dataset'] as String;
  String? get evaluationConditions => _d['evaluation_conditions'] as String?;
  String? get measurementDate => _d['measurement_date'] as String?;
  String? get publicationDate => _d['publication_date'] as String?;
  String? get dataLicense => _d['data_license'] as String?;
  String? get attribution => _d['attribution'] as String?;
}
class Comparison {
  Comparison._(this._d);
  final Json _d;
  String get serviceId => _d['service_id'] as String;
  String get name => _d['name'] as String;
  Map<String,Fact> get facts => _facts(_d['facts']);
  List<Plan> get plans => List.unmodifiable(_list(_d['plans']).map((x)=>Plan._(_map(x))));
  List<Benchmark> get benchmarks => _benchmarks(_d['benchmarks']);
}
class LlmModel {
  LlmModel._(this._d);
  final Json _d;
  String get modelId => _d['model_id'] as String;
  String get family => _d['family'] as String;
  String? get version => _d['version'] as String?;
  String? get releaseDate => _d['release_date'] as String?;
  Map<String,Fact> get facts => _facts(_d['facts']);
  Fact get licenseId => Fact._(_map(_d['license_id']));
  Uri? get licenseUrl => _d['license_url']==null ? null : _url(_d['license_url'] as String);
  Fact get localExecution => Fact._(_map(_d['local_execution']));
  Fact get api => Fact._(_map(_d['api']));
  List<Benchmark> get benchmarks => _benchmarks(_d['benchmarks']);
}
