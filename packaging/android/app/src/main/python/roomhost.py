"""On-device room host for the Android app (Chaquopy entry point).

Starts the real room server on loopback inside the app process.
The database lives in the app's private files folder; every
install starts empty. Partners cannot reach a phone host directly:
remote access still needs an HTTPS tunnel/relay to a host, exactly
as on desktop. E2EE client crypto is not bundled in the APK.
"""
import os
import threading

_started = False
_lock = threading.Lock()


def start(files_dir):
    """Start the server once; return the loopback URL."""
    global _started
    with _lock:
        if _started:
            return "http://127.0.0.1:8765/"
        os.makedirs(files_dir, exist_ok=True)
        db_path = os.path.join(files_dir, "kevoroom.db")
        from kevoroom.server import serve
        def _run():
            global _started
            try:
                serve(db_path=db_path, port=8765)
            finally:
                with _lock:
                    _started = False
        thread = threading.Thread(target=_run, daemon=True)
        thread.start()
        _started = True
        return "http://127.0.0.1:8765/"
