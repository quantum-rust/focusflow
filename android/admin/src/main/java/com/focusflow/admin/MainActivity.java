package com.focusflow.admin;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ContentValues;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.Environment;
import android.os.PowerManager;
import android.provider.MediaStore;
import android.provider.Settings;
import android.util.Base64;
import android.util.Log;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.webkit.ConsoleMessage;
import android.webkit.JavascriptInterface;
import android.webkit.SslErrorHandler;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.window.OnBackInvokedDispatcher;
import android.widget.FrameLayout;
import android.widget.Toast;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;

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
    private static final int REQ_FILE = 2;

    private static final String OFFLINE_HTML =
            "<html><body style='margin:0;font-family:sans-serif;display:flex;"
            + "align-items:center;justify-content:center;height:100vh;color:#666;"
            + "text-align:center;padding:2em;box-sizing:border-box'>"
            + "<div><b style='color:#6d4aff'>Can't reach FocusFlow</b><br><br>"
            + "Check the phone is on home Wi-Fi.<br>Retrying&hellip;</div></body></html>";

    private FrameLayout root;
    private WebView webView;
    /** Waiting for the file picker (Restore from backup). */
    private ValueCallback<Uri[]> fileCallback;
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
        handleSetupLink(getIntent());
    }

    // --- Set-up links (QR codes from ./focusflow-token) ---------------------

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleSetupLink(intent);
    }

    /** Ask, then hand the token to the page (auth.js stores it). */
    private void handleSetupLink(Intent intent) {
        if (!SetupLink.isLink(intent)) return;
        setIntent(new Intent(Intent.ACTION_MAIN));   // handle each link once
        String pair = SetupLink.pairCode(intent.getData());
        if (pair != null) {
            openPairPage(pair);
            return;
        }
        String token = SetupLink.token(intent, "admin");
        if (token == null) {
            Toast.makeText(this, "That isn't a FocusFlow set-up code for this app.",
                    Toast.LENGTH_LONG).show();
            return;
        }
        confirmSetup(token, false);
    }

    /** Codes some camera apps only copy: look on the clipboard when the app comes to the front. */
    private final long[] clipSeen = {0};

    private void checkClipboard() {
        String link = SetupLink.recentCopiedLink(this, clipSeen);
        if (link == null) return;
        String pair = SetupLink.pairCode(android.net.Uri.parse(link));
        if (pair != null) {
            SetupLink.clearClipboard(this);
            openPairPage(pair);
            return;
        }
        String token = SetupLink.tokenFromUri(android.net.Uri.parse(link), "admin");
        if (token == null) {
            Toast.makeText(this, "The copied set-up code is for the other FocusFlow app.",
                    Toast.LENGTH_LONG).show();
            return;
        }
        confirmSetup(token, true);
    }

    /** A new tablet's QR code: open Add a tablet with its code (the page asks to approve). */
    private void openPairPage(String code) {
        if (webView != null) webView.loadUrl(SetupLink.pairPageUrl(Api.base(), code));
    }

    private void confirmSetup(String token, boolean copied) {
        new AlertDialog.Builder(this)
                .setTitle("Set up FocusFlow")
                .setMessage((copied ? "Set up FocusFlow on this phone with the code you copied?"
                        : "Use this set-up code on this phone?")
                        + " It replaces the key this phone uses now.")
                .setPositiveButton("Set up", (d, w) -> applySetup(token, copied))
                .setNegativeButton("Cancel", null)
                .show();
    }

    /** Check the code with the server, then save it and reload the page. */
    private void applySetup(String token, boolean copied) {
        Toast.makeText(this, "Checking the set-up code\u2026", Toast.LENGTH_SHORT).show();
        new Thread(() -> {
            String[] error = new String[1];
            int status = SetupLink.check(Api.base(), token, error);
            runOnUiThread(() -> {
                if (isFinishing() || webView == null) return;
                if (status == 200) {
                    if (copied) SetupLink.clearClipboard(this);
                    Prefs.setApiKey(this, token);          // for notifications too
                    WatchService.start(this, true);
                    webView.loadUrl(SetupLink.pageUrl(Api.base(), "/admin", token));
                    Toast.makeText(this, "FocusFlow is set up on this phone.", Toast.LENGTH_LONG).show();
                } else {
                    Log.w(TAG, "Set-up code not accepted: " + status + " " + error[0]);
                    new AlertDialog.Builder(this)
                            .setTitle("Couldn't set up FocusFlow")
                            .setMessage(SetupLink.problem(status, Api.base(), error[0]))
                            .setPositiveButton("OK", null)
                            .show();
                }
            });
        }, "focusflow-setup").start();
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
            // <input type="file"> (Restore from backup) needs the app to
            // open the system file picker.
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                if (fileCallback != null) fileCallback.onReceiveValue(null);
                fileCallback = callback;
                try {
                    startActivityForResult(params.createIntent(), REQ_FILE);
                } catch (Exception e) {
                    Log.w(TAG, "No file picker: " + e);
                    fileCallback = null;
                    return false;
                }
                return true;
            }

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
        /**
         * Save a file the page made (the backup) to Downloads/FocusFlow.
         * Returns a message for the page to show.
         */
        @JavascriptInterface
        public String saveFile(String name, String mime, String base64) {
            String safe = name == null ? "" : name.replaceAll("[^A-Za-z0-9._-]", "_");
            if (safe.isEmpty()) safe = "focusflow-backup.zip";
            try {
                byte[] data = Base64.decode(base64, Base64.DEFAULT);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    ContentValues v = new ContentValues();
                    v.put(MediaStore.Downloads.DISPLAY_NAME, safe);
                    v.put(MediaStore.Downloads.MIME_TYPE, mime == null ? "application/octet-stream" : mime);
                    v.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/FocusFlow");
                    Uri uri = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
                    if (uri == null) throw new java.io.IOException("Downloads unavailable");
                    try (OutputStream out = getContentResolver().openOutputStream(uri)) {
                        out.write(data);
                    }
                    return "Saved " + safe + " in Downloads/FocusFlow.";
                }
                // Android 8-9: the app's own Downloads folder needs no permission.
                File dir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
                File f = new File(dir, safe);
                try (OutputStream out = new FileOutputStream(f)) {
                    out.write(data);
                }
                return "Saved " + safe + " in " + f.getParent() + ".";
            } catch (Exception e) {
                Log.w(TAG, "Saving " + safe + " failed: " + e);
                return "Couldn't save the backup on this phone: " + e.getMessage();
            }
        }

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

        // HTTPS with the FocusFlow CA: see CaTrust.
        @Override
        public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
            if (CaTrust.acceptable(MainActivity.this, error, server)) {
                handler.proceed();
            } else {
                Log.w(TAG, "Certificate refused: " + error);
                handler.cancel();
                showOfflineAndRetry("certificate not trusted");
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
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_FILE && fileCallback != null) {
            fileCallback.onReceiveValue(
                    WebChromeClient.FileChooserParams.parseResult(resultCode, data));
            fileCallback = null;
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
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        // Android 10+ only lets the app read the clipboard while it has focus.
        if (hasFocus) checkClipboard();
    }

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
