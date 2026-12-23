package com.a0024ons2.ai_trend

import android.util.JsonReader
import android.util.JsonToken
import java.io.StringReader
import java.net.URI
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction
import java.security.MessageDigest
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset

internal const val SNAPSHOT_MAX_BYTES = 500_000
private typealias Obj = Map<String, Any?>
private fun bad(reason: String): Nothing = throw IllegalArgumentException("Snapshot v1: $reason")
private fun checkV(condition: Boolean, reason: String) { if (!condition) bad(reason) }
@Suppress("UNCHECKED_CAST")
private fun obj(v: Any?): Obj = v as? Obj ?: bad("object")
private fun arr(v: Any?): List<Any?> = v as? List<*> ?: bad("array")
private fun str(v: Any?): String = v as? String ?: bad("string")
private fun strings(v: Any?): List<String> = arr(v).map(::str)
internal fun sha256(bytes: ByteArray): String =
    MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }

private val numberPattern = Regex("-?(?:0|[1-9][0-9]*)(?:\\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
private fun strictJson(bytes: ByteArray): Obj {
    checkV(bytes.isNotEmpty() && bytes.size <= SNAPSHOT_MAX_BYTES, "byte bounds")
    val text = Charsets.UTF_8.newDecoder()
        .onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT)
        .decode(ByteBuffer.wrap(bytes)).toString()
    JsonReader(StringReader(text)).use { reader ->
        reader.isLenient = false
        fun read(depth: Int): Any? {
            checkV(depth <= 64, "nesting depth")
            return when (reader.peek()) {
                JsonToken.BEGIN_OBJECT -> {
                    val result = linkedMapOf<String, Any?>()
                    reader.beginObject()
                    while (reader.hasNext()) {
                        val key = reader.nextName()
                        checkV(!result.containsKey(key), "duplicate JSON key")
                        result[key] = read(depth + 1)
                    }
                    reader.endObject()
                    result
                }
                JsonToken.BEGIN_ARRAY -> {
                    val result = mutableListOf<Any?>()
                    reader.beginArray()
                    while (reader.hasNext()) result.add(read(depth + 1))
                    reader.endArray()
                    result
                }
                JsonToken.STRING -> reader.nextString()
                JsonToken.BOOLEAN -> reader.nextBoolean()
                JsonToken.NULL -> { reader.nextNull(); null }
                JsonToken.NUMBER -> {
                    val raw = reader.nextString()
                    checkV(numberPattern.matches(raw), "number syntax")
                    if (!raw.contains('.') && !raw.contains('e', true)) {
                        raw.toLongOrNull() ?: (raw.toDoubleOrNull()?.takeIf { it.isFinite() } ?: bad("number"))
                    } else raw.toDoubleOrNull()?.takeIf { it.isFinite() } ?: bad("number")
                }
                else -> bad("JSON token")
            }
        }
        val result = obj(read(0))
        checkV(reader.peek() == JsonToken.END_DOCUMENT, "trailing JSON")
        return result
    }
}

internal data class ValidatedSnapshot(
    val bytes: ByteArray, val generatedAt: Instant, val windowEnd: Instant, val hash: String
)

/** Schema plus semantic validation, matching the Python and Dart v1 contract. */
internal class SnapshotValidator(schemaBytes: ByteArray) {
    private val schema = strictJson(schemaBytes)
    private val definitions = obj(schema["\$defs"])
    private val categories = listOf("gpt","claude","gemini","copilot","llm_oss")
    private val services = setOf("chatgpt","claude","gemini","microsoft_copilot","github_copilot")
    private val idPattern = Regex("[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}")
    private val timePattern = Regex("[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
    private fun bound(s: Obj, key: String, default: Int) = (s[key] as? Number)?.toInt() ?: default
    private fun shape(v: Any?, s: Obj) {
        if (s.containsKey("\$ref")) {
            shape(v, obj(definitions[str(s["\$ref"]).substringAfterLast('/')]))
            return
        }
        if (s.containsKey("anyOf")) {
            for (branch in arr(s["anyOf"])) {
                try { shape(v, obj(branch)); return } catch (_: IllegalArgumentException) {}
            }
            bad("anyOf")
        }
        if (s.containsKey("const")) checkV(v == s["const"], "constant")
        if (s.containsKey("enum")) checkV(v in arr(s["enum"]), "enum")
        val type = s["type"]
        if (type != null) {
            val types = if (type is List<*>) type else listOf(type)
            checkV(types.any {
                when (it) {
                    "object" -> v is Map<*, *>
                    "array" -> v is List<*>
                    "string" -> v is String
                    "number" -> v is Number && v.toDouble().isFinite()
                    "boolean" -> v is Boolean
                    "null" -> v == null
                    else -> false
                }
            }, "type")
        }
        if (v is String) {
            val count = v.codePointCount(0, v.length)
            checkV(count in bound(s,"minLength",0)..bound(s,"maxLength",Int.MAX_VALUE), "string bounds")
            val p = s["pattern"] as? String
            if (p != null) checkV(Regex(p).containsMatchIn(v), "pattern")
            var i = 0
            while (i < v.length) {
                val c = v[i++]
                checkV(c.code >= 32 && c.code != 127, "control character")
                if (Character.isHighSurrogate(c)) {
                    checkV(i < v.length && Character.isLowSurrogate(v[i]), "unpaired surrogate")
                    i++
                } else checkV(!Character.isLowSurrogate(c), "unpaired surrogate")
            }
        }
        if (v is List<*>) {
            checkV(v.size <= bound(s,"maxItems",Int.MAX_VALUE), "array bounds")
            if (s["items"] != null) v.forEach { shape(it, obj(s["items"])) }
        }
        if (v is Map<*,*>) {
            val m = obj(v)
            checkV(m.size <= bound(s,"maxProperties",Int.MAX_VALUE), "object bounds")
            val props = obj(s["properties"] ?: emptyMap<String,Any?>())
            checkV(m.keys.containsAll(strings(s["required"] ?: emptyList<String>())), "required keys")
            for ((key, value) in m) {
                when {
                    props.containsKey(key) -> shape(value, obj(props[key]))
                    s["additionalProperties"] == false -> bad("unexpected key")
                    s["additionalProperties"] is Map<*,*> -> shape(value, obj(s["additionalProperties"]))
                }
            }
        }
    }
    private fun time(v: Any?): Instant {
        val raw = str(v)
        checkV(timePattern.matches(raw) && !raw.startsWith("0000"), "timestamp")
        val t = try { Instant.parse(raw) } catch (_: Exception) { bad("timestamp") }
        checkV(t.toString() == raw, "timestamp")
        return t
    }
    private fun day(v: Any?, limit: Instant) {
        if (v == null) return
        val raw = str(v)
        val date = try { LocalDate.parse(raw) } catch (_: Exception) { bad("date") }
        checkV(date.year >= 1 && date.toString() == raw && date <= limit.atOffset(ZoneOffset.UTC).toLocalDate(), "date")
    }
    private fun url(v: Any?): String {
        val raw = str(v)
        val u = try { URI(raw) } catch (_: Exception) { bad("URL") }
        val host = u.host?.lowercase() ?: bad("URL host")
        checkV(u.scheme == "https" && u.rawUserInfo == null && u.rawFragment == null &&
            (u.port == -1 || u.port == 443) && !raw.any { it.isWhitespace() || it == '\\' } &&
            host.contains('.') && !host.endsWith('.') && !Regex("[0-9.]+").matches(host) &&
            !host.contains(':') && listOf(".local",".internal",".localhost").none { host.endsWith(it) }, "HTTPS URL")
        return raw
    }
    private fun refs(ids: List<String>, sources: Obj) =
        checkV(ids.toSet().size == ids.size && ids.all { sources.containsKey(it) }, "source reference")
    private fun fact(f: Obj, sources: Obj, generated: Instant) {
        val ids = strings(f["source_ids"])
        refs(ids,sources)
        val at = f["checked_at"]?.let(::time)
        checkV(at == null || at <= generated, "fact future")
        when (f["status"]) {
            "unknown","not_applicable" -> checkV(f["value"] == null, "unknown value")
            "stale","verified" -> checkV(f["value"] != null && ids.isNotEmpty() && at != null, "fact evidence")
        }
        if (f["status"] == "verified") checkV(ids.all { obj(sources[it])["status"] == "ok" }, "verified source unavailable")
    }
    private fun benchmarks(rows: Any?, sources: Obj, generated: Instant) {
        for (v in arr(rows)) {
            val b = obj(v); val f = obj(b["value"])
            fact(f,sources,generated)
            day(b["measurement_date"],generated); day(b["publication_date"],generated)
            if (f["status"] == "verified")
                checkV(listOf("version","measurement_date","evaluation_conditions","data_license","attribution").all { b[it] != null }, "benchmark conditions")
            checkV(f["value"] == null || f["value"] is Number, "benchmark number")
        }
    }
    fun validate(bytes: ByteArray, now: Instant = Instant.now()): ValidatedSnapshot {
        val s = strictJson(bytes)
        shape(s,schema)
        checkV(s["status"] != "failed", "failed generation")
        val generated = time(s["generated_at"]); val window = time(s["window_end"])
        checkV(window <= generated && generated <= now, "generation chronology")
        val sources = obj(s["sources"]); val articles = obj(s["articles"])
        for ((key,v) in sources) {
            checkV(idPattern.matches(key),"source ID")
            val x = obj(v); url(x["url"])
            val checked = time(x["checked_at"]); val last = x["last_success_at"]?.let(::time)
            checkV(checked <= generated && (last == null || last <= checked), "source chronology")
            checkV(x["status"] != "ok" || last != null, "source success")
        }
        if (s["status"] == "ok") checkV(sources.values.all { obj(it)["status"] == "ok" }, "overall status")
        checkV(articles.size <= 40, "article retention bound")
        fun inWindow(a: Obj, hours: Long): Boolean {
            val t = time(a["published_at"])
            return t > window.minusSeconds(hours * 3600) && t <= window
        }
        for ((key,v) in articles) {
            val a = obj(v); val ids = strings(a["source_ids"]); refs(ids,sources)
            val raw = url(a["url"])
            checkV(ids.isNotEmpty() && a["id"] == key && key == "a_" + sha256(raw.toByteArray(Charsets.UTF_8)).take(24), "article identity")
            checkV(inWindow(a,168), "article window")
            checkV(ids.all { obj(sources[it])["kind"] == "news" && obj(sources[it])["category"] == a["category"] }, "article source category")
        }
        val ranked = articles.values.map(::obj).sortedWith(compareByDescending<Obj> { it["importance"] == "high" }
            .thenByDescending { str(it["published_at"]) }.thenByDescending { str(it["id"]) })
        val daily = ranked.filter { inWindow(it,24) }; val weekly = ranked.filter { inWindow(it,168) }
        checkV(strings(s["daily_ids"]) == daily.take(10).map { str(it["id"]) }, "daily selection")
        checkV(strings(s["weekly_ids"]) == weekly.take(5).map { str(it["id"]) }, "weekly selection")
        for (c in categories) {
            val w = obj(obj(s["widget"])[c]); val rep = daily.firstOrNull { it["category"] == c }?.get("id")
            checkV(w["article_id"] == rep, "widget selection")
            if (w["status"] == "ok" || w["status"] == "no_update") {
                val srcs = sources.values.map(::obj).filter { it["kind"] == "news" && it["category"] == c }
                checkV(srcs.isNotEmpty() && srcs.all { it["status"] == "ok" }, "widget completeness")
                checkV(w["status"] == if (rep == null) "no_update" else "ok", "widget status")
            } else if (w["status"] == "unconfirmed") checkV(rep == null, "widget status")
        }
        val comps = arr(s["comparison"]).map(::obj)
        checkV(comps.size == services.size && comps.map { str(it["service_id"]) }.toSet() == services, "service coverage")
        for (c in comps) {
            obj(c["facts"]).values.forEach { fact(obj(it),sources,generated) }
            val plans = arr(c["plans"]).map(::obj)
            checkV(plans.map { it["plan_id"] }.toSet().size == plans.size, "duplicate plan")
            for (p in plans) {
                val f = obj(p["amount"]); fact(f,sources,generated)
                val amount = f["value"]
                checkV(amount == null || (amount is Number && amount.toDouble() >= 0), "price")
                if (f["status"] == "verified") checkV(p["region"] != null && p["currency"] != null && p["billing_cycle"] != "unknown", "price conditions")
            }
            benchmarks(c["benchmarks"],sources,generated)
        }
        val models = arr(s["llm_oss"]).map(::obj)
        checkV(models.map { it["model_id"] }.toSet().size == models.size, "duplicate model")
        for (m in models) {
            obj(m["facts"]).values.forEach { fact(obj(it),sources,generated) }
            listOf("license_id","local_execution","api").forEach { fact(obj(m[it]),sources,generated) }
            day(m["release_date"],generated); m["license_url"]?.let(::url)
            benchmarks(m["benchmarks"],sources,generated)
        }
        return ValidatedSnapshot(bytes.copyOf(), generated, window, sha256(bytes))
    }
}
