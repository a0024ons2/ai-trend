package com.a0024ons2.ai_trend

import android.content.Context
import android.util.Log
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequest
import androidx.work.PeriodicWorkRequest
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit

/** Runs without a Flutter engine, in the normal application process. */
class AutoUpdateWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    override fun doWork(): Result {
        val app = applicationContext
        try {
            val answer = CacheRepository(app).refresh(automatic = true)
            Log.i("AITrendSync", "automatic: ${answer["state"]}")
            // Render before WorkManager marks the job complete.
            WidgetRenderer.renderNow(app)
            if (answer["state"] != "throttled") AutoUpdateScheduler.onCacheChanged?.invoke()
        } catch (_: Exception) {
            Log.w("AITrendSync", "automatic processing unavailable")
        }
        // No immediate retries; the next trigger still has to pass the shared attempt limit.
        return Result.success()
    }
}

internal object AutoUpdateScheduler {
    @Volatile var onCacheChanged: (() -> Unit)? = null
    private val constraints = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

    fun schedule(context: Context) {
        try {
            val work = WorkManager.getInstance(context.applicationContext)
            val periodic = PeriodicWorkRequest.Builder(AutoUpdateWorker::class.java, 6, TimeUnit.HOURS)
                .setConstraints(constraints)
                .setInitialDelay(6, TimeUnit.HOURS)
                .build()
            work.enqueueUniquePeriodicWork("ai-trend-periodic-v1", ExistingPeriodicWorkPolicy.KEEP, periodic)
            val initial = OneTimeWorkRequest.Builder(AutoUpdateWorker::class.java)
                .setConstraints(constraints).build()
            work.enqueueUniqueWork("ai-trend-start-v1", ExistingWorkPolicy.KEEP, initial)
        } catch (_: Exception) {
            Log.w("AITrendSync", "schedule unavailable")
        }
    }
}
