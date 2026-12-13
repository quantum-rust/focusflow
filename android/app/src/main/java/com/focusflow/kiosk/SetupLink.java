package com.focusflow.kiosk;

import android.content.Intent;
import android.net.Uri;

import java.util.regex.Pattern;

/**
 * Set-up links from ./focusflow-token's QR codes:
 *   focusflow://kiosk/setup?token=fft_...   (tablet tokens, this kiosk app)
 *   focusflow://admin/setup?token=fft_...   (parent tokens, the admin app)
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

    /** The token from a set-up link for this app (host), or null. */
    static String token(Intent intent, String host) {
        if (!isLink(intent)) return null;
        Uri u = intent.getData();
        if (!host.equals(u.getHost()) || !"/setup".equals(u.getPath())) return null;
        String t = u.getQueryParameter("token");
        return t != null && TOKEN.matcher(t).matches() ? t : null;
    }
}
