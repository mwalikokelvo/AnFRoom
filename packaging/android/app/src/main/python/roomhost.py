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
        from anfroom.server import start_bound_host
        # Stable origin for existing WebView storage; fail closed on conflict.
        _thread, _url = start_bound_host(db_path, 8765)
        return _url


def bootstrap_code():
    """One-time first-owner code for the in-app display, or None.

    A phone has no server console; MainActivity shows this once at
    first run. It is never served over HTTP.
    """
    from anfroom.server import current_bootstrap_code
    return current_bootstrap_code()
