package com.focusflow.kiosk;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.graphics.Color;
import android.media.AudioManager;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.speech.tts.TextToSpeech;
import android.util.Log;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.ConsoleMessage;
import android.webkit.JavascriptInterface;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.SslErrorHandler;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.window.OnBackInvokedDispatcher;
import android.widget.FrameLayout;
import android.widget.Toast;

import java.util.Locale;

/**
 * Full-screen kiosk that shows the FocusFlow display page.
 *
 * - JavaScript and localStorage are on (kiosk.js needs both).
 * - Sound plays without a tap: media autoplay needs no user gesture.
 * - If the server can't be reached, a holding screen shows and the page
 *   is retried every few seconds until the Pi answers.
 * - The page can speak through Android's text-to-speech, via the
 *   FocusFlowKiosk JavaScript bridge (for people with low vision or no
 *   sight).
 */
public class MainActivity extends Activity {

    private static final String TAG = "FocusFlowKiosk";
    private static final String KIOSK_URL = BuildConfig.KIOSK_URL;
    private static final long RETRY_DELAY_MS = 10_000;

    private static final String OFFLINE_HTML =
            "<html><body style='margin:0;background:#000;color:#666;"
            + "font-family:sans-serif;display:flex;align-items:center;"
            + "justify-content:center;height:100vh;font-size:4vw'>"
            + "Connecting to FocusFlow&hellip;</body></html>";

    private FrameLayout root;
    private WebView webView;

    private final Handler handler = new Handler(Looper.getMainLooper());

    private TextToSpeech tts;
    private volatile boolean ttsReady = false;
    private int utteranceId = 0;
    private final Runnable reload = () -> {
        if (webView != null) webView.loadUrl(KIOSK_URL);
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            getWindow().getAttributes().layoutInDisplayCutoutMode =
                    WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        }
        // Hardware volume keys control media volume, which the page's sounds use.
        setVolumeControlStream(AudioManager.STREAM_MUSIC);

        root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);
        setContentView(root);

        // Swallow Back on Android 13+ (predictive-back path).
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    OnBackInvokedDispatcher.PRIORITY_DEFAULT, () -> { });
        }

        tts = new TextToSpeech(this, status -> {
            if (status != TextToSpeech.SUCCESS) {
                Log.w(TAG, "Text-to-speech unavailable (status " + status + ")");
                return;
            }
            int lang = tts.setLanguage(Locale.getDefault());
            if (lang == TextToSpeech.LANG_MISSING_DATA || lang == TextToSpeech.LANG_NOT_SUPPORTED) {
                Log.w(TAG, "No text-to-speech voice for " + Locale.getDefault() + "; using the engine default");
            }
            ttsReady = true;
        });

        createWebView();
        webView.loadUrl(KIOSK_URL);
        hideSystemUi();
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
        String token = SetupLink.token(intent, "kiosk");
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
        String token = SetupLink.tokenFromUri(android.net.Uri.parse(link), "kiosk");
        if (token == null) {
            Toast.makeText(this, "The copied set-up code is for the other FocusFlow app.",
                    Toast.LENGTH_LONG).show();
            return;
        }
        confirmSetup(token, true);
    }

    private void confirmSetup(String token, boolean copied) {
        new AlertDialog.Builder(this)
                .setTitle("Set up FocusFlow")
                .setMessage((copied ? "Set up FocusFlow on this tablet with the code you copied?"
                        : "Use this set-up code on this tablet?")
                        + " It replaces the key this tablet uses now.")
                .setPositiveButton("Set up", (d, w) -> applySetup(token, copied))
                .setNegativeButton("Cancel", null)
                .show();
    }

    /** Check the code with the server, then reload the page with it. */
    private void applySetup(String token, boolean copied) {
        Toast.makeText(this, "Checking the set-up code\u2026", Toast.LENGTH_SHORT).show();
        new Thread(() -> {
            String[] error = new String[1];
            int status = SetupLink.check(KIOSK_URL, token, error);
            runOnUiThread(() -> {
                if (isFinishing() || webView == null) return;
                if (status == 200) {
                    if (copied) SetupLink.clearClipboard(this);
                    webView.loadUrl(SetupLink.pageUrl(KIOSK_URL, "/", token));
                    Toast.makeText(this, "FocusFlow is set up on this tablet.", Toast.LENGTH_LONG).show();
                } else {
                    Log.w(TAG, "Set-up code not accepted: " + status + " " + error[0]);
                    new AlertDialog.Builder(this)
                            .setTitle("Couldn't set up FocusFlow")
                            .setMessage(SetupLink.problem(status, KIOSK_URL, error[0]))
                            .setPositiveButton("OK", null)
                            .show();
                }
            });
        }, "focusflow-setup").start();
    }

    /**
     * Speech for the page: window.FocusFlowKiosk.speak(text) queues text,
     * speakNow(text) drops anything queued and says it straight away.
     * Called on a WebView background thread; TextToSpeech is thread-safe.
     */
    private class SpeechBridge {
        @JavascriptInterface
        public void speak(String text) { say(text, TextToSpeech.QUEUE_ADD); }

        @JavascriptInterface
        public void speakNow(String text) { say(text, TextToSpeech.QUEUE_FLUSH); }

        @JavascriptInterface
        public boolean isReady() { return ttsReady; }
    }

    private void say(String text, int mode) {
        TextToSpeech engine = tts;  // may be cleared by onDestroy on another thread
        if (!ttsReady || engine == null || text == null || text.isEmpty()) return;
        if (text.length() > 500) text = text.substring(0, 500);
        engine.speak(text, mode, null, "ff-" + (utteranceId++));
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void createWebView() {
        webView = new WebView(this);
        webView.setBackgroundColor(Color.BLACK);

        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);                    // localStorage
        s.setMediaPlaybackRequiresUserGesture(false);    // sounds play unprompted
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setDisplayZoomControls(false);
        s.setUseWideViewPort(true);
        s.setLoadWithOverviewMode(true);

        webView.setOverScrollMode(View.OVER_SCROLL_NEVER);
        webView.setHapticFeedbackEnabled(false);
        webView.setLongClickable(false);
        webView.setOnLongClickListener(v -> true);       // no text-select popups

        webView.addJavascriptInterface(new SpeechBridge(), "FocusFlowKiosk");
        webView.setWebViewClient(new KioskClient());
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onConsoleMessage(ConsoleMessage m) {
                Log.d(TAG, "console: " + m.message()
                        + " (" + m.sourceId() + ":" + m.lineNumber() + ")");
                return true;
            }
        });

        root.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));
    }

    private void showOfflineAndRetry(String reason) {
        Log.w(TAG, "Page load failed (" + reason + "); retrying in "
                + RETRY_DELAY_MS / 1000 + "s");
        webView.loadDataWithBaseURL(null, OFFLINE_HTML, "text/html", "utf-8", null);
        handler.removeCallbacks(reload);
        handler.postDelayed(reload, RETRY_DELAY_MS);
    }

    private class KioskClient extends WebViewClient {
        // On API 23+ the default newer onReceivedError forwards main-frame
        // errors here, so this one override covers every Android version.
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
            if (CaTrust.acceptable(MainActivity.this, error, Uri.parse(KIOSK_URL))) {
                handler.proceed();
            } else {
                Log.w(TAG, "Certificate refused: " + error);
                handler.cancel();
                showOfflineAndRetry("certificate not trusted");
            }
        }

        // If the WebView renderer crashes, rebuild it rather than letting the
        // whole app die.
        @Override
        public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
            Log.e(TAG, "WebView renderer gone; recreating");
            root.removeView(view);
            view.destroy();
            if (view == webView) {
                createWebView();
                webView.loadUrl(KIOSK_URL);
            }
            return true;
        }
    }

    // --- Full screen -------------------------------------------------------

    @SuppressWarnings("deprecation")
    private void hideSystemUi() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            getWindow().setDecorFitsSystemWindows(false);
            WindowInsetsController c = getWindow().getInsetsController();
            if (c != null) {
                c.hide(WindowInsets.Type.systemBars());
                c.setSystemBarsBehavior(
                        WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            }
        } else {
            getWindow().getDecorView().setSystemUiVisibility(
                    View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    | View.SYSTEM_UI_FLAG_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                    | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN);
        }
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            hideSystemUi();
            checkClipboard();
        }
    }

    // --- Lifecycle ---------------------------------------------------------

    @Override
    protected void onResume() {
        super.onResume();
        if (webView != null) {
            webView.onResume();
            webView.resumeTimers();
        }
        hideSystemUi();
    }

    @Override
    protected void onPause() {
        if (webView != null) {
            webView.onPause();
            webView.pauseTimers();
        }
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacksAndMessages(null);
        if (tts != null) {
            tts.shutdown();
            tts = null;
            ttsReady = false;
        }
        if (webView != null) {
            root.removeView(webView);
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }

    // Kiosk: Back does nothing (Android 12 and older).
    @Override
    @SuppressLint("MissingSuperCall")
    @SuppressWarnings("deprecation")
    public void onBackPressed() { }
}
