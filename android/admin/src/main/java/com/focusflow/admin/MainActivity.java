package com.focusflow.admin;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.Settings;
import android.util.Log;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.webkit.ConsoleMessage;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.window.OnBackInvokedDispatcher;
import android.widget.FrameLayout;

/**
 * The FocusFlow admin page in an app, for a parent's phone.
 *
 * - Shows /admin (and the weekly schedule page) from the FocusFlow server.
 *   Links to other sites open in the phone's browser.
 * - Gets the API key from the page once it's entered there (the
 *   FocusFlowApp JavaScript bridge), so the background watcher can use it.
 * - Starts WatchService, which notifies when tasks start or run out of time.
 */
public class MainActivity extends Activity {

    private static final String TAG = "FocusFlowAdmin";
    private static final long RETRY_DELAY_MS = 10_000;
    private static final int REQ_NOTIFICATIONS = 1;

    private static final String OFFLINE_HTML =
            "<html><body style='margin:0;font-family:sans-serif;display:flex;"
            + "align-items:center;justify-content:center;height:100vh;color:#666;"
            + "text-align:center;padding:2em;box-sizing:border-box'>"
            + "<div><b style='color:#6d4aff'>Can't reach FocusFlow</b><br><br>"
            + "Check the phone is on home Wi-Fi.<br>Retrying&hellip;</div></body></html>";

    private FrameLayout root;
    private WebView webView;
    private Uri server;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable reload = () -> {
        if (webView != null) webView.loadUrl(Api.base() + "/admin");
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        server = Uri.parse(Api.base());

        root = new FrameLayout(this);
        root.setBackgroundColor(Color.WHITE);
        // Android 15 draws apps edge to edge: keep the page clear of the
        // status bar, navigation bar and keyboard.
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                android.graphics.Insets i = insets.getInsets(
                        WindowInsets.Type.systemBars() | WindowInsets.Type.ime());
                v.setPadding(i.left, i.top, i.right, i.bottom);
            } else {
                v.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                        insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            }
            return insets;
        });
        setContentView(root);

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::goBack);
        }

        createWebView();
        webView.loadUrl(Api.base() + "/admin");

        askForNotifications();
        // Opening the app turns watching back on after "Stop watching".
        Prefs.setWatching(this, true);
        WatchService.start(this, true);
    }

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    private void createWebView() {
        webView = new WebView(this);
        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);   // the page keeps the API key in localStorage
        webView.addJavascriptInterface(new AppBridge(), "FocusFlowApp");
        webView.setWebViewClient(new AdminClient());
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onConsoleMessage(ConsoleMessage m) {
                Log.d(TAG, "console: " + m.message()
                        + " (" + m.sourceId() + ":" + m.lineNumber() + ")");
                return true;
            }
        });
        root.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
    }

    /** Called by the page (static/js/auth.js) with the key it uses. */
    private class AppBridge {
        @JavascriptInterface
        public void setApiKey(String key) {
            String k = key == null ? "" : key.trim();
            if (k.equals(Prefs.apiKey(MainActivity.this))) return;
            Prefs.setApiKey(MainActivity.this, k);
            if (!k.isEmpty()) WatchService.start(MainActivity.this, true);
        }
    }

    private boolean isServer(Uri u) {
        return u != null && server.getScheme().equalsIgnoreCase(String.valueOf(u.getScheme()))
                && server.getHost().equalsIgnoreCase(String.valueOf(u.getHost()))
                && server.getPort() == u.getPort();
    }

    private void showOfflineAndRetry(String reason) {
        Log.w(TAG, "Page load failed (" + reason + "); retrying");
        webView.loadDataWithBaseURL(null, OFFLINE_HTML, "text/html", "utf-8", null);
        handler.removeCallbacks(reload);
        handler.postDelayed(reload, RETRY_DELAY_MS);
    }

    private class AdminClient extends WebViewClient {
        // Only FocusFlow's own pages open in the app (the API key bridge is
        // for them alone); anything else goes to the browser.
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
            Uri u = req.getUrl();
            if (isServer(u)) return false;
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, u));
            } catch (Exception e) {
                Log.w(TAG, "No app for " + u);
            }
            return true;
        }

        @Override
        @SuppressWarnings("deprecation")
        public void onReceivedError(WebView view, int code, String desc, String url) {
            showOfflineAndRetry(desc);
        }

        @Override
        public void onReceivedHttpError(WebView view, WebResourceRequest req,
                                        WebResourceResponse resp) {
            if (req.isForMainFrame() && resp.getStatusCode() >= 500) {
                showOfflineAndRetry("HTTP " + resp.getStatusCode());
            }
        }
    }

    // --- Permissions -----------------------------------------------------------

    private void askForNotifications() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                        != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},
                    REQ_NOTIFICATIONS);
        } else {
            askBatteryExemptionOnce();
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] results) {
        super.onRequestPermissionsResult(code, perms, results);
        if (code == REQ_NOTIFICATIONS) askBatteryExemptionOnce();
    }

    /**
     * Without this, a sleeping phone may stop the watcher's network checks
     * for long stretches, and notifications arrive late. Asked once.
     */
    @SuppressLint("BatteryLife")
    private void askBatteryExemptionOnce() {
        if (Prefs.askedBattery(this)) return;
        Prefs.setAskedBattery(this);
        PowerManager pm = getSystemService(PowerManager.class);
        if (pm.isIgnoringBatteryOptimizations(getPackageName())) return;
        try {
            startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                    Uri.parse("package:" + getPackageName())));
        } catch (Exception e) {
            Log.w(TAG, "Battery optimisation settings not available: " + e);
        }
    }

    // --- Navigation and lifecycle ------------------------------------------------

    private void goBack() {
        if (webView != null && webView.canGoBack()) webView.goBack();
        else finish();
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() { goBack(); }

    @Override
    protected void onResume() {
        super.onResume();
        if (webView != null) webView.onResume();
    }

    @Override
    protected void onPause() {
        if (webView != null) webView.onPause();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacksAndMessages(null);
        if (webView != null) {
            root.removeView(webView);
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }
}
