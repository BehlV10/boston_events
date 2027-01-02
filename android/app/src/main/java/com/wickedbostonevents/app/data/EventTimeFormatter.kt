package com.wickedbostonevents.app.data

import com.wickedbostonevents.app.config.AppConfig
import java.time.Instant
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale

data class ParsedTitle(
    val cleanTitle: String,
    val startInstant: Instant?,
)

object EventTimeFormatter {

    // Matches a trailing ISO-8601 UTC/offset timestamp in parentheses, e.g.:
    // "Boogie Wonderland at Spy Bar (2026-12-27T00:00:00+00:00)"
    private val TRAILING_TIMESTAMP_REGEX = Regex(
        """\s*\((\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2}))\)\s*$"""
    )

    private val HOUR_ONLY_FORMATTER = DateTimeFormatter.ofPattern("h a", Locale.US)
    private val HOUR_MINUTE_FORMATTER = DateTimeFormatter.ofPattern("h:mm a", Locale.US)
    private val DAY_OF_WEEK_FORMATTER = DateTimeFormatter.ofPattern("EEE", Locale.US)
    private val MONTH_DAY_FORMATTER = DateTimeFormatter.ofPattern("MMM d", Locale.US)
    private val LAST_UPDATED_FORMATTER = DateTimeFormatter.ofPattern("MMM d, h:mm a z", Locale.US)

    /**
     * Extracts and removes the trailing bracketed ISO-8601 timestamp from an RSS item title.
     * If no valid timestamp is present, returns the original trimmed title and a null instant.
     */
    fun extractTitleAndStart(rawTitle: String): ParsedTitle {
        val trimmed = rawTitle.trim()
        val match = TRAILING_TIMESTAMP_REGEX.find(trimmed) ?: return ParsedTitle(trimmed, null)
        val rawTimestamp = match.groupValues[1]
        val instant = parseIsoInstant(rawTimestamp) ?: return ParsedTitle(trimmed, null)
        val cleanTitle = trimmed.substring(0, match.range.first).trim().ifEmpty { trimmed }
        return ParsedTitle(cleanTitle = cleanTitle, startInstant = instant)
    }

    /**
     * The site writes an event whose time isn't known as midnight, Boston time.
     */
    fun hasKnownTime(startInstant: Instant, zoneId: ZoneId = AppConfig.EVENT_ZONE_ID): Boolean =
        startInstant.atZone(zoneId).toLocalTime() != LocalTime.MIDNIGHT

    /**
     * Returns true if the event should still be shown (either has no start time,
     * or started at most [cutoffHours] hours ago). One with only a date is shown all that day.
     */
    fun isUpcoming(
        startInstant: Instant?,
        now: Instant = Instant.now(),
        cutoffHours: Long = AppConfig.PAST_EVENT_CUTOFF_HOURS,
        zoneId: ZoneId = AppConfig.EVENT_ZONE_ID,
    ): Boolean {
        if (startInstant == null) return true
        if (!hasKnownTime(startInstant, zoneId)) {
            return !startInstant.atZone(zoneId).toLocalDate().isBefore(now.atZone(zoneId).toLocalDate())
        }
        val cutoff = now.minus(cutoffHours, ChronoUnit.HOURS)
        return !startInstant.isBefore(cutoff)
    }

    /**
     * Formats an event instant in Boston time (America/New_York):
     * - Today >= 5 PM: "Tonight 7 PM" (or "Tonight 6:30 PM")
     * - Today < 5 PM: "Today 2 PM"
     * - Tomorrow: "Tomorrow 8 PM"
     * - Within 6 days: "Sat 9 PM"
     * - Further out (or past day within cutoff): "Jan 5 7 PM" / "Fri 11 PM"
     * - Time not known: the day alone, "Today" / "Sat" / "Jan 5"
     */
    fun formatEventTime(
        startInstant: Instant,
        now: Instant = Instant.now(),
        zoneId: ZoneId = AppConfig.EVENT_ZONE_ID,
    ): String {
        val eventZdt = startInstant.atZone(zoneId)
        val nowZdt = now.atZone(zoneId)
        val dayDiff = ChronoUnit.DAYS.between(nowZdt.toLocalDate(), eventZdt.toLocalDate())

        val dayPart = when {
            dayDiff == 0L -> if (eventZdt.hour >= 17) "Tonight" else "Today"
            dayDiff == 1L -> "Tomorrow"
            dayDiff in 2L..6L -> eventZdt.format(DAY_OF_WEEK_FORMATTER)
            dayDiff == -1L -> eventZdt.format(DAY_OF_WEEK_FORMATTER)
            else -> eventZdt.format(MONTH_DAY_FORMATTER)
        }
        return if (hasKnownTime(startInstant, zoneId)) "$dayPart ${formatTimePart(eventZdt)}" else dayPart
    }

    fun formatLastUpdated(
        epochMillis: Long,
        zoneId: ZoneId = AppConfig.EVENT_ZONE_ID,
    ): String {
        return Instant.ofEpochMilli(epochMillis)
            .atZone(zoneId)
            .format(LAST_UPDATED_FORMATTER)
    }

    private fun formatTimePart(zdt: ZonedDateTime): String {
        return if (zdt.minute == 0) {
            zdt.format(HOUR_ONLY_FORMATTER)
        } else {
            zdt.format(HOUR_MINUTE_FORMATTER)
        }
    }

    private fun parseIsoInstant(raw: String): Instant? {
        return try {
            OffsetDateTime.parse(raw).toInstant()
        } catch (_: Exception) {
            try {
                Instant.parse(raw)
            } catch (_: Exception) {
                null
            }
        }
    }
}
