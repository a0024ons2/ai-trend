import 'package:flutter/services.dart';

const externalLinkChannel = MethodChannel('com.a0024ons2.ai_trend/external');

bool isSafeExternalLink(Uri uri) {
  final host = uri.host.toLowerCase();
  return uri.toString().length <= 4096 &&
      uri.scheme == 'https' &&
      uri.port == 443 &&
      !uri.authority.contains('@') &&
      !uri.hasFragment &&
      !RegExp(r'\s|\\').hasMatch(uri.toString()) &&
      RegExp(r'^[a-z0-9-]+(?:\.[a-z0-9-]+)+$').hasMatch(host) &&
      RegExp(r'\.[a-z][a-z0-9-]*$').hasMatch(host) &&
      !['.local', '.internal', '.localhost', '.lan', '.home', '.onion'].any(host.endsWith);
}

Future<bool> openExternalLink(Uri uri) async {
  if (!isSafeExternalLink(uri)) return false;
  try {
    return await externalLinkChannel.invokeMethod<bool>(
      'open', {'url': uri.toString()},
    ) ?? false;
  } catch (_) {
    return false;
  }
}
