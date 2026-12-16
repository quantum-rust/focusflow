# FocusFlow Android apps: Kiosk (tablet) and Admin (phone)

Two apps, built together: the **Kiosk** app for the tablet (below) and the
[**Admin** app](#focusflow-admin-app-parents-phone) for a parent's phone.

The Kiosk app opens the FocusFlow display page full screen on the tablet:

- Opens `http://10.1.1.1:8080` on launch.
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
| Android: build both APKs | Builds `android/focusflow-kiosk.apk` and `android/focusflow-admin.apk` in Docker |
| Kiosk: install on tablet and launch | `adb install -r` the APK, then start it |
| Kiosk: tablet logs | Shows the app log and the page's `console.log` output |
| Kiosk: reload page on tablet | Restarts the app |
| Admin app: install on phone and launch | `adb install -r` the admin APK, then start it |
| Admin app: phone logs | Shows the admin app's log |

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
- Both apps use the Pi's address, `10.1.1.1`, rather than a host name, so
  they don't depend on local DNS. Give the Pi a fixed address (a DHCP
  reservation or a static IP) so it doesn't change. If it does, rebuild with
  `KIOSK_URL=http://<new-ip>:8080 ./android/build.sh`.
- Speech needs a text-to-speech engine with a voice for the tablet's language.
  LineageOS may not include one: install one (for example RHVoice or eSpeak
  NG from F-Droid), then choose it under **Settings → System → Languages & input →
  Text-to-speech output**. Run **Kiosk: tablet logs** to see whether it's
  missing: the app logs "Text-to-speech unavailable" or "No text-to-speech
  voice". Speech plays at media volume, like the other sounds.
- The speech bridge is available to any page the app shows. It can only say
  things, so that's low risk, but it's another reason to limit the app to the
  FocusFlow server (see the 1.0.0 known issues).

## HTTPS and your CA

Both apps can connect over HTTPS to a FocusFlow server whose certificate
comes from your own CA (see the main README, "HTTPS with your own CA"):

```bash
CA_CERT=/path/to/ca.crt ./android/build.sh
```

The CA certificate is copied to `android/ca/ca.crt` (not committed) and
built into both apps. They then use `https://10.1.1.1:8443`, trust your CA
and the usual public CAs, and refuse plain HTTP. Delete `android/ca/ca.crt`
to go back to plain HTTP. `KIOSK_URL=...` still overrides the address.

The trust settings are generated by [`netsec.gradle`](netsec.gradle) as an
Android network security config. Some WebView versions don't apply that to
web pages, so the apps also check the certificate themselves when a page
load fails only because it isn't trusted: they accept it if your CA signed
it, it's in date and it's for the FocusFlow server (Android 10+). Anything
else is refused, and the app shows its "Can't reach FocusFlow" screen.

## Set-up codes

Both apps open `focusflow://` set-up links, which `./focusflow-token create
… --qr` shows as a QR code (see the main README, "Device tokens"):

| Link | Opens | Token |
|---|---|---|
| `focusflow://kiosk/setup?token=fft_…` | Kiosk app | tablet |
| `focusflow://admin/setup?token=fft_…` | Admin app | parent |
| `focusflow://admin/pair?code=K7P2QX` | Admin app | shown on a new tablet: opens **Add a tablet** to approve it |

If the camera only copies the link (LineageOS's camera does), open the app:
when it comes to the front it looks for a FocusFlow set-up link copied in
the last five minutes, asks, and clears the clipboard after using it. It
only reads the clipboard's text when something new was copied recently.

The app asks before using the code, checks it with the server
(`GET /api/state`), then loads its page with the token, which the page
saves; the admin app also keeps it for notifications. If the server refuses
the code or can't be reached, the app shows why instead. Only a well-formed token is accepted, and only the
token comes from the link: the server is the one the app was built for.

To try one without a QR code, from your PC:

```bash
adb shell am start -a android.intent.action.VIEW -d "focusflow://admin/setup?token=<token>"
```

## FocusFlow Admin app (parent's phone)

A second app, built alongside the kiosk app
([`admin/`](admin/src/main/java/com/focusflow/admin/)), as
`android/focusflow-admin.apk`. It needs Android 8.0 or newer.

- It shows the admin page (`/admin`) and the weekly schedule page from the
  FocusFlow server, as a normal app: Back goes back a page. Links to other
  sites open in the phone's browser.
- **Backups**: the admin page's **Download backup** saves to
  **Downloads/FocusFlow** on the phone, and **Restore from backup…** opens
  the phone's file picker.
- **Notifications** while the phone can reach the Pi (normally on home
  Wi-Fi). The app checks the server every 10 seconds and notifies:
  - **Task started**: "Billy: SHOWER started", with a **Complete** button
    for a task finished early.
  - **Time's up**: "Billy: SHOWER — time's up", with **Complete** and
    **Missed** buttons that resolve the task without opening the app.
  A notification disappears when the task is resolved anywhere, for example
  from the admin page or another parent's phone.
- While it's watching, Android requires a permanent notification ("Watching
  FocusFlow tasks", shown at the lowest priority). It says whether the Pi can
  be reached. Its **Stop watching** button stops the checks until you next
  open the app. Watching restarts by itself after the phone reboots.

**Setting up:**

1. Build with `./android/build.sh` (or the Zed task **Android: build both
   APKs**), then install with **Admin app: install on phone and launch**, or:

   ```bash
   adb install -r android/focusflow-admin.apk
   ```

2. Open the app and allow notifications.
3. When asked, let it **ignore battery optimisation**. Without this, a phone
   that's asleep may check the Pi only every so often, and notifications
   arrive late. You can change it later under the app's battery settings.
4. Enter the API key in the page's prompt. The app takes the key from the
   page once the server accepts it, so notifications start straight away.

Each notification type has its own channel (**Time's up**, **Task started**,
**Watching**), so you can turn **Task started** off, or change sounds, in
the phone's notification settings for the app.

The API key is stored only in the app. It's excluded from backups and phone
transfers, so enter it again on a new phone.

Run **Admin app: phone logs** to see what the app is doing. With the tablet
and phone both plugged in, choose the device with `ANDROID_SERIAL` (from
`adb devices`).
