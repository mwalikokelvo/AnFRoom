"""On-device room host for the Android app (Chaquopy entry point).

Starts the real room server on loopback inside the app process.
The database lives in the app's private files folder; every
install starts empty. Partners cannot reach a phone host directly:
remote access still needs an HTTPS tunnel/relay to a host, exactly
as on desktop. E2EE client crypto is not bundled in the APK.
"""
import os
import threading

_thread = None
_url = None
_lock = threading.Lock()


def _probe(port, timeout=2):
    """Identify a room server on loopback; redirects/proxies refused."""
    import json
    import urllib.error
    import urllib.request

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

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


def start(files_dir):
    """Return the URL of this app's bound server, never a health probe."""
    global _thread, _url
    with _lock:
        if _thread is not None and _thread.is_alive():
            return _url
        _thread, _url = None, None
        os.makedirs(files_dir, exist_ok=True)
        # Existing installs keep their database file (named migration
        # exception); fresh installs get the current name.
        _legacy_db = os.path.join(files_dir, "kevoroom.db")
        _current_db = os.path.join(files_dir, "anfroom.db")
        db_path = _legacy_db if (os.path.exists(_legacy_db)
                                 and not os.path.exists(_current_db)) \
            else _current_db
        from anfroom import __version__
        from anfroom.server import start_bound_host
        # Preferred port keeps the WebView origin stable. If it is
        # held (stale instance / another app - Jan 1 phone proof),
        # reuse only a healthy same-version room server; otherwise
        # fall back to nearby ports, then an ephemeral one. Never a
        # raw bind dead-end on the phone.
        try:
            _thread, _url = start_bound_host(db_path, 8765)
            return _url
        except RuntimeError:
            existing = _probe(8765)
            if (existing and existing.get("ok")
                    and existing.get("version") == __version__):
                _url = "http://127.0.0.1:8765/"
                return _url
            last = None
            for port in list(range(8766, 8776)) + [0]:
                try:
                    _thread, _url = start_bound_host(db_path, port)
                    return _url
                except RuntimeError as exc:
                    last = exc
            raise RuntimeError(
                "room could not start on this phone; close other "
                "apps using the room port and tap Retry") from last


def bootstrap_code():
    """One-time first-owner code for the in-app display, or None.

    A phone has no server console; MainActivity shows this once at
    first run. It is never served over HTTP.
    """
    from anfroom.server import current_bootstrap_code
    return current_bootstrap_code()
