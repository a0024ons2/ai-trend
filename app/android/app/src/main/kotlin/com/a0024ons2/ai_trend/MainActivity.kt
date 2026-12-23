package com.a0024ons2.ai_trend

import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.Executors

class MainActivity : FlutterActivity() {
    companion object {
        private val executor = Executors.newSingleThreadExecutor()
        private const val CHANNEL = "com.a0024ons2.ai_trend/cache"
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        val appContext = applicationContext
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger,CHANNEL)
            .setMethodCallHandler { call,result ->
                if (call.method != "read" && call.method != "refresh") {
                    result.notImplemented()
                } else {
                    executor.execute {
                        try {
                            val repo = CacheRepository(appContext)
                            val answer = if (call.method == "read") repo.read() else repo.refresh()
                            runOnUiThread { result.success(answer) }
                        } catch (_: Exception) {
                            runOnUiThread { result.error("cache_error","Cache initialization failed",null) }
                        }
                    }
                }
            }
    }
}
