package com.focusflow.admin;

import android.app.NotificationManager;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.util.Log;

import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Checks the FocusFlow server every few seconds and notifies the parent
 * when a task starts or runs out of time. It runs as a foreground service
 * (with a quiet "Watching" notification) so Android keeps it alive. It only
 * works where the server can be reached, normally on home Wi-Fi.
 */
public class WatchService extends Service {

    static final String ACTION_STOP = "com.focusflow.admin.STOP";
    /** Check now, e.g. after the API key changed or a task was resolved. */
    static final String ACTION_POKE = "com.focusflow.admin.POKE";

    private static final String TAG = "FocusFlowAdmin";
    private static final long POLL_MS = 10_000;
    private static final long SLOW_POLL_MS = 60_000;   // server unreachable or no key
    private static final int SLOW_AFTER_FAILURES = 3;

    private HandlerThread thread;
    private Handler handler;
    private final Runnable poll = this::poll;

    /** Tasks currently active / overdue, as notification ids. Null until the first check. */
    private Set<Integer> activeIds = null;
    private Set<Integer> overdueIds = null;
    private int failures = 0;
    private String status = "";

    /** Start (or nudge) the watcher if the parent hasn't turned it off. */
    static void start(Context c, boolean poke) {
        if (!Prefs.watching(c)) return;
        Intent i = new Intent(c, WatchService.class);
        if (poke) i.setAction(ACTION_POKE);
        try {
            c.startForegroundService(i);
        } catch (RuntimeException e) {
            // Android 12+ refuses to start it from the background in some
            // cases; it starts next time the app is opened.
            Log.w(TAG, "Couldn't start watching: " + e);
        }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        Notices.createChannels(this);
        goForeground("Starting…");
        thread = new HandlerThread("focusflow-watch");
        thread.start();
        handler = new Handler(thread.getLooper());
    }

    private void goForeground(String text) {
        status = text;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startForeground(Notices.WATCHING_ID, Notices.watching(this, text),
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        } else {
            startForeground(Notices.WATCHING_ID, Notices.watching(this, text));
        }
    }

    private void setStatus(String text) {
        if (text.equals(status)) return;
        status = text;
        getSystemService(NotificationManager.class)
                .notify(Notices.WATCHING_ID, Notices.watching(this, text));
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            Prefs.setWatching(this, false);
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf();
            return START_NOT_STICKY;
        }
        handler.removeCallbacks(poll);
        handler.post(poll);
        return START_STICKY;
    }

    private void poll() {
        long next = POLL_MS;
        try {
            JSONArray people = Api.state(Prefs.apiKey(this));
            check(people);
            failures = 0;
            setStatus("Connected to FocusFlow");
        } catch (Api.AuthException e) {
            next = SLOW_POLL_MS;
            setStatus("API key needed: open FocusFlow Admin and enter it");
        } catch (Exception e) {
            failures++;
            if (failures >= SLOW_AFTER_FAILURES) next = SLOW_POLL_MS;
            setStatus("Can't reach FocusFlow (not on home Wi-Fi?)");
            Log.d(TAG, "Check failed: " + e);
        }
        handler.postDelayed(poll, next);
    }

    /**
     * Compare with the last check: notify for tasks that have just started
     * or just run out of time, and clear notifications for tasks a parent
     * has resolved elsewhere.
     */
    private void check(JSONArray people) throws org.json.JSONException {
        boolean first = activeIds == null;
        Set<Integer> active = new HashSet<>();
        Set<Integer> overdue = new HashSet<>();
        Map<Integer, Runnable> startedNow = new HashMap<>();
        Map<Integer, Runnable> overdueNow = new HashMap<>();

        for (int i = 0; i < people.length(); i++) {
            JSONObject p = people.getJSONObject(i);
            String person = p.getString("person");

            JSONObject at = p.optJSONObject("active_task");
            if (at != null) {
                String task = at.getString("task");
                long startMs = at.getLong("start_ms");
                String start = at.optString("start", "");
                int minutes = at.optInt("duration_min", 0);
                int id = Notices.idFor(person, task, startMs);
                active.add(id);
                startedNow.put(id, () -> Notices.started(this, person, task, startMs, start, minutes));
            }

            JSONObject att = p.optJSONObject("attention_task");
            if (att != null && "overtime".equals(p.optString("attention_state"))) {
                String task = att.getString("task");
                long startMs = att.getLong("start_ms");
                int id = Notices.idFor(person, task, startMs);
                overdue.add(id);
                overdueNow.put(id, () -> Notices.timesUp(this, person, task, startMs));
            }
        }

        if (!first) {
            // Resolved or moved on: clear notifications that no longer apply.
            for (int id : activeIds) {
                if (!active.contains(id) && !overdue.contains(id)) Notices.cancel(this, id);
            }
            for (int id : overdueIds) {
                if (!overdue.contains(id)) Notices.cancel(this, id);
            }
            for (Map.Entry<Integer, Runnable> e : startedNow.entrySet()) {
                if (!activeIds.contains(e.getKey())) e.getValue().run();
            }
        }
        // Overdue tasks need a parent, so they are notified on the first check
        // too (after a reboot or opening the app); tasks that merely started
        // aren't.
        for (Map.Entry<Integer, Runnable> e : overdueNow.entrySet()) {
            if (first || !overdueIds.contains(e.getKey())) e.getValue().run();
        }

        activeIds = active;
        overdueIds = overdue;
    }

    @Override
    public void onDestroy() {
        if (handler != null) handler.removeCallbacksAndMessages(null);
        if (thread != null) thread.quitSafely();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) { return null; }
}
