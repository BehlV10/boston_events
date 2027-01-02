package com.wickedbostonevents.app.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant

class EventTimeFormatterTest {

    // Sat, Dec 26, 2026 at 12:00 PM EST (UTC-5) = 2026-12-26T17:00:00Z
    private val saturdayNoonEst = Instant.parse("2026-12-26T17:00:00Z")

    @Test
    fun formatsUtcMidnightCrossingAsTonightInBostonTime() {
        // 2026-12-27T00:00:00+00:00 is Sat Dec 26 at 7:00 PM EST in Boston.
        val start = Instant.parse("2026-12-27T00:00:00Z")
        assertEquals("Tonight 7 PM", EventTimeFormatter.formatEventTime(start, now = saturdayNoonEst))
    }

    @Test
    fun formatsHalfHourTimesWithMinutes() {
        // 2026-12-26T23:30:00+00:00 is Sat Dec 26 at 6:30 PM EST.
        val start = Instant.parse("2026-12-26T23:30:00Z")
        assertEquals("Tonight 6:30 PM", EventTimeFormatter.formatEventTime(start, now = saturdayNoonEst))
    }

    @Test
    fun formatsDaytimeTodayEventAsToday() {
        // 2026-12-26T19:00:00Z is Sat Dec 26 at 2:00 PM EST.
        val start = Instant.parse("2026-12-26T19:00:00Z")
        assertEquals("Today 2 PM", EventTimeFormatter.formatEventTime(start, now = saturdayNoonEst))
    }

    @Test
    fun formatsTomorrowAndUpcomingWeekday() {
        // Sun Dec 27, 2026 at 8:00 PM EST = 2026-12-28T01:00:00Z
        val tomorrow = Instant.parse("2026-12-28T01:00:00Z")
        assertEquals("Tomorrow 8 PM", EventTimeFormatter.formatEventTime(tomorrow, now = saturdayNoonEst))

        // Tue Dec 29, 2026 at 9:00 PM EST = 2026-12-30T02:00:00Z
        val tuesday = Instant.parse("2026-12-30T02:00:00Z")
        assertEquals("Tue 9 PM", EventTimeFormatter.formatEventTime(tuesday, now = saturdayNoonEst))
    }

    @Test
    fun handlesDaylightSavingTimeEdt() {
        // Sat Jul 4, 2026 at 12:00 PM EDT (UTC-4) = 2026-07-04T16:00:00Z
        val summerNow = Instant.parse("2026-07-04T16:00:00Z")
        // 2026-07-05T00:00:00Z is Sat Jul 4 at 8:00 PM EDT (UTC-4)
        val summerEvent = Instant.parse("2026-07-05T00:00:00Z")
        assertEquals("Tonight 8 PM", EventTimeFormatter.formatEventTime(summerEvent, now = summerNow))
    }

    @Test
    fun extractsAndStripsBracketedTimestamp() {
        val parsed = EventTimeFormatter.extractTitleAndStart(
            "Boogie Wonderland at Spy Bar (2026-12-27T00:00:00+00:00)"
        )
        assertEquals("Boogie Wonderland at Spy Bar", parsed.cleanTitle)
        assertEquals(Instant.parse("2026-12-27T00:00:00Z"), parsed.startInstant)

        val noTime = EventTimeFormatter.extractTitleAndStart("Jazz Night (21+)")
        assertEquals("Jazz Night (21+)", noTime.cleanTitle)
        assertNull(noTime.startInstant)
    }

    @Test
    fun showsOnlyTheDayWhenTheTimeIsNotKnown() {
        // Midnight in Boston is 05:00Z in winter and 04:00Z in summer.
        assertEquals("Today", EventTimeFormatter.formatEventTime(Instant.parse("2026-12-26T05:00:00Z"), now = saturdayNoonEst))
        assertEquals("Tomorrow", EventTimeFormatter.formatEventTime(Instant.parse("2026-12-27T05:00:00Z"), now = saturdayNoonEst))
        assertEquals("Jan 7", EventTimeFormatter.formatEventTime(Instant.parse("2027-01-07T05:00:00Z"), now = saturdayNoonEst))
        val summerNow = Instant.parse("2026-07-04T16:00:00Z")
        assertEquals("Today", EventTimeFormatter.formatEventTime(Instant.parse("2026-07-04T04:00:00Z"), now = summerNow))
    }

    @Test
    fun keepsAnEventWithNoKnownTimeAllDay() {
        assertTrue(EventTimeFormatter.isUpcoming(Instant.parse("2026-12-26T05:00:00Z"), now = saturdayNoonEst))
        assertFalse(EventTimeFormatter.isUpcoming(Instant.parse("2026-12-25T05:00:00Z"), now = saturdayNoonEst))
    }

    @Test
    fun enforcesThreeHourPastCutoff() {
        val exactCutoff = saturdayNoonEst.minusSeconds(3 * 3600)
        val justExpired = saturdayNoonEst.minusSeconds(3 * 3600 + 1)

        assertTrue(EventTimeFormatter.isUpcoming(exactCutoff, now = saturdayNoonEst))
        assertFalse(EventTimeFormatter.isUpcoming(justExpired, now = saturdayNoonEst))
        assertTrue(EventTimeFormatter.isUpcoming(null, now = saturdayNoonEst))
    }
}
