package com.wickedbostonevents.app.data

import android.content.Context
import android.content.SharedPreferences
import com.wickedbostonevents.app.config.AppConfig
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant

data class FeedState(
    val activeFeedUrl: String,
    val customFeedUrl: String?,
    val widgetTitle: String,
    val events: List<EventItem>,
    val lastUpdatedEpochMillis: Long?,
    val lastError: String?,
    val isLoading: Boolean,
) {
    val isCustomFeed: Boolean get() = !customFeedUrl.isNullOrBlank()
}

class FeedRepository(context: Context) {

    private val prefs: SharedPreferences = context.applicationContext
        .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    fun getState(now: Instant = Instant.now()): FeedState {
        val customUrl = prefs.getString(KEY_CUSTOM_FEED_URL, null)?.takeIf { it.isNotBlank() }
        val activeUrl = customUrl ?: AppConfig.DEFAULT_FEED_URL
        val widgetTitle = if (customUrl != null) {
            AppConfig.CUSTOM_WIDGET_TITLE
        } else {
            AppConfig.DEFAULT_WIDGET_TITLE
        }

        val rawJson = prefs.getString(KEY_CACHED_EVENTS_JSON, null)
        val cachedEvents = decodeEvents(rawJson).filter { event ->
            val start = event.startEpochMillis?.let { Instant.ofEpochMilli(it) }
            EventTimeFormatter.isUpcoming(start, now)
        }

        val lastUpdated = if (prefs.contains(KEY_LAST_UPDATED_MS)) {
            prefs.getLong(KEY_LAST_UPDATED_MS, 0L).takeIf { it > 0L }
        } else {
            null
        }

        return FeedState(
            activeFeedUrl = activeUrl,
            customFeedUrl = customUrl,
            widgetTitle = widgetTitle,
            events = cachedEvents,
            lastUpdatedEpochMillis = lastUpdated,
            lastError = prefs.getString(KEY_LAST_ERROR, null),
            isLoading = prefs.getBoolean(KEY_IS_LOADING, false),
        )
    }

    fun setLoading(loading: Boolean) {
        prefs.edit().putBoolean(KEY_IS_LOADING, loading).apply()
    }

    /**
     * Fetches the currently configured feed.
     * On success, replaces cached events and clears lastError.
     * On failure, preserves the last good cached events and stores lastError.
     */
    suspend fun refreshActiveFeed(now: Instant = Instant.now()): Result<List<EventItem>> {
        val url = getState(now).activeFeedUrl
        setLoading(true)
        val result = FeedFetcher.fetchAndParse(url, now = now)
        result.fold(
            onSuccess = { events ->
                prefs.edit()
                    .putString(KEY_CACHED_EVENTS_JSON, encodeEvents(events))
                    .putLong(KEY_LAST_UPDATED_MS, now.toEpochMilli())
                    .remove(KEY_LAST_ERROR)
                    .putBoolean(KEY_IS_LOADING, false)
                    .apply()
            },
            onFailure = { error ->
                // Keep KEY_CACHED_EVENTS_JSON intact so the widget is never blank on failure.
                prefs.edit()
                    .putString(KEY_LAST_ERROR, error.message ?: "Failed to refresh feed.")
                    .putBoolean(KEY_IS_LOADING, false)
                    .apply()
            }
        )
        return result
    }

    suspend fun testFeedUrl(rawUrl: String, now: Instant = Instant.now()): Result<List<EventItem>> {
        return when (val validation = UrlValidator.validateCustomFeedUrl(rawUrl)) {
            is FeedUrlValidationResult.Invalid -> Result.failure(IllegalArgumentException(validation.reason))
            is FeedUrlValidationResult.Valid -> FeedFetcher.fetchAndParse(validation.normalizedUrl, now = now)
        }
    }

    fun saveCustomFeedUrl(rawUrl: String): FeedUrlValidationResult {
        val validation = UrlValidator.validateCustomFeedUrl(rawUrl)
        if (validation is FeedUrlValidationResult.Valid) {
            prefs.edit()
                .putString(KEY_CUSTOM_FEED_URL, validation.normalizedUrl)
                .remove(KEY_LAST_ERROR)
                .apply()
        }
        return validation
    }

    fun resetToDefaultFeed() {
        prefs.edit()
            .remove(KEY_CUSTOM_FEED_URL)
            .remove(KEY_LAST_ERROR)
            .apply()
    }

    private fun encodeEvents(events: List<EventItem>): String {
        val arr = JSONArray()
        for (item in events) {
            val obj = JSONObject()
            obj.put("id", item.id)
            obj.put("title", item.title)
            obj.put("link", item.link)
            if (item.startEpochMillis != null) {
                obj.put("startEpochMillis", item.startEpochMillis)
            }
            arr.put(obj)
        }
        return arr.toString()
    }

    private fun decodeEvents(raw: String?): List<EventItem> {
        if (raw.isNullOrBlank()) return emptyList()
        return try {
            val arr = JSONArray(raw)
            buildList(arr.length()) {
                for (i in 0 until arr.length()) {
                    val obj = arr.optJSONObject(i) ?: continue
                    val title = obj.optString("title", "").trim()
                    if (title.isEmpty()) continue
                    val startMs = if (obj.has("startEpochMillis") && !obj.isNull("startEpochMillis")) {
                        obj.optLong("startEpochMillis")
                    } else {
                        null
                    }
                    add(
                        EventItem(
                            id = obj.optString("id", "$i"),
                            title = title,
                            link = obj.optString("link", ""),
                            startEpochMillis = startMs,
                        )
                    )
                }
            }
        } catch (_: Exception) {
            emptyList()
        }
    }

    companion object {
        private const val PREFS_NAME = "wicked_boston_events_feed"
        private const val KEY_CUSTOM_FEED_URL = "custom_feed_url"
        private const val KEY_CACHED_EVENTS_JSON = "cached_events_json"
        private const val KEY_LAST_UPDATED_MS = "last_updated_ms"
        private const val KEY_LAST_ERROR = "last_error"
        private const val KEY_IS_LOADING = "is_loading"
    }
}
