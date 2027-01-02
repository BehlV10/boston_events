package com.wickedbostonevents.app.worker

import android.content.Context
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import com.wickedbostonevents.app.config.AppConfig
import java.util.concurrent.TimeUnit

object FeedWorkScheduler {

    private const val PERIODIC_WORK_NAME = "wicked_boston_events_hourly_refresh"
    private const val IMMEDIATE_WORK_NAME = "wicked_boston_events_manual_refresh"

    fun scheduleHourlyRefresh(context: Context) {
        val constraints = Constraints.Builder()
            .setRequiredNetworkType(NetworkType.CONNECTED)
            .build()

        val request = PeriodicWorkRequestBuilder<FeedRefreshWorker>(
            AppConfig.WIDGET_REFRESH_INTERVAL_HOURS,
            TimeUnit.HOURS,
        )
            .setConstraints(constraints)
            .build()

        WorkManager.getInstance(context.applicationContext)
            .enqueueUniquePeriodicWork(
                PERIODIC_WORK_NAME,
                ExistingPeriodicWorkPolicy.KEEP,
                request,
            )
    }

    fun triggerImmediateRefresh(context: Context) {
        val request = OneTimeWorkRequestBuilder<FeedRefreshWorker>().build()
        WorkManager.getInstance(context.applicationContext)
            .enqueueUniqueWork(
                IMMEDIATE_WORK_NAME,
                ExistingWorkPolicy.REPLACE,
                request,
            )
    }
}
