package com.wickedbostonevents.app.data

import com.wickedbostonevents.app.config.AppConfig
import java.net.URI
import java.util.Locale

sealed class FeedUrlValidationResult {
    data class Valid(val normalizedUrl: String) : FeedUrlValidationResult()
    data class Invalid(val reason: String) : FeedUrlValidationResult()
}

object UrlValidator {

    /**
     * Pages on allowed hosts stay inside the in-app WebView.
     * All other URLs open in the phone's external browser.
     */
    fun isAllowedInAppUrl(
        rawUrl: String?,
        allowedHosts: Set<String> = AppConfig.ALLOWED_HOSTS,
    ): Boolean {
        if (rawUrl.isNullOrBlank()) return false
        val uri = parseUri(rawUrl.trim()) ?: return false
        val scheme = uri.scheme?.lowercase(Locale.US) ?: return false
        if (scheme != "https" && scheme != "http") return false
        if (!uri.rawUserInfo.isNullOrEmpty()) return false
        val host = uri.host?.lowercase(Locale.US) ?: return false
        return host in allowedHosts.map { it.lowercase(Locale.US) }
    }

    /**
     * Custom widget feed URLs must use https and be hosted on an allowed host.
     */
    fun validateCustomFeedUrl(
        rawUrl: String?,
        allowedHosts: Set<String> = AppConfig.ALLOWED_HOSTS,
    ): FeedUrlValidationResult {
        val trimmed = rawUrl?.trim().orEmpty()
        if (trimmed.isEmpty()) {
            return FeedUrlValidationResult.Invalid("Enter a feed URL.")
        }
        val uri = parseUri(trimmed)
            ?: return FeedUrlValidationResult.Invalid("That doesn't look like a valid URL.")

        val scheme = uri.scheme?.lowercase(Locale.US)
        if (scheme != "https") {
            return FeedUrlValidationResult.Invalid("Only https:// addresses are allowed.")
        }
        if (!uri.rawUserInfo.isNullOrEmpty()) {
            return FeedUrlValidationResult.Invalid("URLs with embedded credentials are not allowed.")
        }
        val host = uri.host?.lowercase(Locale.US)
            ?: return FeedUrlValidationResult.Invalid("The URL is missing a host name.")

        val normalizedAllowed = allowedHosts.map { it.lowercase(Locale.US) }.toSet()
        if (host !in normalizedAllowed) {
            return FeedUrlValidationResult.Invalid(
                "Only wickedbostonevents.com or www.wickedbostonevents.com feeds are allowed."
            )
        }
        return FeedUrlValidationResult.Valid(trimmed)
    }

    fun isSafeExternalHttpUrl(rawUrl: String?): Boolean {
        if (rawUrl.isNullOrBlank()) return false
        val uri = parseUri(rawUrl.trim()) ?: return false
        val scheme = uri.scheme?.lowercase(Locale.US) ?: return false
        return (scheme == "https" || scheme == "http") && !uri.host.isNullOrBlank()
    }

    private fun parseUri(raw: String): URI? = try {
        val uri = URI(raw)
        if (uri.isAbsolute) uri else null
    } catch (_: Exception) {
        null
    }
}
