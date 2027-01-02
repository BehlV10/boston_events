# Wicked Boston Events (Android)

A lightweight Android app and home screen widget for [Wicked Boston Events](https://www.wickedbostonevents.com).

- **Package**: `com.wickedbostonevents.app`
- **Min SDK**: 26 (Android 8.0) · **Target SDK**: 36 (Android 16)
- **Stack**: Kotlin, WebView, Jetpack Glance (widget), WorkManager (hourly refresh), Jetpack Compose (Widget Settings)
- **Privacy**: No accounts, ads, analytics, or API keys.

## Features

- **Full-screen My Feed WebView**: Opens `https://www.wickedbostonevents.com/feed/` with persistent JavaScript, DOM storage (`localStorage`), and cookies so your saved list persists across launches.
  - Back button navigates web history.
  - Pull down to refresh.
  - Offline screen with a **Retry** button.
  - Links on `wickedbostonevents.com` and `www.wickedbostonevents.com` stay in-app; all other links open in your phone's browser.
  - Follows the system light/dark theme.
- **Home Screen Widget (Jetpack Glance)**:
  - Resizable (default ~4×3 cells), scrollable event list ordered soonest-first.
  - Parses `https://www.wickedbostonevents.com/feed.xml` (RSS 2.0), extracts the UTC timestamp from the trailing `(...)` in each title, converts it to Boston time (`America/New_York`, e.g., `Tonight 7 PM`, `Tomorrow 8 PM`, `Sat 9 PM`), and hides events that started more than 3 hours ago. Never uses `<pubDate>`.
  - Header includes a **Refresh** button and an **Open My Feed** button.
  - Tapping any event row opens its link.
  - Refreshes about once per hour via `WorkManager` when online, and caches the last good feed for offline use.
- **Widget Settings** (tap the gear button in the bottom-right corner of the app, or reconfigure the widget from the home screen):
  - Paste a personal `https://` feed URL on `wickedbostonevents.com` or `www.wickedbostonevents.com`.
  - Test the feed before saving, see when it last updated, view any refresh error (while keeping the last good cached events), or reset to the default feed.
  - Widget title automatically switches between **Coming up in Boston** (default feed) and **My Feed** (custom feed).

## Permissions

`app/src/main/AndroidManifest.xml` declares only:
- `android.permission.INTERNET`

Note: AndroidX `WorkManager` automatically merges `ACCESS_NETWORK_STATE`, `WAKE_LOCK`, `RECEIVE_BOOT_COMPLETED`, and `FOREGROUND_SERVICE` via its library manifest so hourly background refreshes can check for connectivity and survive device reboots. None of these request runtime permission prompts.

## Customizing for Another City (e.g., NYC)

All branding, URLs, allowed hosts, widget titles, timezone, and light/dark colors live in one file:
- `app/src/main/java/com/wickedbostonevents/app/config/AppConfig.kt`

When creating a separate NYC app, update:
1. `AppConfig.kt` (app name, URLs, allowed hosts, widget titles, colors).
2. `app/src/main/res/values/strings.xml` (`app_name` / `widget_label` for the Android launcher icon and widget picker) and `colors.xml` / `values-night/colors.xml` if you want the initial splash/offline colors to match.
3. `applicationId` in `app/build.gradle.kts`.

## Building & Testing

Requires JDK 21 (or JDK 17) and the Android SDK (`platforms;android-36`, `build-tools;36.0.0`).

```bash
cd android
./gradlew testDebugUnitTest
./gradlew assembleDebug
```

Debug APK output:
`android/app/build/outputs/apk/debug/app-debug.apk`

## Installing on Your Phone

### Option 1: Over USB with `adb`
1. On your phone, enable **Developer options** (*Settings → About phone → tap Build number 7 times*), then enable **USB debugging** (*Settings → System → Developer options*).
2. Connect your phone via USB and accept the debugging prompt.
3. Run:
   ```bash
   adb install -r android/app/build/outputs/apk/debug/app-debug.apk
   ```

### Option 2: Directly on the phone (no computer needed)
1. Transfer `app-debug.apk` to your phone (AirDrop/Drive/email/USB).
2. Open it in your phone's **Files** app.
3. If prompted, allow **Install unknown apps** for the Files app, then tap **Install**.

## Signing Keys

Never commit `.jks`, `.keystore`, `.p12`, `.pem`, or `keystore.properties` files. They are excluded in `.gitignore`.
