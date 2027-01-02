package com.wickedbostonevents.app.widget

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.glance.GlanceId
import androidx.glance.action.ActionParameters
import androidx.glance.appwidget.action.ActionCallback
import androidx.glance.appwidget.updateAll
import com.wickedbostonevents.app.config.AppConfig
import com.wickedbostonevents.app.data.FeedRepository
import com.wickedbostonevents.app.data.UrlValidator
import com.wickedbostonevents.app.ui.MainActivity

class RefreshWidgetAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters,
    ) {
        val repository = FeedRepository(context)
        repository.setLoading(true)
        EventsWidget().updateAll(context)
        repository.refreshActiveFeed()
        EventsWidget().updateAll(context)
    }
}

class OpenEventLinkAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters,
    ) {
        val url = parameters[KEY_EVENT_URL]?.trim().orEmpty()
        if (url.isEmpty()) {
            openMyFeed(context)
            return
        }

        if (UrlValidator.isAllowedInAppUrl(url)) {
            val intent = Intent(context, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
                putExtra(MainActivity.EXTRA_START_URL, url)
            }
            context.startActivity(intent)
        } else if (UrlValidator.isSafeExternalHttpUrl(url)) {
            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                flags = Intent.FLAG_ACTIVITY_NEW_TASK
            }
            try {
                context.startActivity(intent)
            } catch (_: Exception) {
                openMyFeed(context)
            }
        } else {
            openMyFeed(context)
        }
    }

    private fun openMyFeed(context: Context) {
        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(MainActivity.EXTRA_START_URL, AppConfig.MY_FEED_URL)
        }
        context.startActivity(intent)
    }

    companion object {
        val KEY_EVENT_URL = ActionParameters.Key<String>("event_url")
    }
}

class OpenMyFeedAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters,
    ) {
        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(MainActivity.EXTRA_START_URL, AppConfig.MY_FEED_URL)
        }
        context.startActivity(intent)
    }
}
