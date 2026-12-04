package com.focusflow.admin;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** The two FocusFlow API calls the app makes itself. Call off the main thread. */
final class Api {
    private static final int TIMEOUT_MS = 5_000;

    /** The server refused the API key (HTTP 401), or there is none. */
    static final class AuthException extends IOException {
        AuthException(String m) { super(m); }
    }

    private Api() { }

    static String base() {
        String url = BuildConfig.SERVER_URL;
        return url.endsWith("/") ? url.substring(0, url.length() - 1) : url;
    }

    /** GET /api/state: one entry per person. */
    static JSONArray state(String key) throws IOException, JSONException {
        return new JSONArray(request("GET", "/api/state", key, null));
    }

    /** POST /api/task/resolve with action "complete" or "missed". */
    static void resolve(String key, String person, String task, String action)
            throws IOException, JSONException {
        JSONObject body = new JSONObject()
                .put("person", person).put("task", task).put("action", action);
        request("POST", "/api/task/resolve", key, body.toString());
    }

    private static String request(String method, String path, String key, String body)
            throws IOException {
        if (key == null || key.isEmpty()) throw new AuthException("No API key");
        HttpURLConnection c = (HttpURLConnection) new URL(base() + path).openConnection();
        try {
            c.setRequestMethod(method);
            c.setConnectTimeout(TIMEOUT_MS);
            c.setReadTimeout(TIMEOUT_MS);
            c.setRequestProperty("Authorization", "Bearer " + key);
            c.setRequestProperty("Accept", "application/json");
            if (body != null) {
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json");
                try (OutputStream out = c.getOutputStream()) {
                    out.write(body.getBytes(StandardCharsets.UTF_8));
                }
            }
            int code = c.getResponseCode();
            if (code == 401) throw new AuthException("API key refused");
            if (code < 200 || code >= 300) throw new IOException("HTTP " + code);
            try (InputStream in = c.getInputStream()) {
                ByteArrayOutputStream buf = new ByteArrayOutputStream();
                byte[] chunk = new byte[8192];
                int n;
                while ((n = in.read(chunk)) > 0) buf.write(chunk, 0, n);
                return buf.toString(StandardCharsets.UTF_8.name());
            }
        } finally {
            c.disconnect();
        }
    }
}
