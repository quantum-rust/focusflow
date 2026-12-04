package com.focusflow.admin;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.graphics.drawable.Icon;

/** Notification channels and the notifications the app posts. */
final class Notices {
    static final String CH_TIMES_UP = "times_up";
    static final String CH_STARTED = "started";
    static final String CH_WATCHING = "watching";

    static final int WATCHING_ID = 1;

    private Notices() { }

    static void createChannels(Context c) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        NotificationChannel up = new NotificationChannel(CH_TIMES_UP,
                "Time's up", NotificationManager.IMPORTANCE_HIGH);
        up.setDescription("A task's time has run out and needs a parent to confirm it.");
        NotificationChannel started = new NotificationChannel(CH_STARTED,
                "Task started", NotificationManager.IMPORTANCE_DEFAULT);
        started.setDescription("A child's task has just started.");
        NotificationChannel watching = new NotificationChannel(CH_WATCHING,
                "Watching", NotificationManager.IMPORTANCE_MIN);
        watching.setDescription("Shown while the app is checking FocusFlow for tasks.");
        watching.setShowBadge(false);
        nm.createNotificationChannel(up);
        nm.createNotificationChannel(started);
        nm.createNotificationChannel(watching);
    }

    /** One notification per task, so "time's up" replaces "started". */
    static int idFor(String person, String task, long startMs) {
        return (person + "|" + task + "|" + startMs).hashCode() | 0x10000;
    }

    static PendingIntent openApp(Context c) {
        Intent i = new Intent(c, MainActivity.class)
                .setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        return PendingIntent.getActivity(c, 0, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private static Notification.Action action(Context c, int id, String person, String task,
                                              String what, String label, int icon) {
        Intent i = new Intent(c, ActionReceiver.class)
                .setAction(ActionReceiver.ACTION_RESOLVE)
                .putExtra(ActionReceiver.EXTRA_ID, id)
                .putExtra(ActionReceiver.EXTRA_PERSON, person)
                .putExtra(ActionReceiver.EXTRA_TASK, task)
                .putExtra(ActionReceiver.EXTRA_WHAT, what);
        // A distinct request code per task and button keeps the intents apart.
        int code = id * 2 + ("missed".equals(what) ? 1 : 0);
        PendingIntent pi = PendingIntent.getBroadcast(c, code, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Action.Builder(Icon.createWithResource(c, icon), label, pi).build();
    }

    static String display(String person) { return person.replace('_', ' '); }

    static void timesUp(Context c, String person, String task, long startMs) {
        int id = idFor(person, task, startMs);
        Notification n = new Notification.Builder(c, CH_TIMES_UP)
                .setSmallIcon(android.R.drawable.ic_popup_reminder)
                .setContentTitle(display(person) + ": " + task + " — time's up")
                .setContentText("Did " + display(person) + " finish " + task + "?")
                .setCategory(Notification.CATEGORY_REMINDER)
                .setContentIntent(openApp(c))
                .setAutoCancel(true)
                .addAction(action(c, id, person, task, "complete", "Complete",
                        android.R.drawable.checkbox_on_background))
                .addAction(action(c, id, person, task, "missed", "Missed",
                        android.R.drawable.ic_delete))
                .build();
        c.getSystemService(NotificationManager.class).notify(id, n);
    }

    static void started(Context c, String person, String task, long startMs,
                        String start, int minutes) {
        int id = idFor(person, task, startMs);
        Notification n = new Notification.Builder(c, CH_STARTED)
                .setSmallIcon(android.R.drawable.ic_popup_reminder)
                .setContentTitle(display(person) + ": " + task + " started")
                .setContentText(start + " · " + minutes + " minutes")
                .setCategory(Notification.CATEGORY_EVENT)
                .setContentIntent(openApp(c))
                .setAutoCancel(true)
                // Finished early: the parent can confirm it straight away.
                .addAction(action(c, id, person, task, "complete", "Complete",
                        android.R.drawable.checkbox_on_background))
                .build();
        c.getSystemService(NotificationManager.class).notify(id, n);
    }

    /** Replaces a task's notification with a short result, gone after a few seconds. */
    static void result(Context c, int id, String text, boolean failed) {
        Notification.Builder b = new Notification.Builder(c, failed ? CH_TIMES_UP : CH_STARTED)
                .setSmallIcon(android.R.drawable.ic_popup_reminder)
                .setContentTitle(text)
                .setContentIntent(openApp(c))
                .setAutoCancel(true)
                .setOnlyAlertOnce(true);
        if (failed) {
            b.setContentText("Open FocusFlow Admin to resolve it.");
        } else {
            b.setTimeoutAfter(5_000);
        }
        c.getSystemService(NotificationManager.class).notify(id, b.build());
    }

    static void cancel(Context c, int id) {
        c.getSystemService(NotificationManager.class).cancel(id);
    }

    static Notification watching(Context c, String status) {
        Intent stop = new Intent(c, WatchService.class).setAction(WatchService.ACTION_STOP);
        PendingIntent stopPi = PendingIntent.getService(c, 1, stop,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(c, CH_WATCHING)
                .setSmallIcon(android.R.drawable.ic_popup_reminder)
                .setContentTitle("Watching FocusFlow tasks")
                .setContentText(status)
                .setContentIntent(openApp(c))
                .setOngoing(true)
                .setShowWhen(false)
                .addAction(new Notification.Action.Builder(
                        Icon.createWithResource(c, android.R.drawable.ic_media_pause),
                        "Stop watching", stopPi).build())
                .build();
    }
}
