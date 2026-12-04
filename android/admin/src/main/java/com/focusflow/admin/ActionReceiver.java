package com.focusflow.admin;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;

/** Handles the Complete / Missed buttons on task notifications. */
public class ActionReceiver extends BroadcastReceiver {
    static final String ACTION_RESOLVE = "com.focusflow.admin.RESOLVE";
    static final String EXTRA_ID = "id";
    static final String EXTRA_PERSON = "person";
    static final String EXTRA_TASK = "task";
    static final String EXTRA_WHAT = "what";

    @Override
    public void onReceive(Context context, Intent intent) {
        if (!ACTION_RESOLVE.equals(intent.getAction())) return;
        final Context c = context.getApplicationContext();
        final int id = intent.getIntExtra(EXTRA_ID, 0);
        final String person = intent.getStringExtra(EXTRA_PERSON);
        final String task = intent.getStringExtra(EXTRA_TASK);
        final String what = intent.getStringExtra(EXTRA_WHAT);
        if (person == null || task == null
                || !("complete".equals(what) || "missed".equals(what))) return;

        // The network call can't run on the main thread; goAsync keeps the
        // receiver alive until it's done.
        final PendingResult result = goAsync();
        new Thread(() -> {
            String who = Notices.display(person);
            try {
                Api.resolve(Prefs.apiKey(c), person, task, what);
                Notices.result(c, id, who + ": " + task + " marked "
                        + ("complete".equals(what) ? "complete" : "missed"), false);
                WatchService.start(c, true);
            } catch (Api.AuthException e) {
                Notices.result(c, id, "Couldn't mark " + task + ": API key refused", true);
            } catch (Exception e) {
                Log.w("FocusFlowAdmin", "Resolve failed: " + e);
                Notices.result(c, id, "Couldn't reach FocusFlow to mark " + task, true);
            } finally {
                result.finish();
            }
        }, "focusflow-resolve").start();
    }
}
