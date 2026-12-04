package com.focusflow.admin;

import android.content.Context;
import android.content.SharedPreferences;

/** The few settings the app keeps: the API key and whether it's watching. */
final class Prefs {
    private static final String FILE = "focusflow";
    private static final String KEY_API_KEY = "api_key";
    private static final String KEY_WATCHING = "watching";
    private static final String KEY_ASKED_BATTERY = "asked_battery";

    private Prefs() { }

    private static SharedPreferences prefs(Context c) {
        return c.getApplicationContext().getSharedPreferences(FILE, Context.MODE_PRIVATE);
    }

    static String apiKey(Context c) { return prefs(c).getString(KEY_API_KEY, ""); }

    static void setApiKey(Context c, String key) {
        prefs(c).edit().putString(KEY_API_KEY, key == null ? "" : key.trim()).apply();
    }

    /** On unless the parent tapped "Stop watching"; opening the app turns it back on. */
    static boolean watching(Context c) { return prefs(c).getBoolean(KEY_WATCHING, true); }

    static void setWatching(Context c, boolean on) {
        prefs(c).edit().putBoolean(KEY_WATCHING, on).apply();
    }

    static boolean askedBattery(Context c) { return prefs(c).getBoolean(KEY_ASKED_BATTERY, false); }

    static void setAskedBattery(Context c) {
        prefs(c).edit().putBoolean(KEY_ASKED_BATTERY, true).apply();
    }
}
