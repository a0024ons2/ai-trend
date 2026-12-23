package com.a0024ons2.ai_trend

/** Rolling 24-hour network-attempt reservation; includes failed requests. */
internal object AutoRefreshPolicy {
    const val MIN_GAP_MS = 30L * 60 * 1000
    const val WINDOW_MS = 24L * 60 * 60 * 1000
    const val MAX_ATTEMPTS = 4

    // Null means do not attempt a network request.
    fun reserve(now: Long, attempts: List<Long>, lastManual: Long, lastSuccess: Long): List<Long>? {
        if (now <= 0 || attempts.any { it <= 0 || it > now } ||
            lastManual > now || lastSuccess > now) return null
        val recent = attempts.filter { now - it < WINDOW_MS }
        if (recent.size >= MAX_ATTEMPTS) return null
        val last = maxOf(recent.maxOrNull() ?: 0L, lastManual, lastSuccess)
        if (last > 0 && now - last < MIN_GAP_MS) return null
        return recent + now
    }
}
