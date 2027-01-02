package com.wickedbostonevents.app

import android.app.Application
import com.wickedbostonevents.app.worker.FeedWorkScheduler

class WickedBostonApp : Application() {
    override fun onCreate() {
        super.onCreate()
        FeedWorkScheduler.scheduleHourlyRefresh(this)
    }
}
