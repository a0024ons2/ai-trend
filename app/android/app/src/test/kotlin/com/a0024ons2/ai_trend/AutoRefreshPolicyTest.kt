package com.a0024ons2.ai_trend

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AutoRefreshPolicyTest {
    private val day = AutoRefreshPolicy.WINDOW_MS
    private val gap = AutoRefreshPolicy.MIN_GAP_MS
    private val now = 10 * day

    @Test fun firstAttemptReserved() {
        assertEquals(listOf(now), AutoRefreshPolicy.reserve(now, emptyList(), 0L, 0L))
    }
    @Test fun recentManualSuccessOrAttemptSkip() {
        assertNull(AutoRefreshPolicy.reserve(now, emptyList(), now - 1000, 0L))
        assertNull(AutoRefreshPolicy.reserve(now, emptyList(), 0L, now - 1000))
        assertNull(AutoRefreshPolicy.reserve(now, listOf(now - 1000), 0L, 0L))
    }
    @Test fun fourAttemptsLimitIncludesFailures() {
        val previous = listOf(now - 4 * gap, now - 3 * gap, now - 2 * gap, now - gap)
        assertNull(AutoRefreshPolicy.reserve(now, previous, 0L, 0L))
    }
    @Test fun oldAttemptExpiresAtRollingBoundary() {
        val previous = listOf(now - day, now - 3 * gap, now - 2 * gap, now - gap)
        assertEquals(previous.drop(1) + now, AutoRefreshPolicy.reserve(now, previous, 0L, 0L))
    }
    @Test fun clockRollbackFailsClosed() {
        assertNull(AutoRefreshPolicy.reserve(now, listOf(now + 1000), 0L, 0L))
        assertNull(AutoRefreshPolicy.reserve(now, emptyList(), now + 1000, 0L))
        assertNull(AutoRefreshPolicy.reserve(now, emptyList(), 0L, now + 1000))
    }
}
