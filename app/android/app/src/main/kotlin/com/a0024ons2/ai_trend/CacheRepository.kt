package com.a0024ons2.ai_trend

import android.content.Context
import android.util.AtomicFile
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.InputStream
import java.net.URL
import java.time.Instant
import javax.net.ssl.HttpsURLConnection

/** All access is serialized in this process. Widgets will use this same repository. */
internal class CacheRepository(context: Context) {
    private val app = context.applicationContext
    private val validator = SnapshotValidator(app.assets.open("snapshot-v1.schema.json").use { it.readBytes() })
    private val dir = File(app.filesDir,"ai-trend-cache").apply { mkdirs() }
    private val atomic = AtomicFile(File(dir,"snapshot.json"))
    private val metadata = app.getSharedPreferences("ai-trend-cache-v1",Context.MODE_PRIVATE)

    companion object {
        private val lock = Any()
        private val diskLock = Any()
        private const val ENDPOINT = "https://a0024ons2.github.io/ai-trend/snapshot.json"
        private const val MANUAL_INTERVAL_MS = 15_000L
    }

    private fun bounded(input: InputStream): ByteArray {
        val out = ByteArrayOutputStream()
        val buf = ByteArray(8192)
        while (true) {
            val remaining = SNAPSHOT_MAX_BYTES + 1 - out.size()
            if (remaining <= 0) throw IllegalArgumentException("snapshot too large")
            val n = input.read(buf,0,minOf(buf.size,remaining))
            if (n < 0) break
            if (n == 0) continue
            out.write(buf,0,n)
            if (out.size() > SNAPSHOT_MAX_BYTES) throw IllegalArgumentException("snapshot too large")
        }
        return out.toByteArray()
    }

    private fun current(): ValidatedSnapshot? =
        try { atomic.openRead().use { validator.validate(bounded(it)) } }
        catch (_: Exception) { null }

    private fun response(state: String, value: ValidatedSnapshot?, reason: String? = null): Map<String,Any?> {
        val matching = value != null && metadata.getString("hash",null) == value.hash
        return mapOf(
            "state" to state, "reason" to reason, "bytes" to value?.bytes,
            "lastSuccessAt" to if (matching) metadata.getString("last_success",null) else null,
            "generatedAt" to value?.generatedAt?.toString()
        )
    }

    fun read(): Map<String,Any?> = synchronized(diskLock) {
        val old = current()
        val failed = metadata.getString("last_fetch_state", null) == "error"
        response(if (failed) "error" else if (old == null) "empty" else "cache", old,
            if (failed) "previous_fetch_failed" else null)
    }

    private fun safeHeader(value: String?): String? =
        value?.takeIf { it.length in 1..512 && it.all { c -> c.code in 32..126 } }

    private fun success(current: ValidatedSnapshot,etag: String?,modified: String?) {
        metadata.edit().putString("hash",current.hash)
            .putString("etag",safeHeader(etag)).putString("modified",safeHeader(modified))
            .putString("last_success",Instant.now().toString()).apply()
    }

    private fun replace(bytes: ByteArray) {
        val out = atomic.startWrite()
        try {
            out.write(bytes)
            atomic.finishWrite(out)
        } catch (e: Exception) {
            atomic.failWrite(out)
            throw e
        }
    }

    /** All GETs share one writer lock. Disk reads do not wait for the network. */
    fun refresh(automatic: Boolean = false): Map<String,Any?> = synchronized(lock) {
        val old = synchronized(diskLock) { current() }
        val nowMs = System.currentTimeMillis()
        val manual = metadata.getLong("last_manual_attempt", 0L)
        if (automatic) {
            val stored = metadata.getString("auto_attempts", "").orEmpty()
            val attempts = if (stored.isEmpty()) emptyList() else
                stored.split(',').map { it.toLongOrNull()
                    ?: return@synchronized response("throttled", old, "auto_counter_invalid") }
            val lastSuccess = try {
                metadata.getString("last_success", null)?.let { Instant.parse(it).toEpochMilli() } ?: 0L
            } catch (_: Exception) { return@synchronized response("throttled",old,"auto_counter_invalid") }
            val reserved = AutoRefreshPolicy.reserve(nowMs, attempts, manual, lastSuccess)
                ?: return@synchronized response("throttled", old, "auto_limit")
            // Persist the attempt before HTTP so failures and process death consume the budget.
            if (!metadata.edit().putString("auto_attempts", reserved.joinToString(",")).commit()) {
                return@synchronized response("throttled", old, "auto_counter_storage")
            }
        } else {
            if (manual > 0 && nowMs >= manual && nowMs - manual < MANUAL_INTERVAL_MS) {
                return@synchronized response("throttled",old,"manual_interval")
            }
            metadata.edit().putLong("last_manual_attempt",nowMs).apply()
        }
        val answer = fetch(old)
        synchronized(diskLock) {
            metadata.edit().putString("last_fetch_state", answer["state"] as? String).apply()
        }
        answer
    }

    private fun fetch(old: ValidatedSnapshot?): Map<String,Any?> {
        var conn: HttpsURLConnection? = null
        try {
            val connection = URL(ENDPOINT).openConnection() as HttpsURLConnection
            conn = connection
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 10_000
            connection.readTimeout = 15_000
            connection.useCaches = false
            connection.requestMethod = "GET"
            connection.setRequestProperty("Accept","application/json")
            connection.setRequestProperty("Accept-Encoding","identity")
            connection.setRequestProperty("Cache-Control","no-cache")
            var etag: String? = null
            var modified: String? = null
            if (old != null && metadata.getString("hash",null) == old.hash) {
                etag = safeHeader(metadata.getString("etag",null))
                modified = safeHeader(metadata.getString("modified",null))
                etag?.let { connection.setRequestProperty("If-None-Match",it) }
                modified?.let { connection.setRequestProperty("If-Modified-Since",it) }
            }
            val code = connection.responseCode
            if (code == 304) {
                if (old == null || (etag == null && modified == null)) {
                    return response("error",old,"unexpected_304")
                }
                synchronized(diskLock) {
                    success(old,connection.getHeaderField("ETag") ?: etag,connection.getHeaderField("Last-Modified") ?: modified)
                }
                return response("unchanged",old)
            }
            if (code != 200) return response("error",old,"http_$code")
            val contentType = connection.contentType.orEmpty().substringBefore(';').trim().lowercase()
            val encoding = connection.contentEncoding
            if (contentType != "application/json" || (encoding != null && !encoding.equals("identity",true))) {
                return response("error",old,"content_type_or_encoding")
            }
            if (connection.contentLengthLong > SNAPSHOT_MAX_BYTES) {
                return response("error",old,"size_limit")
            }
            val incoming = try {
                validator.validate(connection.inputStream.use(::bounded))
            } catch (_: Exception) {
                return response("error",old,"invalid_snapshot_or_read_failure")
            }
            if (old != null) {
                if (incoming.generatedAt < old.generatedAt) return response("error",old,"generation_rollback")
                if (incoming.generatedAt == old.generatedAt) {
                    if (!incoming.bytes.contentEquals(old.bytes)) return response("error",old,"same_generation_mismatch")
                    synchronized(diskLock) {
                        success(old,connection.getHeaderField("ETag"),connection.getHeaderField("Last-Modified"))
                    }
                    return response("unchanged",old)
                }
                if (incoming.windowEnd <= old.windowEnd) return response("error",old,"window_rollback")
            }
            return synchronized(diskLock) {
                replace(incoming.bytes)
                val saved = current()
                if (saved == null || !saved.bytes.contentEquals(incoming.bytes)) {
                    response("error",old,"storage_verification")
                } else {
                    success(saved,connection.getHeaderField("ETag"),connection.getHeaderField("Last-Modified"))
                    response("downloaded",saved)
                }
            }
        } catch (_: Exception) {
            return response("error",old,"network_or_storage")
        } finally {
            conn?.disconnect()
        }
    }
}
