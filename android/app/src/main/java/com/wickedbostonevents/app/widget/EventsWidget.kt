package com.wickedbostonevents.app.widget

import android.content.Context
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.action.actionParametersOf
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.action.actionRunCallback
import androidx.glance.appwidget.cornerRadius
import androidx.glance.appwidget.lazy.LazyColumn
import androidx.glance.appwidget.lazy.items
import androidx.glance.appwidget.provideContent
import androidx.glance.background
import androidx.glance.color.ColorProvider
import androidx.glance.layout.Alignment
import androidx.glance.layout.Box
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.layout.width
import androidx.glance.semantics.contentDescription
import androidx.glance.semantics.semantics
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import com.wickedbostonevents.app.config.AppConfig
import com.wickedbostonevents.app.data.EventItem
import com.wickedbostonevents.app.data.EventTimeFormatter
import com.wickedbostonevents.app.data.FeedRepository
import com.wickedbostonevents.app.data.FeedState
import java.time.Instant

class EventsWidget : GlanceAppWidget() {

    override suspend fun provideGlance(context: Context, id: GlanceId) {
        val now = Instant.now()
        val state = FeedRepository(context).getState(now)

        provideContent {
            EventsWidgetContent(state = state, now = now)
        }
    }
}

private object WidgetPalette {
    val background = ColorProvider(
        day = Color(AppConfig.Colors.LIGHT_BACKGROUND),
        night = Color(AppConfig.Colors.DARK_BACKGROUND),
    )
    val surface = ColorProvider(
        day = Color(AppConfig.Colors.LIGHT_SURFACE),
        night = Color(AppConfig.Colors.DARK_SURFACE),
    )
    val buttonSurface = ColorProvider(
        day = Color(AppConfig.Colors.LIGHT_SURFACE_VARIANT),
        night = Color(AppConfig.Colors.DARK_SURFACE_VARIANT),
    )
    val textPrimary = ColorProvider(
        day = Color(AppConfig.Colors.LIGHT_ON_SURFACE),
        night = Color(AppConfig.Colors.DARK_ON_SURFACE),
    )
    val textMuted = ColorProvider(
        day = Color(AppConfig.Colors.LIGHT_MUTED_TEXT),
        night = Color(AppConfig.Colors.DARK_MUTED_TEXT),
    )
    val accent = ColorProvider(
        day = Color(AppConfig.Colors.LIGHT_ACCENT),
        night = Color(AppConfig.Colors.DARK_ACCENT),
    )
    val onAccent = ColorProvider(
        day = Color(AppConfig.Colors.LIGHT_ON_ACCENT),
        night = Color(AppConfig.Colors.DARK_ON_ACCENT),
    )
    val errorText = ColorProvider(
        day = Color(AppConfig.Colors.LIGHT_ERROR),
        night = Color(AppConfig.Colors.DARK_ERROR),
    )
}

@Composable
private fun EventsWidgetContent(
    state: FeedState,
    now: Instant,
) {
    Column(
        modifier = GlanceModifier
            .fillMaxSize()
            .background(WidgetPalette.background)
            .cornerRadius(16.dp)
            .padding(12.dp)
    ) {
        // Header row: widget title + Refresh + Open My Feed
        Row(
            modifier = GlanceModifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = state.widgetTitle,
                modifier = GlanceModifier
                    .defaultWeight()
                    .semantics { contentDescription = state.widgetTitle },
                style = TextStyle(
                    color = WidgetPalette.textPrimary,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.Bold,
                ),
                maxLines = 1,
            )

            Spacer(modifier = GlanceModifier.width(6.dp))

            // Refresh button
            Box(
                modifier = GlanceModifier
                    .background(WidgetPalette.buttonSurface)
                    .cornerRadius(8.dp)
                    .padding(horizontal = 8.dp, vertical = 5.dp)
                    .semantics { contentDescription = "Refresh events" }
                    .clickable(actionRunCallback<RefreshWidgetAction>()),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = if (state.isLoading) "…" else "↻",
                    style = TextStyle(
                        color = WidgetPalette.textPrimary,
                        fontSize = 13.sp,
                        fontWeight = FontWeight.Bold,
                    ),
                    maxLines = 1,
                )
            }

            Spacer(modifier = GlanceModifier.width(6.dp))

            // Open My Feed button
            Box(
                modifier = GlanceModifier
                    .background(WidgetPalette.accent)
                    .cornerRadius(8.dp)
                    .padding(horizontal = 9.dp, vertical = 5.dp)
                    .semantics { contentDescription = "Open My Feed" }
                    .clickable(actionRunCallback<OpenMyFeedAction>()),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = "My Feed",
                    style = TextStyle(
                        color = WidgetPalette.onAccent,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Bold,
                    ),
                    maxLines = 1,
                )
            }
        }

        Spacer(modifier = GlanceModifier.height(8.dp))

        when {
            state.events.isNotEmpty() -> {
                LazyColumn(
                    modifier = GlanceModifier.fillMaxSize(),
                ) {
                    items(state.events, itemId = { it.id.hashCode().toLong() }) { event ->
                        EventRow(event = event, now = now)
                    }
                }
            }

            state.isLoading -> {
                WidgetStateBox(
                    headline = "Loading upcoming events…",
                    detail = "Fetching the latest schedule from Boston.",
                    isError = false,
                )
            }

            !state.lastError.isNullOrBlank() -> {
                WidgetStateBox(
                    headline = "Couldn't load events",
                    detail = "Tap Refresh to try again, or check Widget Settings.",
                    isError = true,
                )
            }

            else -> {
                WidgetStateBox(
                    headline = "No upcoming events",
                    detail = "Tap Refresh to check for new listings.",
                    isError = false,
                )
            }
        }
    }
}

@Composable
private fun EventRow(
    event: EventItem,
    now: Instant,
) {
    val formattedTime = event.startEpochMillis?.let {
        EventTimeFormatter.formatEventTime(Instant.ofEpochMilli(it), now)
    }
    val accessibilityLabel = if (formattedTime != null) {
        "$formattedTime. ${event.title}"
    } else {
        event.title
    }

    Column(
        modifier = GlanceModifier
            .fillMaxWidth()
            .padding(bottom = 6.dp)
    ) {
        Column(
            modifier = GlanceModifier
                .fillMaxWidth()
                .background(WidgetPalette.surface)
                .cornerRadius(10.dp)
                .padding(horizontal = 10.dp, vertical = 8.dp)
                .semantics { contentDescription = accessibilityLabel }
                .clickable(
                    actionRunCallback<OpenEventLinkAction>(
                        actionParametersOf(OpenEventLinkAction.KEY_EVENT_URL to event.link)
                    )
                )
        ) {
            if (formattedTime != null) {
                Text(
                    text = formattedTime,
                    style = TextStyle(
                        color = WidgetPalette.accent,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Medium,
                    ),
                    maxLines = 1,
                )
                Spacer(modifier = GlanceModifier.height(2.dp))
            }
            Text(
                text = event.title,
                style = TextStyle(
                    color = WidgetPalette.textPrimary,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Medium,
                ),
                maxLines = 2,
            )
        }
    }
}

@Composable
private fun WidgetStateBox(
    headline: String,
    detail: String,
    isError: Boolean,
) {
    Column(
        modifier = GlanceModifier
            .fillMaxSize()
            .background(WidgetPalette.surface)
            .cornerRadius(12.dp)
            .padding(14.dp)
            .semantics { contentDescription = "$headline. $detail" },
        verticalAlignment = Alignment.CenterVertically,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text(
            text = headline,
            style = TextStyle(
                color = if (isError) WidgetPalette.errorText else WidgetPalette.textPrimary,
                fontSize = 14.sp,
                fontWeight = FontWeight.Bold,
            ),
            maxLines = 2,
        )
        Spacer(modifier = GlanceModifier.height(4.dp))
        Text(
            text = detail,
            style = TextStyle(
                color = WidgetPalette.textMuted,
                fontSize = 12.sp,
            ),
            maxLines = 3,
        )
    }
}
