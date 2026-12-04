# FocusFlow Kiosk (Android)

A minimal Android app that opens the FocusFlow display page full screen on the
tablet:

- Opens `http://pihole.local.lan:8080` on launch.
- Runs full screen in immersive mode, keeps the screen on, and blocks Back.
- JavaScript and `localStorage` are enabled.
- Sounds play without anyone tapping the screen first. Both the media files
  (`new Audio(...)`) and the Web Audio fallback beeps work.
- If the Pi can't be reached (for example while it reboots), it shows
  "Connecting to FocusFlow…" and retries every 10 seconds.
- If the WebView renderer crashes, it rebuilds it instead of closing.
- The page can speak using Android's text-to-speech (app 1.1 and later), for
  people with low vision or no sight. The page calls
  `window.FocusFlowKiosk.speak(text)` to queue speech, or `speakNow(text)` to
  interrupt.
- It can be set as the tablet's Home app, so it starts on boot.

It is plain Java with no extra libraries: one file,
[`MainActivity.java`](app/src/main/java/com/focusflow/kiosk/MainActivity.java).
Requires Android 5.0 or newer.

## Working in Zed

You don't need Android Studio or a local Android SDK. The build runs in Docker.
Open the `focusflow` folder in Zed, run `task: spawn` (`alt-shift-t`), and pick
one of these tasks from [`.zed/tasks.json`](../.zed/tasks.json):

| Task | What it does |
|---|---|
| Kiosk: build APK | Builds `android/focusflow-kiosk.apk` in Docker |
| Kiosk: install on tablet and launch | `adb install -r` the APK, then start it |
| Kiosk: tablet logs | Shows the app log and the page's `console.log` output |
| Kiosk: reload page on tablet | Restarts the app |

Zed's Java extension will open and highlight the source. It can't resolve
Android classes for autocomplete, because there's no SDK on your machine; the
Docker build is what checks the code.

## Building

```bash
./android/build.sh
```

The first build downloads about 1 GB: the Android SDK, Gradle and
dependencies. It also accepts the Android SDK licence for you. Later builds
reuse the image and the cache in `android/.gradle-cache`.

Run the build on your PC, not on the Pi. Google's Android build tools are
x86_64 only.

To point the app at a different server:

```bash
KIOSK_URL=http://192.168.1.50:8080 ./android/build.sh
```

The default URL is set in [`gradle.properties`](gradle.properties).

## Installing on the tablet

1. On the tablet, turn on **Developer options → USB debugging**. On LineageOS
   you can use **ADB over network** instead.
2. Install the app:

```bash
adb install -r android/focusflow-kiosk.apk
```

The APK is a debug build signed with a key kept in `android/.android-user/`.
Keep that folder: if it's lost, a new key is made, and you'll have to uninstall
the old app before the new one will install.

## Kiosk setup on LineageOS

- **Start on boot:** press Home and choose **FocusFlow → Always**. You can also
  set it in **Settings → Apps → Default apps → Home app**. To get out again,
  swipe down from the top edge to show the status bar, open Settings, and
  change the Home app back.
- **Stop the screen turning off:** the app keeps the screen on while it's in
  front. You can also turn on **Developer options → Stay awake** if the tablet
  is always on its charger.
- **Lock children into the app (optional):** turn on **Settings → Security →
  App pinning**, open the app, and pin it from Recents.
- **Volume:** the hardware volume buttons control media volume, which is what
  the page's sounds use.

## Notes

- The app allows plain HTTP (`usesCleartextTraffic`) because the server is HTTP
  on the LAN.
- `pihole.local.lan` must resolve on the tablet, so the tablet has to use the
  Pi-hole for DNS.
- Speech needs a text-to-speech engine with a voice for the tablet's language.
  LineageOS may not include one: install one (for example RHVoice or eSpeak
  NG from F-Droid), then choose it under **Settings → System → Languages & input →
  Text-to-speech output**. Run **Kiosk: tablet logs** to see whether it's
  missing: the app logs "Text-to-speech unavailable" or "No text-to-speech
  voice". Speech plays at media volume, like the other sounds.
- The speech bridge is available to any page the app shows. It can only say
  things, so that's low risk, but it's another reason to limit the app to the
  FocusFlow server (see the 1.0.0 known issues).
