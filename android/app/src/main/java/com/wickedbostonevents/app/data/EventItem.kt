package com.wickedbostonevents.app.data

data class EventItem(
    val id: String,
    val title: String,
    val link: String,
    val startEpochMillis: Long?,
)
