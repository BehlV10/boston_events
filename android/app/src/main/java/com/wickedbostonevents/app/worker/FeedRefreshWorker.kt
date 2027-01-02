package com.wickedbostonevents.app.worker

import android.content.Context
import androidx.glance.appwidget.updateAll
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.wickedbostonevents.app.data.FeedRepository
import com.wickedbostonevents.app.widget.EventsWidget

class FeedRefreshWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val repository = FeedRepository(applicationContext)
        repository.refreshActiveFeed()
        EventsWidget().updateAll(applicationContext)
        // Return success so periodic work continues on schedule; errors are surfaced in state.
        return Result.success()
    }
}
