package com.a0024ons2.ai_trend

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.util.TypedValue
import android.widget.RemoteViews
import org.json.JSONObject
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.concurrent.Executors

internal const val WIDGET_ROUTE_EXTRA = "com.a0024ons2.ai_trend.WIDGET_ROUTE"
internal val WIDGET_ROUTES = setOf("news", "comparison", "oss")

class TrendWidget43 : TrendWidgetProvider()
class TrendWidget44 : TrendWidgetProvider()

abstract class TrendWidgetProvider : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        val pending = goAsync()
        WidgetRenderer.enqueue(context) { pending?.finish() }
    }

    override fun onAppWidgetOptionsChanged(
        context: Context, manager: AppWidgetManager, appWidgetId: Int, newOptions: Bundle
    ) {
        val pending = goAsync()
        WidgetRenderer.enqueue(context) { pending?.finish() }
    }
}

/** Cache-only render; no HTTP calls or AI requests from a widget broadcast. */
internal object WidgetRenderer {
    private val executor = Executors.newSingleThreadExecutor()
    private val formatter = DateTimeFormatter.ofPattern("MM/dd HH:mm").withZone(ZoneId.of("Asia/Tokyo"))
    private val categories = listOf("gpt", "claude", "gemini", "copilot", "llm_oss")
    private val rowIds = intArrayOf(R.id.widget_row_gpt, R.id.widget_row_claude,
        R.id.widget_row_gemini, R.id.widget_row_copilot, R.id.widget_row_llm_oss)
    private val newsIds = intArrayOf(R.id.widget_news_gpt, R.id.widget_news_claude,
        R.id.widget_news_gemini, R.id.widget_news_copilot, R.id.widget_news_llm_oss)
    private val labelIds = intArrayOf(R.id.widget_label_gpt, R.id.widget_label_claude,
        R.id.widget_label_gemini, R.id.widget_label_copilot, R.id.widget_label_llm_oss)

    fun enqueue(context: Context, refreshState: String? = null, done: (() -> Unit)? = null) {
        val app = context.applicationContext
        executor.execute {
            try {
                val prefs = app.getSharedPreferences("ai-trend-widget-state", Context.MODE_PRIVATE)
                when (refreshState) {
                    "error" -> prefs.edit().putBoolean("refresh_failed", true).apply()
                    "downloaded", "unchanged" -> prefs.edit().putBoolean("refresh_failed", false).apply()
                }
                val manager = AppWidgetManager.getInstance(app)
                val ids43 = manager.getAppWidgetIds(ComponentName(app, TrendWidget43::class.java))
                val ids44 = manager.getAppWidgetIds(ComponentName(app, TrendWidget44::class.java))
                if (ids43.isNotEmpty() || ids44.isNotEmpty()) {
                    val bytes = try { CacheRepository(app).read()["bytes"] as? ByteArray }
                        catch (_: Exception) { null }
                    val root = try { bytes?.let { JSONObject(it.toString(Charsets.UTF_8)) } }
                        catch (_: Exception) { null }
                    val failed = prefs.getBoolean("refresh_failed", false)
                    for ((ids, weekly) in listOf(ids43 to false, ids44 to true)) {
                        for (id in ids) {
                            try {
                                manager.updateAppWidget(id,
                                    render(app, manager.getAppWidgetOptions(id), root, failed, weekly))
                            } catch (_: Exception) { /* A removed or unsupported host must not crash the app. */ }
                        }
                    }
                }
            } catch (_: Exception) {
                // Rendering failure must not invalidate the shared cache.
            } finally {
                done?.invoke()
            }
        }
    }

    private fun route(context: Context, target: String): PendingIntent {
        require(target in WIDGET_ROUTES)
        val intent = Intent(context, MainActivity::class.java)
            .setAction("com.a0024ons2.ai_trend.OPEN_WIDGET_$target")
            .putExtra(WIDGET_ROUTE_EXTRA, target)
            .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        return PendingIntent.getActivity(context, listOf("news", "comparison", "oss").indexOf(target) + 4100,
            intent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    }

    private fun render(context: Context, options: Bundle, root: JSONObject?, failed: Boolean,
                       weekly: Boolean): RemoteViews {
        val view = RemoteViews(context.packageName,
            if (weekly) R.layout.ai_trend_widget_44 else R.layout.ai_trend_widget_43)
        val instant = try { root?.getString("generated_at")?.let(Instant::parse) }
            catch (_: Exception) { null }
        view.setTextViewText(R.id.widget_generation,
            if (instant == null) "データ未取得" else "生成 ${formatter.format(instant)} JST")
        val states = mutableListOf<String>()
        if (failed) states.add("更新失敗")
        if (root == null) states.add("アプリでデータ取得")
        else {
            if (root.optString("status") == "partial") states.add("一部未確認")
            if (instant != null && Instant.now().epochSecond - instant.epochSecond >= 36L * 3600L)
                states.add("更新遅れ")
        }
        view.setTextViewText(R.id.widget_status, states.joinToString(" / "))
        view.setViewVisibility(R.id.widget_status, if (states.isEmpty()) android.view.View.GONE else android.view.View.VISIBLE)

        val selections = root?.optJSONObject("widget")
        val articles = root?.optJSONObject("articles")
        for ((i, category) in categories.withIndex()) {
            val selection = selections?.optJSONObject(category)
            val article = selection?.optString("article_id")?.let { articles?.optJSONObject(it) }
            val status = selection?.optString("status")
            val text = if (article != null) {
                val title = article.optString("title_ja")
                val headline = if (title.startsWith("要約：")) article.optString("summary_ja") else title
                val importance = if (article.optString("importance") == "high") "高" else "中"
                val caution = if (status == "partial") "※" else ""
                "$caution[$importance] $headline"
            } else when (status) {
                "no_update" -> "重要な更新なし"
                "partial" -> "収集・処理不足"
                else -> "未確認"
            }
            view.setTextViewText(newsIds[i], text)
            view.setOnClickPendingIntent(rowIds[i], route(context, "news"))
        }
        view.setOnClickPendingIntent(R.id.widget_title, route(context, "news"))
        view.setOnClickPendingIntent(R.id.widget_nav_news, route(context, "news"))
        view.setOnClickPendingIntent(R.id.widget_nav_comparison, route(context, "comparison"))
        view.setOnClickPendingIntent(R.id.widget_nav_oss, route(context, "oss"))

        // Limit line count indirectly through host space; XML permits two daily lines.
        val height = options.getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_HEIGHT, if (weekly) 245 else 180)
        val width = options.getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_WIDTH, 250)
        val scale = context.resources.configuration.fontScale.coerceAtLeast(1f)
        val size = if (height < 205 || width < 250) 11f else 12f
        for (id in newsIds) view.setTextViewTextSize(id, TypedValue.COMPLEX_UNIT_SP, size)
        for (id in labelIds) view.setTextViewTextSize(id, TypedValue.COMPLEX_UNIT_SP, minOf(size, 12f))
        if (weekly) {
            val ids = intArrayOf(R.id.widget_weekly_1, R.id.widget_weekly_2, R.id.widget_weekly_3)
            val selected = root?.optJSONArray("weekly_ids")
            val count = selected?.length() ?: 0
            // Prefer preserving Daily rows on compact or large-font hosts.
            val room = when {
                height / scale >= 260 -> 3
                height / scale >= 225 -> 2
                else -> 1
            }
            val shown = minOf(count, room)
            view.setTextViewText(R.id.widget_weekly_heading,
                if (count > shown) "Weekly  重要ニュース ($shown/$count)" else "Weekly  重要ニュース")
            val weeklyIntent = route(context, "news")
            view.setOnClickPendingIntent(R.id.widget_weekly_heading, weeklyIntent)
            val names = mapOf("gpt" to "GPT", "claude" to "Claude", "gemini" to "Gemini",
                "copilot" to "Copilot", "llm_oss" to "LLM・OSS")
            for ((i, id) in ids.withIndex()) {
                val article = if (i < shown) selected?.optString(i)?.let { articles?.optJSONObject(it) } else null
                val text = if (article != null) {
                    val title = article.optString("title_ja")
                    val headline = if (title.startsWith("要約：")) article.optString("summary_ja") else title
                    val importance = if (article.optString("importance") == "high") "高" else "中"
                    val category = names[article.optString("category")] ?: ""
                    "[$importance] $category  $headline"
                } else if (root == null) "データ未取得"
                else if (root.optString("status") == "partial") "掲載なし・一部未確認"
                else "掲載対象なし"
                view.setTextViewText(id, text)
                view.setTextViewTextSize(id, TypedValue.COMPLEX_UNIT_SP, size)
                view.setOnClickPendingIntent(id, weeklyIntent)
                view.setViewVisibility(id, if (i < shown || (shown == 0 && i == 0))
                    android.view.View.VISIBLE else android.view.View.GONE)
            }
        }
        return view
    }
}
