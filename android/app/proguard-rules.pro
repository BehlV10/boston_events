# ProGuard rules for Wicked Boston Events
# Keep Glance widget receiver and WorkManager worker
-keep class com.wickedbostonevents.app.widget.** { *; }
-keep class com.wickedbostonevents.app.worker.** { *; }
