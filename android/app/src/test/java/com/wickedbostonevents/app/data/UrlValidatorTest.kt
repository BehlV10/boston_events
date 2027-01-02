package com.wickedbostonevents.app.data

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class UrlValidatorTest {

    @Test
    fun acceptsValidHttpsCustomFeedUrlsOnAllowedHosts() {
        val r1 = UrlValidator.validateCustomFeedUrl("https://www.wickedbostonevents.com/feed.xml")
        assertTrue(r1 is FeedUrlValidationResult.Valid)

        val r2 = UrlValidator.validateCustomFeedUrl("https://wickedbostonevents.com/my-feed.xml?id=123")
        assertTrue(r2 is FeedUrlValidationResult.Valid)

        val r3 = UrlValidator.validateCustomFeedUrl("  HTTPS://WWW.WICKEDBOSTONEVENTS.COM/custom.xml  ")
        assertTrue(r3 is FeedUrlValidationResult.Valid)
    }

    @Test
    fun rejectsNonHttpsAndDisallowedHostsForCustomFeed() {
        val badUrls = listOf(
            "",
            "   ",
            "http://www.wickedbostonevents.com/feed.xml",
            "https://example.com/feed.xml",
            "https://wickedbostonevents.com.evil.com/feed.xml",
            "https://evilwickedbostonevents.com/feed.xml",
            "https://sub.wickedbostonevents.com/feed.xml",
            "https://wickedbostonevents.com@evil.com/feed.xml",
            "javascript:alert(1)",
            "file:///etc/passwd",
            "not a url at all",
        )
        for (url in badUrls) {
            val result = UrlValidator.validateCustomFeedUrl(url)
            assertTrue("Expected invalid for: $url", result is FeedUrlValidationResult.Invalid)
        }
    }

    @Test
    fun separatesInAppLinksFromExternalLinks() {
        assertTrue(UrlValidator.isAllowedInAppUrl("https://www.wickedbostonevents.com/feed/"))
        assertTrue(UrlValidator.isAllowedInAppUrl("https://wickedbostonevents.com/comedy/"))
        assertTrue(UrlValidator.isAllowedInAppUrl("https://WWW.WICKEDBOSTONEVENTS.COM/today/"))

        assertFalse(UrlValidator.isAllowedInAppUrl("https://ra.co/events/2599817"))
        assertFalse(UrlValidator.isAllowedInAppUrl("https://www.ticketmaster.com/event/123"))
        assertFalse(UrlValidator.isAllowedInAppUrl("https://wickedbostonevents.com.evil.com/"))
        assertFalse(UrlValidator.isAllowedInAppUrl("https://wickedbostonevents.com@evil.com/"))
        assertFalse(UrlValidator.isAllowedInAppUrl("mailto:test@example.com"))
        assertFalse(UrlValidator.isAllowedInAppUrl(null))
    }
}
