package com.focusflow.kiosk;

import android.content.Context;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Build;
import android.util.Log;

import java.io.InputStream;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.util.Collection;

/**
 * Back-up check for the WebView: some WebView versions don't apply the
 * app's network security config (which trusts the bundled FocusFlow CA)
 * to web pages. When a page load fails only because the certificate isn't
 * trusted, accept it if a bundled CA certificate signed it, it's in date,
 * and it's for the FocusFlow server. Anything else is still refused.
 */
final class CaTrust {
    private static final String TAG = "FocusFlowCa";

    private CaTrust() { }

    static boolean acceptable(Context c, SslError error, Uri server) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return false;
        if (error.getPrimaryError() != SslError.SSL_UNTRUSTED) return false;
        Uri u = Uri.parse(error.getUrl());
        if (!server.getHost().equalsIgnoreCase(String.valueOf(u.getHost()))
                || server.getPort() != u.getPort()) return false;
        X509Certificate leaf = error.getCertificate().getX509Certificate();
        int id = c.getResources().getIdentifier("focusflow_ca", "raw", c.getPackageName());
        if (leaf == null || id == 0) return false;
        try (InputStream in = c.getResources().openRawResource(id)) {
            leaf.checkValidity();
            Collection<? extends Certificate> cas =
                    CertificateFactory.getInstance("X.509").generateCertificates(in);
            for (Certificate ca : cas) {
                try {
                    leaf.verify(ca.getPublicKey());
                    return true;
                } catch (Exception notThisOne) {
                    // try the next certificate in the file
                }
            }
        } catch (Exception e) {
            Log.w(TAG, "Certificate check failed: " + e);
        }
        return false;
    }
}
