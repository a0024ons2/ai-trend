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

