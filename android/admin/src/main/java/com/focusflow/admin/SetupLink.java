package com.focusflow.admin;

import android.content.ClipData;
import android.content.ClipDescription;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;

import java.net.HttpURLConnection;
import java.net.URL;

import java.util.regex.Pattern;

/**
 * Set-up links from ./focusflow-token's QR codes:
 *   focusflow://kiosk/setup?token=fft_...   (tablet tokens, this kiosk app)
 *   focusflow://admin/setup?token=fft_...   (parent tokens, the admin app)
 *   focusflow://admin/pair?code=K7P2QX      (a new tablet's code, shown on
 *                                            the tablet: opens Add a tablet)
 * Only the token comes from the link; the server is always the one the app
 * was built for.
 */
final class SetupLink {
    static final String SCHEME = "focusflow";
    private static final Pattern TOKEN = Pattern.compile("fft_[0-9a-f]{8}_[A-Za-z0-9_-]{40,200}");

    private SetupLink() { }

    /** True if the intent is a focusflow:// link at all. */
    static boolean isLink(Intent intent) {
        return intent != null && Intent.ACTION_VIEW.equals(intent.getAction())
                && intent.getData() != null && SCHEME.equals(intent.getData().getScheme());
    }

    /**
     * Ask the server whether it accepts the token: GET /api/state, which
     * every valid token may call. Returns the HTTP status, or -1 if the
     * server couldn't be reached (the message is in {@code error[0]}).
     * Call off the main thread.
     */
    static int check(String base, String token, String[] error) {
        base = trim(base);
        HttpURLConnection c = null;
        try {
            c = (HttpURLConnection) new URL(base + "/api/state").openConnection();
            c.setConnectTimeout(5_000);
            c.setReadTimeout(5_000);
            c.setRequestProperty("Authorization", "Bearer " + token);
            return c.getResponseCode();
        } catch (Exception e) {
            error[0] = e.getMessage() != null ? e.getMessage() : e.toString();
            return -1;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    /**
     * The page to load with the token. "?setup=" makes it a real page load
     * (not just a change of the #), so the page picks the key up even if
     * the WebView has an older copy of its script.
     */
    static String pageUrl(String base, String path, String token) {
        return trim(base) + path + "?setup=" + System.currentTimeMillis() + "#key=" + token;
    }

    private static String trim(String base) {
        return base.endsWith("/") ? base.substring(0, base.length() - 1) : base;
    }

    /** What to tell the person when the server didn't accept the code. */
    static String problem(int status, String base, String error) {
        if (status == 401) {
            return "The FocusFlow server didn't accept this set-up code. It may have been "
                    + "revoked, or made on another server, or the server may not have the "
                    + "token update yet (on the Pi: git pull, then docker compose up -d --build).";
        }
        if (status == -1) {
            return "Couldn't reach FocusFlow at " + base + " (" + error + "). Check this "
                    + "device is on the home network, then scan the code again.";
        }
        return "The FocusFlow server answered with an error (HTTP " + status + "). "
                + "Try again in a moment.";
    }

    /** The token from a set-up link for this app (host), or null. */
    static String token(Intent intent, String host) {
        return isLink(intent) ? tokenFromUri(intent.getData(), host) : null;
    }

    static String tokenFromUri(Uri u, String host) {
        if (u == null || !SCHEME.equals(u.getScheme()) || !host.equals(u.getHost())
                || !"/setup".equals(u.getPath())) return null;
        String t = u.getQueryParameter("token");
        return t != null && TOKEN.matcher(t).matches() ? t : null;
    }

    private static final Pattern PAIR_CODE = Pattern.compile("[0-9A-Za-z]{6}");

    /** The tablet code in a focusflow://admin/pair link, or null. */
    static String pairCode(Uri u) {
        if (u == null || !SCHEME.equals(u.getScheme()) || !"admin".equals(u.getHost())
                || !"/pair".equals(u.getPath())) return null;
        String c = u.getQueryParameter("code");
        return c != null && PAIR_CODE.matcher(c).matches() ? c.toUpperCase(java.util.Locale.ROOT) : null;
    }

    /** The Add a tablet page with a tablet's code filled in. */
    static String pairPageUrl(String base, String code) {
        return trim(base) + "/admin/pair?code=" + code;
    }

    // --- Codes copied by a camera app ----------------------------------------
    // Some camera apps (LineageOS's among them) only copy a QR code's link
    // instead of opening it. The app then finds it on the clipboard.

    private static final long CLIP_MAX_AGE_MS = 5 * 60_000;

    /**
     * A focusflow:// link copied in the last few minutes and not looked at
     * before, or null. Only reads the clipboard's text when something new
     * was copied recently (Android 8+ can tell without reading it), so it
     * doesn't look at everything the person copies. {@code seen} holds what
     * was looked at last.
     */
    static String recentCopiedLink(Context c, long[] seen) {
        ClipboardManager cm = (ClipboardManager) c.getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm == null || !cm.hasPrimaryClip()) return null;
        ClipDescription d = cm.getPrimaryClipDescription();
        if (d == null || !(d.hasMimeType(ClipDescription.MIMETYPE_TEXT_PLAIN)
                || d.hasMimeType(ClipDescription.MIMETYPE_TEXT_URILIST))) return null;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            long ts = d.getTimestamp();
            if (ts == seen[0]) return null;
            seen[0] = ts;
            if (System.currentTimeMillis() - ts > CLIP_MAX_AGE_MS) return null;
        }
        ClipData clip = cm.getPrimaryClip();
        if (clip == null || clip.getItemCount() == 0) return null;
        CharSequence text = clip.getItemAt(0).getText();
        if (text == null && clip.getItemAt(0).getUri() != null) {
            text = clip.getItemAt(0).getUri().toString();
        }
        if (text == null) return null;
        String link = text.toString().trim();
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
            if (link.hashCode() == seen[0]) return null;   // no timestamp before Android 8
            seen[0] = link.hashCode();
        }
        return link.startsWith(SCHEME + "://") ? link : null;
    }

    /** Empty the clipboard once a copied code has been used. */
    static void clearClipboard(Context c) {
        ClipboardManager cm = (ClipboardManager) c.getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm == null) return;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            cm.clearPrimaryClip();
        } else {
            cm.setPrimaryClip(ClipData.newPlainText("", ""));
        }
    }
}
