package com.wickedbostonevents.app.widget

import android.appwidget.AppWidgetManager
import android.content.Context
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import com.wickedbostonevents.app.data.FeedRepository
import com.wickedbostonevents.app.worker.FeedWorkScheduler

class EventsWidgetReceiver : GlanceAppWidgetReceiver() {

    override val glanceAppWidget: GlanceAppWidget = EventsWidget()

    override fun onEnabled(context: Context) {
        super.onEnabled(context)
        FeedWorkScheduler.scheduleHourlyRefresh(context)
        val repo = FeedRepository(context)
        if (repo.getState().events.isEmpty()) {
            repo.setLoading(true)
            FeedWorkScheduler.triggerImmediateRefresh(context)
        }
    }

    override fun onUpdate(
        context: Context,
        appWidgetManager: AppWidgetManager,
        appWidgetIds: IntArray,
    ) {
        super.onUpdate(context, appWidgetManager, appWidgetIds)
        FeedWorkScheduler.scheduleHourlyRefresh(context)
        val repo = FeedRepository(context)
        if (repo.getState().events.isEmpty()) {
            FeedWorkScheduler.triggerImmediateRefresh(context)
        }
    }
}
