package com.wickedbostonevents.app.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant

class RssFeedParserTest {

    // 2026-12-26 15:00 EST = 2026-12-26T20:00:00Z
    private val fixedNow = Instant.parse("2026-12-26T20:00:00Z")

    @Test
    fun parsesRealFormatRssWithSpecialCharsAndIgnoresPubDate() {
        val xml = """
            <?xml version="1.0" encoding="UTF-8"?>
            <rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
              <channel>
                <title>Wicked Boston Events · Live Feed</title>
                <item>
                  <title>Boogie Wonderland at Spy Bar (2026-12-27T00:00:00+00:00)</title>
                  <link>https://ra.co/events/2599817</link>
                  <guid isPermaLink="false">id-1</guid>
                  <pubDate>Sat, 26 Dec 2026 05:56:03 +0000</pubDate>
                </item>
                <item>
                  <title>Sirens: A Sirens Christmas: Miranda Rae, Blxss &amp; More at Lou&#x27;s Harvard Square (2026-12-27T01:30:00+00:00)</title>
                  <link>https://ra.co/events/2609037</link>
                  <guid isPermaLink="false">id-2</guid>
                  <pubDate>Sat, 26 Dec 2026 05:56:03 +0000</pubDate>
                </item>
                <item>
                  <title>Costa at Mémoire Boston (2026-12-27T03:00:00+00:00)</title>
                  <link>https://www.facebook.com/events/1650332855988701/</link>
                  <guid isPermaLink="false">id-3</guid>
                  <pubDate>Sat, 26 Dec 2026 05:56:03 +0000</pubDate>
                </item>
              </channel>
            </rss>
        """.trimIndent()

        val result = RssFeedParser.parse(xml, now = fixedNow)
        assertTrue(result.isSuccess)
        val items = result.getOrThrow()
        assertEquals(3, items.size)

        assertEquals("Boogie Wonderland at Spy Bar", items[0].title)
        assertEquals("https://ra.co/events/2599817", items[0].link)
        assertEquals(Instant.parse("2026-12-27T00:00:00Z").toEpochMilli(), items[0].startEpochMillis)

        assertEquals(
            "Sirens: A Sirens Christmas: Miranda Rae, Blxss & More at Lou's Harvard Square",
            items[1].title,
        )
        assertEquals("Costa at Mémoire Boston", items[2].title)
    }

    @Test
    fun keepsTitleAsIsWhenNoBracketedTimestamp() {
        val xml = """
            <?xml version="1.0" encoding="UTF-8"?>
            <rss version="2.0">
              <channel>
                <item>
                  <title>All Weekend Art Market (South End)</title>
                  <link>https://www.wickedbostonevents.com/art/</link>
                  <pubDate>Sat, 26 Dec 2026 05:56:03 +0000</pubDate>
                </item>
              </channel>
            </rss>
        """.trimIndent()

        val result = RssFeedParser.parse(xml, now = fixedNow)
        assertTrue(result.isSuccess)
        val items = result.getOrThrow()
        assertEquals(1, items.size)
        assertEquals("All Weekend Art Market (South End)", items[0].title)
        assertNull(items[0].startEpochMillis)
    }

    @Test
    fun hidesEventsStartedMoreThanThreeHoursAgo() {
        val xml = """
            <?xml version="1.0" encoding="UTF-8"?>
            <rss version="2.0">
              <channel>
                <item>
                  <title>Too Old Event (2026-12-26T16:59:00+00:00)</title>
                  <link>https://example.com/old</link>
                </item>
                <item>
                  <title>Still Going Event (2026-12-26T17:01:00+00:00)</title>
                  <link>https://example.com/current</link>
                </item>
                <item>
                  <title>Future Event (2026-12-27T00:00:00+00:00)</title>
                  <link>https://example.com/future</link>
                </item>
              </channel>
            </rss>
        """.trimIndent()

        val result = RssFeedParser.parse(xml, now = fixedNow)
        assertTrue(result.isSuccess)
        val items = result.getOrThrow()
        assertEquals(2, items.size)
        assertEquals("Still Going Event", items[0].title)
        assertEquals("Future Event", items[1].title)
    }

    @Test
    fun handlesBrokenXmlAndNonRssGracefully() {
        val brokenXml = "<rss version=\"2.0\"><channel><item><title>Unclosed &broken;"
        assertTrue(RssFeedParser.parse(brokenXml, now = fixedNow).isFailure)

        val empty = "   "
        assertTrue(RssFeedParser.parse(empty, now = fixedNow).isFailure)

        val htmlErrorPage = "<html><body><h1>404 Not Found</h1></body></html>"
        assertTrue(RssFeedParser.parse(htmlErrorPage, now = fixedNow).isFailure)
    }

    @Test
    fun handlesCdataTitlesWithSpecialCharacters() {
        val xml = """
            <?xml version="1.0" encoding="UTF-8"?>
            <rss version="2.0">
              <channel>
                <item>
                  <title><![CDATA[Jazz & Blues <Live> "Late Night" (2026-12-27T02:00:00Z)]]></title>
                  <link>https://example.com/jazz</link>
                </item>
              </channel>
            </rss>
        """.trimIndent()

        val result = RssFeedParser.parse(xml, now = fixedNow)
        assertTrue(result.isSuccess)
        val items = result.getOrThrow()
        assertEquals(1, items.size)
        assertEquals("""Jazz & Blues <Live> "Late Night"""", items[0].title)
    }
}
