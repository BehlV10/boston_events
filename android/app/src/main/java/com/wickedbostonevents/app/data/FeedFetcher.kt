package com.wickedbostonevents.app.data

import com.wickedbostonevents.app.config.AppConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL
import java.nio.charset.StandardCharsets
import java.time.Instant

object FeedFetcher {

    private const val CONNECT_TIMEOUT_MS = 10_000
    private const val READ_TIMEOUT_MS = 15_000

    suspend fun fetchAndParse(
        feedUrl: String,
        now: Instant = Instant.now(),
    ): Result<List<EventItem>> = withContext(Dispatchers.IO) {
        when (val validation = UrlValidator.validateCustomFeedUrl(feedUrl)) {
            is FeedUrlValidationResult.Invalid -> {
                return@withContext Result.failure(IllegalArgumentException(validation.reason))
            }
            is FeedUrlValidationResult.Valid -> Unit
        }

        var connection: HttpURLConnection? = null
        try {
            val url = URL(feedUrl)
            connection = (url.openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = CONNECT_TIMEOUT_MS
                readTimeout = READ_TIMEOUT_MS
                instanceFollowRedirects = false
                setRequestProperty("Accept", "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.1")
                setRequestProperty("User-Agent", AppConfig.USER_AGENT_SUFFIX)
            }

            val status = connection.responseCode
            if (status in 300..399) {
                val location = connection.getHeaderField("Location")
                if (location != null && UrlValidator.validateCustomFeedUrl(location) is FeedUrlValidationResult.Valid) {
                    connection.disconnect()
                    return@withContext fetchAndParse(location, now)
                }
                return@withContext Result.failure(IllegalStateException("Feed redirected to a disallowed address."))
            }

            if (status != HttpURLConnection.HTTP_OK) {
                return@withContext Result.failure(IllegalStateException("Server returned HTTP $status."))
            }

            val body = BufferedReader(
                InputStreamReader(connection.inputStream, StandardCharsets.UTF_8)
            ).use { it.readText() }

            RssFeedParser.parse(body, now = now)
        } catch (e: Exception) {
            Result.failure(
                IllegalStateException(
                    "Couldn't load feed: ${e.message ?: e.javaClass.simpleName}",
                    e,
                )
            )
        } finally {
            connection?.disconnect()
        }
    }
}
