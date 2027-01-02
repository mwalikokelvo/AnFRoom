"""AnFRoom desktop launcher: real app entry for desktop builds.

Starts the room server on loopback only, stores the database in the
user's own data folder (every install starts empty), waits for its own
successful bind, then opens the room in its own native app window
(WebView2/WKWebView/GTK via pywebview) - never a browser tab by
default. --browser is an explicit opt-in; if the native window
cannot open, that is said plainly before any browser fallback.
Closing the app window (or Ctrl+C) stops the room. No account, no cloud, no
telemetry: partners reach this host only through an HTTPS tunnel or
relay the user sets up, exactly as README/HARDENING describe.
"""
import argparse
import json
import os
import sys
import re
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path


def _data_candidates():
    """(current, legacy) data folders. Legacy names are a named
    migration exception: an existing install keeps its data folder
    and database exactly where they are; only fresh installs get
    the current names. Nothing is moved or copied silently."""
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA") or str(Path.home()))
        return base / "AnFRoom", base / "KevoRoom"
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
        return base / "AnFRoom", base / "KevoRoom"
    base = Path(os.environ.get("XDG_DATA_HOME")
                or str(Path.home() / ".local" / "share"))
    return base / "anfroom", base / "kevoroom"


def data_dir():
    """Per-user data folder, stdlib only (no platformdirs needed)."""
    current, legacy = _data_candidates()
    if current.exists() or not legacy.exists():
        return current
    return legacy


def db_file(folder):
    current = Path(folder) / "anfroom.db"
    legacy = Path(folder) / "kevoroom.db"
    if current.exists() or not legacy.exists():
        return current
    return legacy


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def probe_existing(port, timeout=2):
    """Identify a room server already holding the loopback port.

    Returns its /health dict, or None when nothing identifiable
    answers. Loopback only, redirects refused, error bodies parsed
    (a database-broken room still identifies itself).
    """
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _NoRedirect)
    try:
        with opener.open("http://127.0.0.1:%d/health" % port,
                         timeout=timeout) as resp:
            raw = resp.read(65536)
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(65536)
        except Exception:
            return None
    except Exception:
        return None
    try:
        info = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return None
    if isinstance(info, dict) and info.get("service") in (
            "anfroom", "kevo-room"):
        return info
    return None


_VERSION_RE = re.compile(r"\d{1,6}\.\d{1,6}\.\d{1,6}"
                         r"(?:[-+][0-9A-Za-z.-]{1,16})?\Z")


def _clean_version(value):
    """Strict version or None; never echo untrusted console text."""
    if isinstance(value, str) and len(value) <= 32 \
            and _VERSION_RE.fullmatch(value):
        return value
    return None


def _version_key(value):
    return tuple(int(part) for part in
                 re.split(r"[-+]", value)[0].split("."))

def _hold(message):
    """Keep the failure readable: console when there is one, a
    native message window when there is not (windowed builds)."""
    print(message)
    try:
        interactive = sys.stdin is not None and sys.stdin.isatty()
    except Exception:
        interactive = False
    if interactive:
        try:
            input("Press Enter to close. ")
        except (EOFError, KeyboardInterrupt):
            pass
        return 1
    try:
        import html as _html
        import webview
        webview.create_window(
            "AnFRoom could not start",
            html="<body style='font-family:sans-serif;padding:2em'>"
                 "<h2>AnFRoom could not start</h2><p>%s</p>"
                 "<p>Close this window, fix the above, then run "
                 "AnFRoom again.</p></body>"
                 % _html.escape(message),
            width=560, height=380)
        webview.start()
    except Exception:
        pass
    return 1


def open_native_window(url, title="AnFRoom"):
    """Open the room in a native app window; block until closed.

    Returns True when the native window ran. Raises on failure so
    the caller can label the fallback honestly - never silently
    downgrade an app to a browser tab.
    """
    import webview
    webview.create_window(title, url, width=1180, height=820,
                          min_size=(380, 560))
    webview.start()
    return True


def open_room(url, browser=False):
    """Native window by default; browser only when asked or when
    the native window honestly cannot open. Returns mode string."""
    if browser:
        webbrowser.open(url)
        return "browser"
    try:
        open_native_window(url)
        return "native"
    except Exception as exc:
        print("Native app window could not open (%s). Opening in "
              "your browser instead - the room itself is unchanged."
              % type(exc).__name__)
        webbrowser.open(url)
        return "browser-fallback"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="anfroom", description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--no-browser", action="store_true",
                        help="headless: no window at all (CI/smoke)")
    parser.add_argument("--browser", action="store_true",
                        help="open in the default browser instead of "
                             "the native app window")
    parser.add_argument("--version", action="store_true")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args(argv)

    from anfroom import __version__
    if args.version:
        print("AnFRoom %s" % __version__)
        return 0
    if not 1 <= args.port <= 65535:
        parser.error("--port must be 1..65535")
    if args.self_check:
        import cryptography  # desktop E2EE crypto must be bundled
        print("self-check ok: cryptography %s" % cryptography.__version__)
        try:
            import webview  # native app window must be bundled
            print("self-check ok: native window (pywebview) present")
        except Exception as exc:
            print("self-check FAILED: native window missing (%s)"
                  % type(exc).__name__)
            return 1
        return 0

    folder = Path(args.data_dir) if args.data_dir else data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    db_path = (os.environ.get("ANFROOM_DB")
               or os.environ.get("KEVOROOM_DB")
               or str(db_file(folder)))
    from anfroom.server import start_bound_host
    try:
        thread, url = start_bound_host(db_path, args.port, timeout=90)
    except RuntimeError as exc:
        existing = probe_existing(args.port)
        if existing is not None:
            theirs = _clean_version(existing.get("version"))
            if theirs == __version__ and existing.get("ok"):
                print("AnFRoom %s is already running at "
                      "http://127.0.0.1:%d/ - opening it."
                      % (__version__, args.port))
                if not args.no_browser:
                    open_room("http://127.0.0.1:%d/" % args.port,
                              browser=args.browser)
                return 0
            if theirs is None:
                label, direction = "unknown (older build)", "older"
            elif _version_key(theirs) < _version_key(__version__):
                label, direction = theirs, "older"
            elif _version_key(theirs) > _version_key(__version__):
                label, direction = theirs, "newer"
            else:
                label, direction = theirs, "same-version but unhealthy"
            return _hold(
                "A %s room server (version %s) is already running "
                "on port %d, so AnFRoom %s did not start. The page in "
                "your browser is that server, not this build. "
                "Stop that server (close its window), then run "
                "AnFRoom %s again. Your room data is kept."
                % (direction, label, args.port, __version__,
                   __version__))
        return _hold("AnFRoom %s failed to start on port %d: %s. "
                     "Another program may be using that port."
                     % (__version__, args.port, exc))
    print("AnFRoom %s is running at %s" % (__version__, url))
    print("Data folder: %s" % Path(db_path).parent)
    print("First run: register the owner in the app, keep the token safe.")
    if args.no_browser:
        print("Headless mode: no window. Ctrl+C stops the room.")
        try:
            while thread.is_alive():
                thread.join(timeout=1)
        except KeyboardInterrupt:
            print("AnFRoom stopped.")
        return 0
    print("Close the AnFRoom window to stop the room.")
    mode = open_room(url, browser=args.browser)
    if mode == "native":
        print("AnFRoom window closed; room stopped.")
        return 0
    try:
        while thread.is_alive():
            thread.join(timeout=1)
    except KeyboardInterrupt:
        print("AnFRoom stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
