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
import android.webkit.WebChromeClient;
import android.webkit.ValueCallback;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.provider.OpenableColumns;
import android.util.Base64;
import org.json.JSONObject;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.ArrayList;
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
    private ValueCallback<Uri[]> fileCallback;
    private static final int FILE_PICK = 41;
    private final ArrayList<Uri> pendingShared = new ArrayList<>();
    private int localGeneration;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        collectShared(getIntent());
        String remote = getSharedPreferences(PREFS, MODE_PRIVATE)
                .getString(KEY_REMOTE, "");
        if (remote != null && !remote.isEmpty()) {
            showWeb(remote);
        } else {
            showLocal();
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        collectShared(intent);
        deliverShared();
    }

    private void collectShared(Intent intent) {
        if (intent == null) return;
        String action = intent.getAction();
        if (Intent.ACTION_SEND.equals(action)) {
            Uri uri = intent.getParcelableExtra(Intent.EXTRA_STREAM);
            if (uri != null) pendingShared.add(uri);
        } else if (Intent.ACTION_SEND_MULTIPLE.equals(action)) {
            ArrayList<Uri> uris =
                intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
            if (uris != null) pendingShared.addAll(uris);
        }
    }

    /** Stream shared files into the intake queue as base64 pieces.
     *  Name is JSON-quoted; base64 needs no escaping. 25 MB cap
     *  matches the server intake limit. */
    private void deliverShared() {
        if (web == null || pendingShared.isEmpty()) return;
        final ArrayList<Uri> uris = new ArrayList<>(pendingShared);
        pendingShared.clear();
        new Thread(() -> {
            for (Uri uri : uris) {
                try {
                    String name = displayName(uri);
                    ByteArrayOutputStream buf = new ByteArrayOutputStream();
                    try (InputStream in =
                             getContentResolver().openInputStream(uri)) {
                        if (in == null) continue;
                        byte[] chunk = new byte[65536];
                        int n;
                        while ((n = in.read(chunk)) > 0) {
                            buf.write(chunk, 0, n);
                            if (buf.size() > 25 * 1024 * 1024) break;
                        }
                    }
                    if (buf.size() > 25 * 1024 * 1024) continue;
                    String b64 = Base64.encodeToString(
                        buf.toByteArray(), Base64.NO_WRAP);
                    final String quoted = JSONObject.quote(name);
                    runOnUiThread(() -> {
                        web.evaluateJavascript(
                            "window.kevoIntakeShared&&window.kevoIntakeShared("
                            + quoted + ",'',false)", null);
                        for (int i = 0; i < b64.length(); i += 200000) {
                            String part = b64.substring(
                                i, Math.min(b64.length(), i + 200000));
                            web.evaluateJavascript(
                                "window.kevoIntakeShared&&window.kevoIntakeShared("
                                + "'','" + part + "',false)", null);
                        }
                        web.evaluateJavascript(
                            "window.kevoIntakeShared&&window.kevoIntakeShared("
                            + "'','',true)", null);
                    });
                } catch (Exception ignored) {
                    // Unreadable share: the picker remains available.
                }
            }
        }).start();
    }

    private String displayName(Uri uri) {
        try (Cursor c = getContentResolver().query(
                uri, new String[]{OpenableColumns.DISPLAY_NAME},
                null, null, null)) {
            if (c != null && c.moveToFirst()) {
                String name = c.getString(0);
                if (name != null && !name.isEmpty()) return name;
            }
        } catch (Exception ignored) { }
        String seg = uri.getLastPathSegment();
        return seg != null ? seg : "shared-file";
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != FILE_PICK || fileCallback == null) return;
        Uri[] uris = null;
        if (result == RESULT_OK && data != null) {
            if (data.getClipData() != null) {
                uris = new Uri[data.getClipData().getItemCount()];
                for (int i = 0; i < uris.length; i++)
                    uris[i] = data.getClipData().getItemAt(i).getUri();
            } else if (data.getData() != null) {
                uris = new Uri[]{data.getData()};
            }
        }
        fileCallback.onReceiveValue(uris);
        fileCallback = null;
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
        settings.setAllowContentAccess(true); // user-picked files only, via chooser
        final String origin = originOf(url);
        // Shell pinned to the chosen room origin (client below).
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(
                    WebView view, ValueCallback<Uri[]> callback,
                    FileChooserParams params) {
                if (fileCallback != null)
                    fileCallback.onReceiveValue(null);
                fileCallback = callback;
                Intent pick = new Intent(Intent.ACTION_OPEN_DOCUMENT);
                pick.addCategory(Intent.CATEGORY_OPENABLE);
                pick.setType("*/*");
                pick.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                pick.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{
                    "application/pdf", "application/epub+zip",
                    "application/x-mobipocket-ebook", "application/rtf",
                    "text/plain", "text/rtf",
                    "application/x-fictionbook+xml"});
                try {
                    startActivityForResult(pick, FILE_PICK);
                } catch (Exception e) {
                    fileCallback = null;
                    return false;
                }
                return true;
            }
        });
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageFinished(WebView view, String url) {
                deliverShared();
            }
            @Override
            public boolean shouldOverrideUrlLoading(
                    WebView view, WebResourceRequest request) {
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
