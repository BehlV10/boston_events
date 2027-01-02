package com.wickedbostonevents.app.ui

import android.appwidget.AppWidgetManager
import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.glance.appwidget.updateAll
import com.wickedbostonevents.app.config.AppConfig
import com.wickedbostonevents.app.data.EventTimeFormatter
import com.wickedbostonevents.app.data.FeedRepository
import com.wickedbostonevents.app.data.FeedState
import com.wickedbostonevents.app.data.FeedUrlValidationResult
import com.wickedbostonevents.app.widget.EventsWidget
import kotlinx.coroutines.launch

class WidgetSettingsActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // If launched as an AppWidget configuration activity, return RESULT_OK so the widget sticks.
        val appWidgetId = intent?.extras?.getInt(
            AppWidgetManager.EXTRA_APPWIDGET_ID,
            AppWidgetManager.INVALID_APPWIDGET_ID,
        ) ?: AppWidgetManager.INVALID_APPWIDGET_ID
        if (appWidgetId != AppWidgetManager.INVALID_APPWIDGET_ID) {
            setResult(
                RESULT_OK,
                Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, appWidgetId),
            )
        }

        val repository = FeedRepository(this)

        setContent {
            WickedBostonTheme {
                WidgetSettingsScreen(
                    repository = repository,
                    onRefreshWidget = { EventsWidget().updateAll(applicationContext) },
                    onBack = { finish() },
                )
            }
        }
    }
}

@Composable
private fun WickedBostonTheme(content: @Composable () -> Unit) {
    val dark = isSystemInDarkTheme()
    val colors = if (dark) {
        darkColorScheme(
            primary = Color(AppConfig.Colors.DARK_ACCENT),
            onPrimary = Color(AppConfig.Colors.DARK_ON_ACCENT),
            background = Color(AppConfig.Colors.DARK_BACKGROUND),
            onBackground = Color(AppConfig.Colors.DARK_ON_BACKGROUND),
            surface = Color(AppConfig.Colors.DARK_SURFACE),
            onSurface = Color(AppConfig.Colors.DARK_ON_SURFACE),
            surfaceVariant = Color(AppConfig.Colors.DARK_SURFACE_VARIANT),
            error = Color(AppConfig.Colors.DARK_ERROR),
            errorContainer = Color(AppConfig.Colors.DARK_ERROR_CONTAINER),
        )
    } else {
        lightColorScheme(
            primary = Color(AppConfig.Colors.LIGHT_ACCENT),
            onPrimary = Color(AppConfig.Colors.LIGHT_ON_ACCENT),
            background = Color(AppConfig.Colors.LIGHT_BACKGROUND),
            onBackground = Color(AppConfig.Colors.LIGHT_ON_BACKGROUND),
            surface = Color(AppConfig.Colors.LIGHT_SURFACE),
            onSurface = Color(AppConfig.Colors.LIGHT_ON_SURFACE),
            surfaceVariant = Color(AppConfig.Colors.LIGHT_SURFACE_VARIANT),
            error = Color(AppConfig.Colors.LIGHT_ERROR),
            errorContainer = Color(AppConfig.Colors.LIGHT_ERROR_CONTAINER),
        )
    }

    MaterialTheme(colorScheme = colors, content = content)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun WidgetSettingsScreen(
    repository: FeedRepository,
    onRefreshWidget: suspend () -> Unit,
    onBack: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var state by remember { mutableStateOf<FeedState>(repository.getState()) }
    var inputUrl by remember { mutableStateOf(state.customFeedUrl ?: "") }
    var statusMessage by remember { mutableStateOf<String?>(null) }
    var statusIsError by remember { mutableStateOf(false) }
    var isBusy by remember { mutableStateOf(false) }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Widget Settings") },
                navigationIcon = {
                    TextButton(onClick = onBack) {
                        Text("Back")
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.surface,
                    titleContentColor = MaterialTheme.colorScheme.onSurface,
                ),
            )
        },
        containerColor = MaterialTheme.colorScheme.background,
    ) { innerPadding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
                .padding(16.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            // Current widget status card
            Card(
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
            ) {
                Column(
                    modifier = Modifier.padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text(
                        text = "Widget title: ${state.widgetTitle}",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.Bold,
                    )
                    Text(
                        text = if (state.isCustomFeed) {
                            "Feed: ${state.activeFeedUrl}"
                        } else {
                            "Feed: Default (${AppConfig.DEFAULT_FEED_URL})"
                        },
                        style = MaterialTheme.typography.bodySmall,
                    )
                    val lastUpdatedText = state.lastUpdatedEpochMillis?.let {
                        EventTimeFormatter.formatLastUpdated(it)
                    } ?: "Never"
                    Text(
                        text = "Last updated: $lastUpdatedText",
                        style = MaterialTheme.typography.bodySmall,
                    )
                    Text(
                        text = "Cached upcoming events: ${state.events.size}",
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }

            // Last feed error banner (if any)
            if (!state.lastError.isNullOrBlank()) {
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.errorContainer,
                    ),
                ) {
                    Column(
                        modifier = Modifier.padding(14.dp),
                        verticalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        Text(
                            text = "Last refresh failed",
                            style = MaterialTheme.typography.titleSmall,
                            fontWeight = FontWeight.Bold,
                            color = MaterialTheme.colorScheme.error,
                        )
                        Text(
                            text = "${state.lastError} Keeping the last good events in the widget.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurface,
                        )
                    }
                }
            }

            // Custom feed input
            Text(
                text = "Personal My Feed RSS address",
                style = MaterialTheme.typography.titleSmall,
                fontWeight = FontWeight.SemiBold,
            )
            Text(
                text = "Paste an https:// RSS address on wickedbostonevents.com or www.wickedbostonevents.com. Leave blank or reset to use the default Boston feed.",
                style = MaterialTheme.typography.bodySmall,
            )

            OutlinedTextField(
                value = inputUrl,
                onValueChange = {
                    inputUrl = it
                    statusMessage = null
                },
                modifier = Modifier.fillMaxWidth(),
                label = { Text("Feed URL") },
                placeholder = { Text(AppConfig.DEFAULT_FEED_URL) },
                singleLine = true,
                enabled = !isBusy,
            )

            if (!statusMessage.isNullOrBlank()) {
                Text(
                    text = statusMessage!!,
                    style = MaterialTheme.typography.bodySmall,
                    color = if (statusIsError) {
                        MaterialTheme.colorScheme.error
                    } else {
                        MaterialTheme.colorScheme.primary
                    },
                )
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                OutlinedButton(
                    onClick = {
                        val candidate = inputUrl.trim().ifEmpty { AppConfig.DEFAULT_FEED_URL }
                        isBusy = true
                        statusMessage = "Testing feed…"
                        statusIsError = false
                        scope.launch {
                            val result = repository.testFeedUrl(candidate)
                            result.fold(
                                onSuccess = { items ->
                                    statusMessage = "Feed looks good: found ${items.size} upcoming events."
                                    statusIsError = false
                                },
                                onFailure = { err ->
                                    statusMessage = err.message ?: "Feed test failed."
                                    statusIsError = true
                                },
                            )
                            isBusy = false
                        }
                    },
                    enabled = !isBusy,
                    modifier = Modifier.weight(1f),
                ) {
                    Text("Test")
                }

                Button(
                    onClick = {
                        val trimmed = inputUrl.trim()
                        if (trimmed.isEmpty()) {
                            statusMessage = "Enter a feed URL or tap Reset to default."
                            statusIsError = true
                            return@Button
                        }
                        when (val validation = repository.saveCustomFeedUrl(trimmed)) {
                            is FeedUrlValidationResult.Invalid -> {
                                statusMessage = validation.reason
                                statusIsError = true
                            }
                            is FeedUrlValidationResult.Valid -> {
                                isBusy = true
                                statusMessage = "Saving and refreshing widget…"
                                statusIsError = false
                                scope.launch {
                                    val result = repository.refreshActiveFeed()
                                    onRefreshWidget()
                                    state = repository.getState()
                                    result.fold(
                                        onSuccess = { items ->
                                            statusMessage = "Saved! Loaded ${items.size} upcoming events."
                                            statusIsError = false
                                        },
                                        onFailure = { err ->
                                            statusMessage = "Saved address, but refresh failed: ${err.message}"
                                            statusIsError = true
                                        },
                                    )
                                    isBusy = false
                                }
                            }
                        }
                    },
                    enabled = !isBusy,
                    modifier = Modifier.weight(1f),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = MaterialTheme.colorScheme.primary,
                    ),
                ) {
                    Text("Save & Refresh")
                }
            }

            Spacer(modifier = Modifier.height(4.dp))

            OutlinedButton(
                onClick = {
                    isBusy = true
                    statusMessage = "Resetting to default feed…"
                    statusIsError = false
                    scope.launch {
                        repository.resetToDefaultFeed()
                        inputUrl = ""
                        val result = repository.refreshActiveFeed()
                        onRefreshWidget()
                        state = repository.getState()
                        result.fold(
                            onSuccess = { items ->
                                statusMessage = "Reset to default feed (${items.size} upcoming events)."
                                statusIsError = false
                            },
                            onFailure = { err ->
                                statusMessage = "Reset to default, but refresh failed: ${err.message}"
                                statusIsError = true
                            },
                        )
                        isBusy = false
                    }
                },
                enabled = !isBusy,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Reset to default feed")
            }
        }
    }
}
