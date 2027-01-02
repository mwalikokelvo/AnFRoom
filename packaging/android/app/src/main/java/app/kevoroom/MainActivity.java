package app.kevoroom;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipDescription;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PersistableBundle;
import android.view.Gravity;
import android.view.View;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebResourceRequest;
import android.webkit.WebViewClient;
import android.webkit.WebChromeClient;
import android.webkit.ValueCallback;
import android.webkit.JavascriptInterface;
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
import android.widget.Toast;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.IOException;
import java.net.URL;

/**
 * AnFRoom for Android: a real on-device room host, not a bookmark.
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
    private String pendingBootstrapCode;
    private long bootstrapClipboardExpiryAt;

    @Override
    protected void onResume() {
        super.onResume();
        // Android 10+ blocks clipboard reads while unfocused, so
        // the 2-minute handler may have missed; re-check here.
        clearBootstrapClipboardIfExpired();
    }

    private void clearBootstrapClipboardIfExpired() {
        if (pendingBootstrapCode == null
                || System.currentTimeMillis()
                        < bootstrapClipboardExpiryAt) return;
        ClipboardManager cb = (ClipboardManager)
                getSystemService(Context.CLIPBOARD_SERVICE);
        if (cb == null || !cb.hasPrimaryClip()) return;
        ClipData clip = cb.getPrimaryClip();
        if (clip == null || clip.getItemCount() == 0
                || !pendingBootstrapCode.equals(String.valueOf(
                        clip.getItemAt(0).getText()))) {
            pendingBootstrapCode = null;
            return;
        }
        if (Build.VERSION.SDK_INT >= 28) {
            cb.clearPrimaryClip();
        } else {
            cb.setPrimaryClip(ClipData.newPlainText("", ""));
        }
        pendingBootstrapCode = null;
    }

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
                        if (in == null) {
                            toast("Shared file could not be read: " + name);
                            continue;
                        }
                        byte[] chunk = new byte[65536];
                        int n;
                        while ((n = in.read(chunk)) > 0) {
                            buf.write(chunk, 0, n);
                            if (buf.size() > 25 * 1024 * 1024) break;
                        }
                    }
                    if (buf.size() > 25 * 1024 * 1024) {
                        toast("Shared file over the 25 MB intake "
                              + "limit: " + name);
                        continue;
                    }
                    if (buf.size() == 0) {
                        toast("Shared file was empty: " + name);
                        continue;
                    }
                    String b64 = Base64.encodeToString(
                        buf.toByteArray(), Base64.NO_WRAP);
                    final String quoted = JSONObject.quote(name);
                    runOnUiThread(() -> {
                        web.evaluateJavascript(
                            "window.anfIntakeShared&&window.anfIntakeShared("
                            + quoted + ",'',false)", null);
                        for (int i = 0; i < b64.length(); i += 200000) {
                            String part = b64.substring(
                                i, Math.min(b64.length(), i + 200000));
                            web.evaluateJavascript(
                                "window.anfIntakeShared&&window.anfIntakeShared("
                                + "'','" + part + "',false)", null);
                        }
                        web.evaluateJavascript(
                            "window.anfIntakeShared&&window.anfIntakeShared("
                            + "'','',true)", null);
                    });
                } catch (Exception e) {
                    toast("Shared file could not be read; "
                          + "use the picker in the room instead.");
                }
            }
        }).start();
    }

    private void toast(String msg) {
        runOnUiThread(() -> Toast.makeText(
            this, msg, Toast.LENGTH_LONG).show());
    }

    private String displayName(Uri uri) {
        try (Cursor c = getContentResolver().query(
                uri, new String[]{OpenableColumns.DISPLAY_NAME},
                null, null, null)) {
            if (c != null && c.moveToFirst()) {
                String name = c.getString(0);
                if (name != null && !name.isEmpty())
                    return withExtension(name, uri);
            }
        } catch (Exception ignored) { }
        String seg = uri.getLastPathSegment();
        String name = seg != null ? seg : "shared-file";
        return withExtension(name, uri);
    }

    /** A shared file whose display name has no extension would be
     *  refused at intake begin; append one from the resolver type.
     *  Octet-stream stays bare: the page sniffs magic bytes. */
    private String withExtension(String name, Uri uri) {
        String base = name.replaceAll(".*/", "");
        if (base.contains(".")) return name;
        String type = null;
        try { type = getContentResolver().getType(uri); }
        catch (Exception ignored) { }
        if (type == null) return name;
        String ext;
        switch (type) {
            case "application/pdf": ext = ".pdf"; break;
            case "application/epub+zip": ext = ".epub"; break;
            case "application/x-mobipocket-ebook": ext = ".mobi"; break;
            case "application/rtf":
            case "text/rtf": ext = ".rtf"; break;
            case "text/plain": ext = ".txt"; break;
            case "application/x-fictionbook+xml": ext = ".fb2"; break;
            case "application/vnd.amazon.ebook": ext = ".azw3"; break;
            case "application/vnd.openxmlformats-officedocument"
                    + ".wordprocessingml.document":
                ext = ".docx"; break;
            case "application/vnd.oasis.opendocument.text":
                ext = ".odt"; break;
            case "text/html": ext = ".html"; break;
            case "text/markdown": ext = ".md"; break;
            case "application/vnd.comicbook+zip": ext = ".cbz"; break;
            case "image/vnd.djvu": ext = ".djvu"; break;
            case "application/zip": ext = ".zip"; break;
            case "audio/mpeg": ext = ".mp3"; break;
            case "audio/mp4":
            case "audio/x-m4a": ext = ".m4a"; break;
            case "audio/ogg": ext = ".ogg"; break;
            case "audio/opus": ext = ".opus"; break;
            case "audio/wav":
            case "audio/x-wav": ext = ".wav"; break;
            case "audio/flac": ext = ".flac"; break;
            case "image/jpeg": ext = ".jpg"; break;
            case "image/png": ext = ".png"; break;
            case "image/webp": ext = ".webp"; break;
            default: return name;
        }
        return name + ext;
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
            String bootstrapCode = null;
            try {
                if (!Python.isStarted()) {
                    Python.start(new AndroidPlatform(this));
                }
                localUrl = Python.getInstance().getModule("roomhost")
                        .callAttr("start", getFilesDir().getAbsolutePath()).toString();
                Object code = Python.getInstance().getModule("roomhost")
                        .callAttr("bootstrap_code");
                if (code != null && !code.toString().isEmpty()
                        && !"None".equals(code.toString())) {
                    bootstrapCode = code.toString();
                }
                if (!isBoundLocalUrl(localUrl)) {
                    throw new IOException("invalid bound room URL");
                }
            } catch (Exception e) {
                error = String.valueOf(e.getMessage());
            }
            final String failure = error;
            final String boundUrl = localUrl;
            final String firstRunCode = bootstrapCode;
            runOnUiThread(() -> {
                if (generation != localGeneration || isFinishing() || isDestroyed()) return;
                if (failure == null) {
                    showWeb(boundUrl);
                    if (firstRunCode != null) {
                        showBootstrapCode(firstRunCode);
                    }
                } else {
                    showMessage("Your room could not start on this "
                            + "phone. Close other apps that may be "
                            + "using it, then tap Retry.");
                    new AlertDialog.Builder(MainActivity.this)
                            .setTitle("Room could not start")
                            .setMessage("Something else on this phone "
                                    + "is using the room's port, or "
                                    + "the room needs a fresh start. "
                                    + "Your room data is kept.")
                            .setPositiveButton("Retry",
                                    (dialog, which) -> showLocal())
                            .setNegativeButton("Close",
                                    (dialog, which) -> finish())
                            .show();
                }
            });
        }).start();
    }

    /** First-run code as selectable in-app text with a Copy
     *  button: a 32-character code in a toast cannot be read
     *  back accurately or copied into the first-run form.
     *  Shown only while no owner exists; the server clears the
     *  in-process code the moment it burns. Device proof of
     *  this dialog is still owed (UNVERIFIED). */
    private void showBootstrapCode(String code) {
        TextView view = new TextView(this);
        view.setText(code);
        view.setTextIsSelectable(true);
        view.setTextSize(18);
        view.setPadding(48, 32, 48, 32);
        new AlertDialog.Builder(this)
                .setTitle("First run: bootstrap code")
                .setMessage("No owner yet. Copy this one-time code "
                        + "into the first-run form. It burns on "
                        + "first use; restarting the app replaces it. "
                        + "A copied code clears itself from the "
                        + "clipboard after 2 minutes if still there; "
                        + "paste promptly.")
                .setView(view)
                .setPositiveButton("Copy code", (dialog, which) -> {
                    ClipboardManager clipboard = (ClipboardManager)
                            getSystemService(Context.CLIPBOARD_SERVICE);
                    if (clipboard == null) {
                        toast("Copy unavailable; type the code "
                                + "from the dialog.");
                        return;
                    }
                    ClipData clip = ClipData.newPlainText(
                            "bootstrap code", code);
                    if (Build.VERSION.SDK_INT >= 33) {
                        PersistableBundle extras =
                                new PersistableBundle();
                        extras.putBoolean(ClipDescription
                                .EXTRA_IS_SENSITIVE, true);
                        clip.getDescription().setExtras(extras);
                    }
                    clipboard.setPrimaryClip(clip);
                    pendingBootstrapCode = code;
                    bootstrapClipboardExpiryAt =
                            System.currentTimeMillis() + 120_000;
                    toast("Bootstrap code copied; clipboard "
                            + "clears in 2 minutes.");
                    // Expiry: clear only if clipboard still holds
                    // this code, never clobber a later copy.
                    // onResume re-checks if unfocused at expiry.
                    new Handler(Looper.getMainLooper()).postDelayed(
                            this::clearBootstrapClipboardIfExpired,
                            120_000);
                })
                .setNegativeButton("Close", null)
                .show()
                .setOnDismissListener(
                        dialog -> view.setText(""));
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
        title.setText("AnFRoom");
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
        // Deliberate guard, kept false: the chooser below returns
        // user-picked URIs through the callback; the WebView itself
        // never needs blanket content:// access. Device proof of the
        // chooser read path is still owed (see INTAKE.md).
        settings.setAllowContentAccess(false);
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
                    "application/x-mobipocket-ebook",
                    "application/vnd.amazon.ebook", "application/rtf",
                    "text/plain", "text/rtf", "text/html",
                    "text/markdown",
                    "application/x-fictionbook+xml",
                    "application/vnd.openxmlformats-officedocument"
                        + ".wordprocessingml.document",
                    "application/vnd.oasis.opendocument.text",
                    "application/vnd.comicbook+zip", "image/vnd.djvu",
                    "application/zip", "audio/mpeg", "audio/mp4",
                    "audio/x-m4a", "audio/ogg", "audio/opus",
                    "audio/wav", "audio/x-wav", "audio/flac",
                    "image/jpeg", "image/png", "image/webp",
                    // MOBI/FB2 commonly report as octet-stream.
                    "application/octet-stream"});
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
        // In-app downloads (Dec 28 rule): blob exports and the
        // downloaded update never leave for a browser. The shell is
        // pinned to the room origin above, so this bridge is only
        // reachable by the room's own pages.
        // Bridge only for the on-device room: a remote HTTPS room
        // must never reach the installer or Downloads writer.
        final boolean localRoom = isBoundLocalUrl(url);
        if (localRoom) {
            web.addJavascriptInterface(new DownloadBridge(),
                    "AnFRoomNative");
        }
        web.setDownloadListener((downloadUrl, userAgent, disposition, mime,
                                 length) -> {
            String name = "anfroom-download";
            if (disposition != null) {
                java.util.regex.Matcher m = java.util.regex.Pattern
                        .compile("filename=\"?([^\";]+)\"?")
                        .matcher(disposition);
                if (m.find()) name = m.group(1);
            }
            if (localRoom && downloadUrl != null && downloadUrl.startsWith("blob:")) {
                String safeName = name.replaceAll(
                        "[^A-Za-z0-9._+ -]", "_");
                web.evaluateJavascript(
                    "fetch('" + downloadUrl + "').then(r=>r.blob()).then(b=>{"
                    + "const fr=new FileReader();"
                    + "fr.onload=()=>AnFRoomNative.saveBase64('"
                    + safeName + "',fr.result);"
                    + "fr.readAsDataURL(b);})"
                    + ".catch(e=>AnFRoomNative.saveFailed(String(e)))",
                    null);
            } else {
                Toast.makeText(this,
                    "Download stayed in the app; use Save a copy.",
                    Toast.LENGTH_LONG).show();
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

    /** Bridge for in-app downloads: save blob exports to Downloads,
     *  and hand a verified downloaded APK to the OS installer.
     *  Names are basenames only; install never happens silently —
     *  Android always shows its confirmation prompt. */
    public class DownloadBridge {
        @JavascriptInterface
        public void saveFailed(String message) {
            runOnUiThread(() -> Toast.makeText(MainActivity.this,
                    "Save failed: " + message, Toast.LENGTH_LONG).show());
        }

        @JavascriptInterface
        public void saveBase64(String name, String dataUrl) {
            try {
                String safe = new java.io.File(name == null
                        ? "anfroom-download" : name).getName()
                        .replaceAll("[^A-Za-z0-9._+-]", "_");
                int comma = dataUrl == null ? -1 : dataUrl.indexOf(',');
                if (comma < 0 || dataUrl.length() > 36_000_000) {
                    throw new IllegalArgumentException(
                            "file too large to save this way");
                }
                byte[] bytes = Base64.decode(
                        dataUrl.substring(comma + 1), Base64.DEFAULT);
                if (android.os.Build.VERSION.SDK_INT >= 29) {
                    android.content.ContentValues values =
                            new android.content.ContentValues();
                    values.put(android.provider.MediaStore.Downloads
                            .DISPLAY_NAME, safe);
                    Uri uri = getContentResolver().insert(
                            android.provider.MediaStore.Downloads
                                    .EXTERNAL_CONTENT_URI, values);
                    if (uri == null) throw new IOException("no Downloads");
                    try (java.io.OutputStream out =
                                 getContentResolver()
                                         .openOutputStream(uri)) {
                        out.write(bytes);
                    }
                } else {
                    java.io.File dir = getExternalFilesDir(
                            android.os.Environment.DIRECTORY_DOWNLOADS);
                    try (java.io.FileOutputStream out =
                                 new java.io.FileOutputStream(
                                         new java.io.File(dir, safe))) {
                        out.write(bytes);
                    }
                }
                runOnUiThread(() -> Toast.makeText(MainActivity.this,
                        "Saved " + safe + " to Downloads",
                        Toast.LENGTH_LONG).show());
            } catch (Exception e) {
                saveFailed(String.valueOf(e.getMessage()));
            }
        }

        @JavascriptInterface
        public String installUpdate(String name) {
            if (name == null || !name.matches(
                    "[A-Za-z0-9][A-Za-z0-9._+-]{0,119}\\.apk")
                    || name.contains("..")) {
                return "That update file cannot be installed.";
            }
            java.io.File file = new java.io.File(
                    new java.io.File(getFilesDir(), "downloads"), name);
            if (!file.isFile()) {
                return "Downloaded update not found; download it again.";
            }
            if (android.os.Build.VERSION.SDK_INT >= 26
                    && !getPackageManager().canRequestPackageInstalls()) {
                Intent settings = new Intent(
                        android.provider.Settings
                                .ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.parse("package:" + getPackageName()));
                runOnUiThread(() -> startActivity(settings));
                return "Android needs your permission to install "
                        + "updates from AnFRoom. Allow it, come back, "
                        + "and tap Install update again.";
            }
            Uri uri = Uri.parse("content://app.kevoroom.downloads/"
                    + Uri.encode(name));
            Intent install = new Intent(Intent.ACTION_VIEW);
            install.setDataAndType(uri,
                    "application/vnd.android.package-archive");
            install.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION
                    | Intent.FLAG_ACTIVITY_NEW_TASK);
            runOnUiThread(() -> startActivity(install));
            return "";
        }
    }
}
