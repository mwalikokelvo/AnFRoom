package app.kevoroom;

import android.app.Activity;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebResourceRequest;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.IOException;
import java.net.URL;

/**
 * Kevo Room for Android: a real on-device room host, not a bookmark.
 *
 * Default mode runs the room server inside this app (loopback only,
 * private database, empty on first install) and shows it in a
 * WebView. A remote mode can point the same shell at an HTTPS room
 * host the user runs elsewhere. Cleartext is loopback-only (see
 * network_security_config.xml); tokens never cross plain HTTP.
 */
public class MainActivity extends Activity {
    private static final String PREFS = "kevoroom";
    private static final String KEY_REMOTE = "remote_url";
    private WebView web;
    private int localGeneration;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        String remote = getSharedPreferences(PREFS, MODE_PRIVATE)
                .getString(KEY_REMOTE, "");
        if (remote != null && !remote.isEmpty()) {
            showWeb(remote);
        } else {
            showLocal();
        }
    }

    private void showLocal() {
        final int generation = ++localGeneration;
        showMessage("Starting your room on this phone...");
        new Thread(() -> {
            String error = null;
            String localUrl = null;
            try {
                if (!Python.isStarted()) {
                    Python.start(new AndroidPlatform(this));
                }
                localUrl = Python.getInstance().getModule("roomhost")
                        .callAttr("start", getFilesDir().getAbsolutePath()).toString();
                if (!isBoundLocalUrl(localUrl)) {
                    throw new IOException("invalid bound room URL");
                }
            } catch (Exception e) {
                error = String.valueOf(e.getMessage());
            }
            final String failure = error;
            final String boundUrl = localUrl;
            runOnUiThread(() -> {
                if (generation != localGeneration || isFinishing() || isDestroyed()) return;
                if (failure == null) {
                    showWeb(boundUrl);
                } else {
                    showMessage("Room failed to start: " + failure);
                }
            });
        }).start();
    }

    private static boolean isBoundLocalUrl(String value) {
        try {
            URL u = new URL(value);
            return "http".equals(u.getProtocol())
                    && "127.0.0.1".equals(u.getHost())
                    && u.getPort() > 0 && u.getPort() <= 65535
                    && u.getUserInfo() == null && "/".equals(u.getPath())
                    && u.getQuery() == null && u.getRef() == null;
        } catch (Exception e) {
            return false;
        }
    }

    private void showWeb(String url) {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(0xFF0B3D2E);

        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        TextView title = new TextView(this);
        title.setText("Kevo Room");
        title.setTextColor(0xFFE8CF8A);
        title.setTextSize(17);
        title.setPadding(24, 12, 12, 12);
        bar.addView(title, new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
        Button host = new Button(this);
        host.setText("Host");
        host.setOnClickListener(v -> showHostPicker());
        bar.addView(host);
        root.addView(bar);

        web = new WebView(this);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        final String origin = originOf(url);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(
                    WebView view, WebResourceRequest request) {
                // Pin the shell to the chosen room origin; external
                // links do not navigate this token-holding WebView.
                return !originOf(request.getUrl().toString())
                        .equals(origin);
            }
        });
        root.addView(web, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f));
        setContentView(root);
        web.loadUrl(url);
    }

    private void showHostPicker() {
        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(0xFF0B3D2E);
        root.setPadding(48, 64, 48, 48);

        TextView heading = new TextView(this);
        heading.setText("Room host");
        heading.setTextColor(0xFFE8CF8A);
        heading.setTextSize(24);
        root.addView(heading);

        TextView note = new TextView(this);
        note.setText("This phone can host its own room (empty on first "
                + "run, data stays in this app), or connect to an "
                + "HTTPS room host you run on a computer. Plain HTTP "
                + "hosts are refused: tokens must never cross the "
                + "network in cleartext.");
        note.setTextColor(0xFFF7F1E3);
        note.setPadding(0, 24, 0, 24);
        root.addView(note);

        EditText field = new EditText(this);
        field.setHint("https://your-room-host.example");
        field.setText(prefs.getString(KEY_REMOTE, ""));
        field.setTextColor(0xFFF7F1E3);
        field.setHintTextColor(0xFFB9C9BE);
        root.addView(field);

        Button connect = new Button(this);
        connect.setText("Connect to HTTPS host");
        connect.setOnClickListener(v -> {
            String value = field.getText().toString().trim();
            if (isValidHttpsUrl(value)) {
                prefs.edit().putString(KEY_REMOTE, value).apply();
                showWeb(value);
            } else {
                field.setError("HTTPS URL required");
            }
        });
        root.addView(connect);

        Button local = new Button(this);
        local.setText("Use this phone as host");
        local.setOnClickListener(v -> {
            prefs.edit().remove(KEY_REMOTE).apply();
            showLocal();
        });
        root.addView(local);
        setContentView(root);
    }

    private static String originOf(String url) {
        try {
            URL u = new URL(url);
            int port = u.getPort();
            return u.getProtocol() + "://" + u.getHost()
                    + (port >= 0 ? ":" + port : "");
        } catch (Exception e) {
            return "";
        }
    }

    private static boolean isValidHttpsUrl(String value) {
        try {
            URL u = new URL(value);
            return "https".equals(u.getProtocol())
                    && u.getHost() != null && !u.getHost().isEmpty();
        } catch (Exception e) {
            return false;
        }
    }

    private void showMessage(String text) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextColor(0xFFE8CF8A);
        view.setTextSize(18);
        view.setGravity(Gravity.CENTER);
        view.setBackgroundColor(0xFF0B3D2E);
        setContentView(view);
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }
}
