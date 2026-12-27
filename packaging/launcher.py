"""Kevo Room desktop launcher: real app entry for Windows/Linux builds.

Starts the room server on loopback only, stores the database in the
user's own data folder (every install starts empty), waits for the
health check, then opens the room in the default browser. Closing
this window (or Ctrl+C) stops the room. No account, no cloud, no
telemetry: partners reach this host only through an HTTPS tunnel or
relay the user sets up, exactly as README/HARDENING describe.
"""
import argparse
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path


def data_dir():
    """Per-user data folder, stdlib only (no platformdirs needed)."""
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or str(Path.home())
        return Path(base) / "KevoRoom"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "KevoRoom"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "kevoroom"


def free_port(preferred):
    """Preferred port if free, else the next free loopback port."""
    for port in range(preferred, preferred + 50):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError("no free loopback port near %d" % preferred)


def wait_healthy(port, timeout=30):
    deadline = time.time() + timeout
    url = "http://127.0.0.1:%d/health" % port
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                if resp.status == 200:
                    return True
        except OSError:
            time.sleep(0.25)
    return False


def main(argv=None):
    parser = argparse.ArgumentParser(prog="kevoroom", description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--version", action="store_true")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args(argv)

    from kevoroom import __version__
    if args.version:
        print("Kevo Room %s" % __version__)
        return 0
    if not 1 <= args.port <= 65535:
        parser.error("--port must be 1..65535")
    if args.self_check:
        import cryptography  # desktop E2EE crypto must be bundled
        print("self-check ok: cryptography %s" % cryptography.__version__)
        return 0

    folder = Path(args.data_dir) if args.data_dir else data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    db_path = os.environ.get("KEVOROOM_DB") or str(folder / "kevoroom.db")
    port = free_port(args.port)

    from kevoroom.server import serve
    thread = threading.Thread(
        target=serve, kwargs={"db_path": db_path, "port": port},
        daemon=True)
    thread.start()
    if not wait_healthy(port):
        print("Kevo Room failed to start; see messages above.")
        return 1
    url = "http://127.0.0.1:%d/" % port
    print("Kevo Room %s is running at %s" % (__version__, url))
    print("Data folder: %s" % Path(db_path).parent)
    print("First run: register the owner in the page, keep the token safe.")
    print("Close this window or press Ctrl+C to stop the room.")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        while thread.is_alive():
            thread.join(timeout=1)
    except KeyboardInterrupt:
        print("Kevo Room stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
