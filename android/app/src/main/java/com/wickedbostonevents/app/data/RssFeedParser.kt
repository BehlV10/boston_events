package com.wickedbostonevents.app.data

import com.wickedbostonevents.app.config.AppConfig
import org.xmlpull.v1.XmlPullParser
import org.xmlpull.v1.XmlPullParserFactory
import java.io.StringReader
import java.time.Instant

object RssFeedParser {

    /**
     * Parses an RSS 2.0 XML string into upcoming [EventItem]s, ordered soonest first.
     * Never uses <pubDate>; extracts event time strictly from trailing "(ISO-8601)" in <title>.
     * Never throws on malformed XML — returns [Result.failure] instead.
     */
    fun parse(
        xml: String,
        now: Instant = Instant.now(),
        cutoffHours: Long = AppConfig.PAST_EVENT_CUTOFF_HOURS,
    ): Result<List<EventItem>> {
        if (xml.isBlank()) {
            return Result.failure(IllegalArgumentException("Feed response was empty."))
        }

        return try {
            val factory = XmlPullParserFactory.newInstance().apply {
                isNamespaceAware = false
            }
            val parser = factory.newPullParser()
            parser.setInput(StringReader(xml))

            var sawRssOrChannel = false
            var insideItem = false
            var currentTag: String? = null
            var rawTitle: StringBuilder? = null
            var rawLink: StringBuilder? = null
            var rawGuid: StringBuilder? = null
            val parsedItems = mutableListOf<EventItem>()
            var itemIndex = 0

            var eventType = parser.eventType
            while (eventType != XmlPullParser.END_DOCUMENT) {
                when (eventType) {
                    XmlPullParser.START_TAG -> {
                        val name = parser.name?.lowercase()
                        if (name == "rss" || name == "channel") {
                            sawRssOrChannel = true
                        } else if (name == "item") {
                            insideItem = true
                            rawTitle = StringBuilder()
                            rawLink = StringBuilder()
                            rawGuid = StringBuilder()
                        } else if (insideItem) {
                            currentTag = name
                        }
                    }

                    XmlPullParser.TEXT, XmlPullParser.CDSECT -> {
                        if (insideItem) {
                            val text = parser.text ?: ""
                            when (currentTag) {
                                "title" -> rawTitle?.append(text)
                                "link" -> rawLink?.append(text)
                                "guid" -> rawGuid?.append(text)
                            }
                        }
                    }

                    XmlPullParser.END_TAG -> {
                        val name = parser.name?.lowercase()
                        if (name == "item" && insideItem) {
                            val titleText = rawTitle?.toString()?.trim().orEmpty()
                            val linkText = rawLink?.toString()?.trim().orEmpty()
                            val guidText = rawGuid?.toString()?.trim().orEmpty()
                            if (titleText.isNotEmpty()) {
                                val parsed = EventTimeFormatter.extractTitleAndStart(titleText)
                                if (EventTimeFormatter.isUpcoming(parsed.startInstant, now, cutoffHours)) {
                                    val id = guidText.ifEmpty {
                                        "${itemIndex}_${parsed.cleanTitle}_${parsed.startInstant?.toEpochMilli() ?: "notime"}"
                                    }
                                    parsedItems.add(
                                        EventItem(
                                            id = id,
                                            title = parsed.cleanTitle,
                                            link = linkText,
                                            startEpochMillis = parsed.startInstant?.toEpochMilli(),
                                        )
                                    )
                                }
                            }
                            itemIndex++
                            insideItem = false
                            currentTag = null
                            rawTitle = null
                            rawLink = null
                            rawGuid = null
                        } else if (insideItem && name == currentTag) {
                            currentTag = null
                        }
                    }
                }
                eventType = parser.next()
            }

            if (!sawRssOrChannel) {
                return Result.failure(IllegalArgumentException("Response is not a valid RSS 2.0 feed."))
            }

            // Keep soonest first; items without a timestamp go after dated items in original order.
            val sorted = parsedItems.sortedBy { it.startEpochMillis ?: Long.MAX_VALUE }
            Result.success(sorted)
        } catch (e: Exception) {
            Result.failure(IllegalArgumentException("Could not parse RSS feed: ${e.message ?: "malformed XML"}", e))
        }
    }
}
