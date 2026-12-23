import 'package:flutter/services.dart';

const settingsChannel = MethodChannel('com.a0024ons2.ai_trend/settings');
const themeModes = ['system', 'light', 'dark'];

class AppSettings {
  const AppSettings({this.theme = 'system', this.version});
  final String theme;
  final String? version;
}

class SettingsClient {
  const SettingsClient({this.channel = settingsChannel});
  final MethodChannel channel;

  Future<AppSettings> read() async {
    try {
      final data = await channel.invokeMapMethod<String, dynamic>('read');
      final theme = data?['theme'];
      final version = data?['version'];
      return AppSettings(
        theme: themeModes.contains(theme) ? theme as String : 'system',
        version: version is String && version.isNotEmpty ? version : null,
      );
    } catch (_) {
      return const AppSettings();
    }
  }

  Future<bool> setTheme(String theme) async {
    if (!themeModes.contains(theme)) return false;
    try {
      return await channel.invokeMethod<bool>('setTheme', {'theme': theme}) ?? false;
    } catch (_) {
      return false;
    }
  }
}
