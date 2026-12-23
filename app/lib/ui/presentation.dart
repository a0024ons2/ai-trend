import '../data/snapshot.dart';

String jstDateTime(DateTime? value) {
  if (value == null) return '未取得';
  final t = value.toUtc().add(const Duration(hours: 9));
  String two(int n) => n.toString().padLeft(2, '0');
  return '${t.year}/${two(t.month)}/${two(t.day)} ${two(t.hour)}:${two(t.minute)}';
}

const categoryNames = {
  'gpt': 'GPT',
  'claude': 'Claude',
  'gemini': 'Gemini',
  'copilot': 'Copilot',
  'llm_oss': 'その他LLM・OSS',
};

String factState(String status) => switch (status) {
  'verified' => '確認済み',
  'needs_review' => '要確認',
  'stale' => '前回確認値',
  'not_applicable' => '対象外',
  _ => '未確認',
};

String factValue(Fact? fact) {
  if (fact == null) return '未確認';
  final value = fact.value;
  if (value == null) return factState(fact.status);
  if (value is bool) return value ? '対応' : '非対応';
  return value.toString();
}

