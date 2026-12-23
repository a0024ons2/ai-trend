package com.a0024ons2.ai_trend

import android.content.Intent
import android.net.Uri
import java.net.URI
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.Executors

class MainActivity : FlutterActivity() {
    companion object {
        private val executor = Executors.newSingleThreadExecutor()
        private const val CHANNEL = "com.a0024ons2.ai_trend/cache"
    }

    private var pendingWidgetRoute: String? = null
    private var widgetRouteChannel: MethodChannel? = null
    private var cacheChannel: MethodChannel? = null
    private val cacheListener: () -> Unit = {
        runOnUiThread { cacheChannel?.invokeMethod("cacheChanged", null) }
    }

    override fun onResume() {
        super.onResume()
        AutoUpdateScheduler.onCacheChanged = cacheListener
        AutoUpdateScheduler.schedule(applicationContext)
    }

    override fun onPause() {
        if (AutoUpdateScheduler.onCacheChanged === cacheListener) AutoUpdateScheduler.onCacheChanged = null
        super.onPause()
    }

    private fun consumeWidgetIntent(incoming: Intent?) {
        val target = incoming?.getStringExtra(WIDGET_ROUTE_EXTRA)
        incoming?.removeExtra(WIDGET_ROUTE_EXTRA)
        if (target in WIDGET_ROUTES) pendingWidgetRoute = target
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        consumeWidgetIntent(intent)
        if (pendingWidgetRoute != null) widgetRouteChannel?.invokeMethod("routeAvailable", null)
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        val appContext = applicationContext
        consumeWidgetIntent(intent)
        widgetRouteChannel = MethodChannel(flutterEngine.dartExecutor.binaryMessenger,
            "com.a0024ons2.ai_trend/widget-route")
        widgetRouteChannel?.setMethodCallHandler { call, result ->
            if (call.method == "takeRoute") {
                val target = pendingWidgetRoute
                pendingWidgetRoute = null
                result.success(target)
            } else {
                result.notImplemented()
            }
        }
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "com.a0024ons2.ai_trend/settings")
            .setMethodCallHandler { call, result ->
                try {
                    val prefs = appContext.getSharedPreferences("ai_trend_settings", MODE_PRIVATE)
                    when (call.method) {
                        "read" -> {
                            val saved = prefs.getString("theme", "system")
                            val theme = if (saved in listOf("system", "light", "dark")) saved else "system"
                            @Suppress("DEPRECATION")
                            val info = appContext.packageManager.getPackageInfo(appContext.packageName, 0)
                            val version = "${info.versionName ?: "unknown"} (${info.longVersionCode})"
                            result.success(mapOf("theme" to theme, "version" to version))
                        }
                        "setTheme" -> {
                            val theme = call.argument<String>("theme")
                            if (theme !in listOf("system", "light", "dark")) {
                                result.success(false)
                            } else {
                                result.success(prefs.edit().putString("theme", theme).commit())
                            }
                        }
                        else -> result.notImplemented()
                    }
                } catch (_: Exception) {
                    result.error("settings_error", "Settings access failed", null)
                }
            }
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "com.a0024ons2.ai_trend/external")
            .setMethodCallHandler { call, result ->
                if (call.method != "open") {
                    result.notImplemented()
                } else {
                    val raw = call.argument<String>("url")
                    result.success(openExternal(raw))
                }
            }
        cacheChannel = MethodChannel(flutterEngine.dartExecutor.binaryMessenger,CHANNEL)
        cacheChannel?.setMethodCallHandler { call,result ->
                if (call.method != "read" && call.method != "refresh") {
                    result.notImplemented()
                } else {
                    executor.execute {
                        try {
                            val repo = CacheRepository(appContext)
                            val answer = if (call.method == "read") repo.read() else repo.refresh()
                            WidgetRenderer.enqueue(appContext)
                            runOnUiThread { result.success(answer) }
                        } catch (_: Exception) {
                            runOnUiThread { result.error("cache_error","Cache initialization failed",null) }
                        }
                    }
                }
            }
    }

    private fun openExternal(raw: String?): Boolean {
        if (raw == null || raw.length > 4096) return false
        return try {
            val uri = URI(raw)
            val host = uri.host?.lowercase() ?: return false
            if (uri.scheme != "https" || uri.rawUserInfo != null ||
                (uri.port != -1 && uri.port != 443) || uri.rawFragment != null ||
                !Regex("^[a-z0-9-]+(\\.[a-z0-9-]+)+$").matches(host) ||
                !Regex("\\.[a-z][a-z0-9-]*$").containsMatchIn(host) ||
                listOf(".local", ".internal", ".localhost", ".lan", ".home", ".onion").any { host.endsWith(it) }
            ) return false
            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(raw))
                .addCategory(Intent.CATEGORY_BROWSABLE)
            startActivity(intent)
            true
        } catch (_: Exception) {
            false
        }
    }
}
