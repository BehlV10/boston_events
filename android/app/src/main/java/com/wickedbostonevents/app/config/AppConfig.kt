package com.wickedbostonevents.app.config

import java.time.ZoneId

/**
 * Central branding and site configuration.
 * Edit this single file to adapt the app for another city (e.g., NYC).
 */
object AppConfig {
    const val APP_NAME = "Wicked Boston Events"
    const val SITE_ORIGIN = "https://www.wickedbostonevents.com"
    const val MY_FEED_URL = "https://www.wickedbostonevents.com/feed/"
    const val DEFAULT_FEED_URL = "https://www.wickedbostonevents.com/feed.xml"

    val ALLOWED_HOSTS: Set<String> = setOf(
        "wickedbostonevents.com",
        "www.wickedbostonevents.com",
    )

    const val DEFAULT_WIDGET_TITLE = "Coming up in Boston"
    const val CUSTOM_WIDGET_TITLE = "My Feed"

    val EVENT_ZONE_ID: ZoneId = ZoneId.of("America/New_York")
    const val PAST_EVENT_CUTOFF_HOURS: Long = 3L
    const val WIDGET_REFRESH_INTERVAL_HOURS: Long = 1L
    const val USER_AGENT_SUFFIX = "WickedBostonEventsAndroid/1.0"

    object Colors {
        // Light palette
        const val LIGHT_BACKGROUND = 0xFFF8F9FC.toInt()
        const val LIGHT_SURFACE = 0xFFFFFFFF.toInt()
        const val LIGHT_SURFACE_VARIANT = 0xFFEEF1F7.toInt()
        const val LIGHT_ON_BACKGROUND = 0xFF0C0E14.toInt()
        const val LIGHT_ON_SURFACE = 0xFF141824.toInt()
        const val LIGHT_MUTED_TEXT = 0xFF5A6275.toInt()
        const val LIGHT_ACCENT = 0xFFD9383A.toInt()
        const val LIGHT_ON_ACCENT = 0xFFFFFFFF.toInt()
        const val LIGHT_DIVIDER = 0xFFE2E6F0.toInt()
        const val LIGHT_ERROR = 0xFFB3261E.toInt()
        const val LIGHT_ERROR_CONTAINER = 0xFFFCE8E6.toInt()

        // Dark palette (aligned with site.webmanifest #0c0e14)
        const val DARK_BACKGROUND = 0xFF0C0E14.toInt()
        const val DARK_SURFACE = 0xFF151923.toInt()
        const val DARK_SURFACE_VARIANT = 0xFF1F2534.toInt()
        const val DARK_ON_BACKGROUND = 0xFFF3F5FA.toInt()
        const val DARK_ON_SURFACE = 0xFFE8ECF5.toInt()
        const val DARK_MUTED_TEXT = 0xFFA2ABBF.toInt()
        const val DARK_ACCENT = 0xFFFF5A5F.toInt()
        const val DARK_ON_ACCENT = 0xFF0C0E14.toInt()
        const val DARK_DIVIDER = 0xFF262D3D.toInt()
        const val DARK_ERROR = 0xFFF2B8B5.toInt()
        const val DARK_ERROR_CONTAINER = 0xFF4A1D1B.toInt()
    }
}
