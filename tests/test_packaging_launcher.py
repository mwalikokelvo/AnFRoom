"""Packaged startup tests: fake server and filesystem, no live sockets."""
import importlib.util
import threading
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from anfroom import server

ROOT = Path(__file__).resolve().parent.parent


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


launcher = load("kr_launcher", "packaging/launcher.py")
roomhost = load("kr_roomhost", "packaging/android/app/src/main/python/roomhost.py")


class LauncherTest(unittest.TestCase):
    def test_data_dir_is_per_user_and_named(self):
        folder = launcher.data_dir()
        self.assertIn("anfroom", str(folder).lower())
        self.assertTrue(folder.is_absolute())

    def test_version_flag(self):
        self.assertEqual(launcher.main(["--version"]), 0)

    def test_server_notifies_only_actual_server_address(self):
        mock_server = Mock()
        mock_server.__enter__ = Mock(return_value=mock_server)
        mock_server.__exit__ = Mock(return_value=False)
        mock_server.server_address = ("127.0.0.1", 34567)
        bound = Mock()
        with patch.object(server, "Room"), patch.object(server, "make_handler"), \
             patch.object(server, "BoundedThreadingHTTPServer", return_value=mock_server) as create, \
             patch.dict(server.os.environ, {"ANFROOM_AUTOMATION_TICK_SECONDS": ""}):
            server.serve("synthetic", port=0, on_bound=bound)
        self.assertEqual(create.call_args.args[0], ("127.0.0.1", 0))
        bound.assert_called_once_with(("127.0.0.1", 34567))
        mock_server.serve_forever.assert_called_once()

    def test_owned_bind_failure_and_timeout_never_open(self):
        with patch.object(server, "serve", side_effect=OSError("occupied")):
            with self.assertRaisesRegex(RuntimeError, "failed to bind"):
                server.start_bound_host("synthetic", 8765)
        release, finished = threading.Event(), threading.Event()
        refused = []
        def delayed(**kwargs):
            release.wait()
            try:
                kwargs["on_bound"](("127.0.0.1", 8765))
            except RuntimeError as exc:
                refused.append(str(exc))
            finally:
                finished.set()
        with patch.object(server, "serve", side_effect=delayed):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                server.start_bound_host("synthetic", 8765, timeout=0)
            release.set()
            self.assertTrue(finished.wait(2))
        self.assertEqual(refused, ["room startup was abandoned"])

    def test_owned_success_waits_for_bound_callback(self):
        release = threading.Event()
        def fake_serve(**kwargs):
            kwargs["on_bound"](("127.0.0.1", 4567))
            release.wait()
        with patch.object(server, "serve", side_effect=fake_serve):
            thread, url = server.start_bound_host("synthetic", 8765)
            try:
                self.assertTrue(thread.is_alive())
                self.assertEqual(url, "http://127.0.0.1:4567/")
            finally:
                release.set()
                thread.join(2)
        self.assertFalse(thread.is_alive())

    def test_publication_wins_race_after_wait_timeout(self):
        release = threading.Event()
        actual_event = threading.Event()
        class RacedEvent:
            def set(self):
                actual_event.set()
            def wait(self, timeout):
                # Simulate a timeout result followed by publication before
                # the caller enters the decision lock.
                if not actual_event.wait(2):
                    raise AssertionError("bound callback did not publish")
                return False
        fake_threading = SimpleNamespace(
            Event=RacedEvent, Lock=threading.Lock, Thread=threading.Thread)
        def fake_serve(**kwargs):
            kwargs["on_bound"](("127.0.0.1", 4567))
            release.wait()
        with patch.object(server, "threading", fake_threading), \
             patch.object(server, "serve", side_effect=fake_serve):
            thread, url = server.start_bound_host("synthetic", 8765, timeout=0)
            try:
                self.assertEqual(url, "http://127.0.0.1:4567/")
                self.assertTrue(thread.is_alive())
            finally:
                release.set()
                thread.join(2)

    def test_abandoned_bind_does_not_start_scheduler_or_serve(self):
        fake = Mock()
        fake.__enter__ = Mock(return_value=fake)
        fake.__exit__ = Mock(return_value=False)
        fake.server_address = ("127.0.0.1", 8765)
        refused = Mock(side_effect=RuntimeError("room startup was abandoned"))
        with patch.object(server, "Room"), patch.object(server, "make_handler"), \
             patch.object(server, "BoundedThreadingHTTPServer", return_value=fake), \
             patch.object(server, "start_scheduler") as scheduler, \
             patch.dict(server.os.environ, {"ANFROOM_AUTOMATION_TICK_SECONDS": "60"}):
            with self.assertRaisesRegex(RuntimeError, "abandoned"):
                server.serve("synthetic", port=8765, on_bound=refused)
            scheduler.assert_not_called()
            fake.serve_forever.assert_not_called()
            fake.__exit__.assert_called_once()

    def test_desktop_opens_owned_returned_url_only(self):
        thread = Mock()
        thread.is_alive.return_value = False
        with patch.object(launcher.Path, "mkdir"), \
             patch.object(server, "start_bound_host", return_value=(thread, "http://127.0.0.1:4567/")), \
             patch.object(launcher, "open_room",
                          return_value="native") as opened:
            self.assertEqual(launcher.main(["--data-dir", "synthetic"]), 0)
            opened.assert_called_once_with("http://127.0.0.1:4567/",
                                           browser=False)
        import io
        with patch.object(launcher.Path, "mkdir"), \
             patch.object(server, "start_bound_host", side_effect=RuntimeError("occupied")), \
             patch.object(launcher, "probe_existing", return_value=None), \
             patch.object(launcher.sys, "stdin", io.StringIO()), \
             patch.object(launcher, "open_room") as opened:
            self.assertEqual(launcher.main(["--data-dir", "synthetic"]), 1)
            opened.assert_not_called()

    def test_android_repeat_and_failed_restart(self):
        thread = Mock()
        thread.is_alive.return_value = True
        roomhost._thread, roomhost._url = None, None
        with patch.object(roomhost.os, "makedirs"), \
             patch.object(server, "start_bound_host", return_value=(thread, "http://127.0.0.1:8765/")) as start:
            self.assertEqual(roomhost.start("synthetic"), "http://127.0.0.1:8765/")
            self.assertEqual(roomhost.start("synthetic"), "http://127.0.0.1:8765/")
            start.assert_called_once()
        thread.is_alive.return_value = False
        roomhost._thread, roomhost._url = None, None
        # Port held by something else: fallback port, never dead-end.
        calls = []
        def flaky(db, port):
            calls.append(port)
            if port == 8765:
                raise RuntimeError("room failed to bind")
            return thread, "http://127.0.0.1:%d/" % port
        with patch.object(roomhost.os, "makedirs"), \
             patch.object(roomhost, "_probe", return_value=None), \
             patch.object(server, "start_bound_host", side_effect=flaky):
            self.assertEqual(roomhost.start("synthetic"),
                             "http://127.0.0.1:8766/")
        self.assertEqual(calls, [8765, 8766])
        # Healthy same-version stale instance: reuse it.
        roomhost._thread, roomhost._url = None, None
        from anfroom import __version__
        with patch.object(roomhost.os, "makedirs"), \
             patch.object(roomhost, "_probe", return_value={
                 "service": "anfroom", "ok": True,
                 "version": __version__}), \
             patch.object(server, "start_bound_host",
                          side_effect=RuntimeError("bind")):
            self.assertEqual(roomhost.start("synthetic"),
                             "http://127.0.0.1:8765/")
        # Every port fails: plain message, no raw bind error.
        roomhost._thread, roomhost._url = None, None
        with patch.object(roomhost.os, "makedirs"), \
             patch.object(roomhost, "_probe", return_value=None), \
             patch.object(server, "start_bound_host",
                          side_effect=RuntimeError("bind")):
            with self.assertRaisesRegex(RuntimeError, "tap Retry"):
                roomhost.start("synthetic")
        roomhost._thread, roomhost._url = None, None

    def test_java_uses_returned_url_not_health(self):
        java = (ROOT / "packaging/android/app/src/main/java/app/kevoroom/MainActivity.java").read_text()
        self.assertNotIn("waitHealthy", java)
        self.assertNotIn("/health", java)
        self.assertNotIn('showWeb("http://127.0.0.1:8765/")', java)
        self.assertIn("showWeb(boundUrl)", java)
        self.assertIn("isBoundLocalUrl(localUrl)", java)
        self.assertIn("generation != localGeneration", java)


if __name__ == "__main__":
    unittest.main()


class VerifyApkTest(unittest.TestCase):
    def _apk(self, nested_names):
        import io, tempfile, zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as nested:
            for name in nested_names:
                nested.writestr(name, b"x")
        tmp = tempfile.NamedTemporaryFile(suffix=".apk", delete=False)
        with zipfile.ZipFile(tmp, "w") as outer:
            outer.writestr("assets/chaquopy/app.imy", buf.getvalue())
            outer.writestr("classes.dex", b"x")
        tmp.close()
        self.addCleanup(lambda: Path(tmp.name).unlink(missing_ok=True))
        return tmp.name

    def _verify(self):
        spec = importlib.util.spec_from_file_location(
            "kr_verify_apk", ROOT / "packaging" / "verify_apk.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_nested_chaquopy_contents_accepted(self):
        apk = self._apk(["roomhost.pyc", "anfroom/server.pyc",
                         "anfroom/static/index.html",
                         "anfroom/static/app.js",
                         "anfroom/static/update.js"])
        self.assertEqual(self._verify().missing(apk), [])

    def test_missing_static_named(self):
        apk = self._apk(["roomhost.pyc", "anfroom/server.pyc"])
        self.assertEqual(self._verify().missing(apk),
                         ["anfroom/static/index.html",
                          "anfroom/static/app.js",
                          "anfroom/static/update.js"])


class MacPackagingTest(unittest.TestCase):
    """macOS route stays real and honestly labelled (no Mac needed)."""

    def test_release_workflow_builds_unsigned_arm64_dmg(self):
        wf = (ROOT / ".github/workflows/release-build.yml").read_text()
        for text in ("runs-on: macos-latest", "--windowed",
                     "iconutil -c icns", "codesign --force --deep --sign -",
                     "hdiutil create", "macos-arm64.dmg",
                     "shasum -a 256", "--self-check",
                     "Contents/MacOS/AnFRoom"):
            self.assertIn(text, wf)
        mac = wf.split("\n  macos:", 1)[1]
        # No signing secrets are used; the word in a comment is fine,
        # a secrets context reference is not.
        self.assertNotIn("${{ secrets", mac)
        self.assertIn("not notarized", mac)

    def test_ci_runs_on_macos(self):
        ci = (ROOT / ".github/workflows/ci.yml").read_text()
        self.assertIn("macos-latest", ci)

    def test_packaging_readme_gatekeeper_honesty(self):
        doc = (ROOT / "packaging/README-PACKAGING.md").read_text()
        for text in ("macos-arm64.dmg", "Apple Silicon",
                     "no Developer ID", "notarization",
                     "Open Anyway", "com.apple.quarantine",
                     "Application Support/AnFRoom",
                     "will not run on an Intel Mac"):
            self.assertIn(text, doc)

    def test_update_picker_offers_macos_dmg_not_ios(self):
        # Picker moved app.js -> lazy update.js; mac gets the .dmg
        # in-app, iOS (no build) gets no asset, never a wrong one.
        upd = (ROOT / "anfroom/static/update.js").read_text()
        # mac ?os also matches the browser-reported "macOS"
        # platform; touch Macs (iPad) and Chrome OS get no guess.
        self.assertIn(r"if (/macintosh|mac ?os/.test(ua))", upd)
        self.assertIn(r"find(/\.dmg$/)", upd)
        self.assertIn(
            r"if (/iphone|ipad|ipod|cros|chrome\s?os|chromebook/"
            r".test(ua)) return null", upd)


class StaleServerIdentityTest(unittest.TestCase):
    """Jan 1 video: old 0.1.0 server held 8765, new build failed
    bind invisibly, browser showed old popup. Identity must be
    explicit and the failure must stay readable."""

    def _run_main_bind_fails(self, existing, no_browser=True):
        import io, contextlib
        out = io.StringIO()
        argv = ["--port", "8765"] + (["--no-browser"]
                                     if no_browser else [])
        with patch("anfroom.server.start_bound_host",
                   side_effect=RuntimeError("room failed to bind")), \
             patch.object(launcher, "probe_existing",
                          return_value=existing), \
             patch.object(launcher.sys, "stdin", io.StringIO()), \
             patch.object(launcher, "open_room",
                          return_value="native") as opened, \
             contextlib.redirect_stdout(out):
            rc = launcher.main(argv)
        return rc, out.getvalue(), opened

    def test_older_server_named_never_opened_as_new(self):
        rc, text, opened = self._run_main_bind_fails(
            {"service": "kevo-room", "ok": True})
        self.assertEqual(rc, 1)
        self.assertIn("older room server", text)
        self.assertIn("unknown (older build)", text)
        self.assertIn("not this build", text)
        opened.assert_not_called()

    def test_older_versioned_server_named(self):
        rc, text, opened = self._run_main_bind_fails(
            {"service": "anfroom", "version": "0.1.0"})
        self.assertEqual(rc, 1)
        self.assertIn("version 0.1.0", text)
        opened.assert_not_called()

    def test_same_version_already_running_opens(self):
        from anfroom import __version__
        rc, text, opened = self._run_main_bind_fails(
            {"service": "anfroom", "version": __version__,
             "ok": True}, no_browser=False)
        self.assertEqual(rc, 0)
        self.assertIn("already running", text)
        opened.assert_called_once_with("http://127.0.0.1:8765/",
                                       browser=False)

    def test_newer_and_unhealthy_and_spoofed_versions(self):
        rc, text, opened = self._run_main_bind_fails(
            {"service": "anfroom", "version": "9.9.9", "ok": True})
        self.assertEqual(rc, 1)
        self.assertIn("newer room server (version 9.9.9)", text)
        opened.assert_not_called()
        from anfroom import __version__
        rc, text, opened = self._run_main_bind_fails(
            {"service": "anfroom", "version": __version__,
             "ok": False})
        self.assertEqual(rc, 1)
        self.assertIn("unhealthy", text)
        opened.assert_not_called()
        rc, text, opened = self._run_main_bind_fails(
            {"service": "anfroom",
             "version": "1.0\x1b[31m\nspoof", "ok": True})
        self.assertEqual(rc, 1)
        self.assertNotIn("spoof", text)
        self.assertIn("unknown (older build)", text)

    def test_probe_classifies_and_refuses_redirects(self):
        import io, json as _json, urllib.error
        def fake_open_factory(payload, error=False):
            class Opener:
                def open(self, url, timeout=None):
                    if error:
                        raise urllib.error.HTTPError(
                            url, 503, "x", {},
                            io.BytesIO(_json.dumps(payload).encode()))
                    return io.BytesIO(_json.dumps(payload).encode())
            return lambda *a, **k: Opener()
        for payload, expected in (
                ({"service": "anfroom", "version": "0.2.2"}, True),
                ({"service": "kevo-room"}, True),
                ({"service": "other"}, False)):
            with patch.object(
                    launcher.urllib.request, "build_opener",
                    fake_open_factory(payload)):
                got = launcher.probe_existing(8765)
            self.assertEqual(got is not None, expected, payload)
        # 503 body still identifies a database-broken room.
        with patch.object(
                launcher.urllib.request, "build_opener",
                fake_open_factory({"service": "anfroom",
                                   "version": "0.2.2",
                                   "ok": False}, error=True)):
            self.assertEqual(
                launcher.probe_existing(8765)["version"], "0.2.2")
        # Redirect handler refuses every redirect.
        handler = launcher._NoRedirect()
        self.assertIsNone(handler.redirect_request(
            None, None, 302, "x", {}, "http://127.0.0.1:9/health"))

    def test_foreign_port_holder_honest(self):
        rc, text, opened = self._run_main_bind_fails(None)
        self.assertEqual(rc, 1)
        self.assertIn("Another program may be using that port", text)
        opened.assert_not_called()

    def test_health_and_update_current_match_package_version(self):
        from anfroom import __version__
        from anfroom.server import health
        from anfroom.update_check import CURRENT_VERSION
        room = Mock()
        room.db.execute.return_value.fetchone.return_value = (1,)
        with patch("anfroom.server._has_owner", return_value=True):
            status, body = health(room)
        self.assertEqual(status, 200)
        self.assertEqual(body["version"], __version__)
        self.assertEqual(CURRENT_VERSION, __version__)


class NativeWindowTest(unittest.TestCase):
    """Owner correction Jan 1: packaged build is an app window,
    not a localhost browser tab."""

    def test_native_by_default_browser_only_when_asked(self):
        with patch.object(launcher, "open_native_window",
                          return_value=True) as native, \
             patch.object(launcher.webbrowser, "open") as opened:
            self.assertEqual(
                launcher.open_room("http://127.0.0.1:8765/"),
                "native")
            native.assert_called_once()
            opened.assert_not_called()
            self.assertEqual(
                launcher.open_room("http://127.0.0.1:8765/",
                                   browser=True), "browser")
            opened.assert_called_once()

    def test_native_failure_labelled_fallback_never_silent(self):
        import io, contextlib
        out = io.StringIO()
        with patch.object(launcher, "open_native_window",
                          side_effect=RuntimeError("no webview")), \
             patch.object(launcher.webbrowser, "open") as opened, \
             contextlib.redirect_stdout(out):
            mode = launcher.open_room("http://127.0.0.1:8765/")
        self.assertEqual(mode, "browser-fallback")
        self.assertIn("Native app window could not open",
                      out.getvalue())
        opened.assert_called_once()

    def test_release_builds_bundle_native_window(self):
        wf = (ROOT / ".github/workflows/release-build.yml").read_text()
        self.assertEqual(wf.count("pywebview=="), 3)
        self.assertEqual(wf.count("--collect-all webview"), 3)


class AndroidBindFailureTest(unittest.TestCase):
    def test_no_raw_runtime_error_dead_screen(self):
        java = (ROOT / "packaging/android/app/src/main/java/app/"
                "kevoroom/MainActivity.java").read_text()
        self.assertNotIn('showMessage("Room failed to start: " + failure)',
                         java)
        self.assertIn('"Retry"', java)
        self.assertIn("Your room data is kept", java)
