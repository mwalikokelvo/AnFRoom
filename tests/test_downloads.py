"""One-tap in-app download rule (Dec 28, 2026): progress, pause/
resume, cancel, retry, SHA-256 verify, honest activate — and never
a reroute to a release page, HuggingFace, or a browser."""
import hashlib, os, tempfile, threading, time, unittest

from anfroom.downloads import DownloadManager, parse_checksums
from anfroom.server import STATIC
from anfroom.update_check import release_info

URL = ("https://github.com/mwalikokelvo/AnFRoom/releases/download/"
       "v0.3.0/AnFRoom-0.3.0-android.apk")
DATA = b"anfroom-update-bytes" * 5000
SHA = hashlib.sha256(DATA).hexdigest()


class FakeResponse:
    def __init__(self, data, status=200, gate=None, headers=None):
        self._data, self.status, self._pos = data, status, 0
        self.headers = {"Content-Length": str(len(data))}
        self.headers.update(headers or {})
        self._gate = gate

    def read(self, n=-1):
        if self._gate is not None:
            self._gate.wait(timeout=5)
        chunk = self._data[self._pos:self._pos + (n if n > 0 else len(self._data))]
        self._pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_for(data=DATA, seen=None, gate=None, honor_range=True):
    def opener(url, headers):
        if seen is not None:
            seen.append((url, dict(headers)))
        if url.endswith("SHA256SUMS.txt"):
            body = f"{SHA}  AnFRoom-0.3.0-android.apk\n".encode()
            return FakeResponse(body)
        start = 0
        rng = headers.get("Range", "")
        if rng.startswith("bytes=") and honor_range:
            start = int(rng[6:].rstrip("-"))
            return FakeResponse(
                data[start:], status=206, gate=gate,
                headers={"Content-Range":
                         f"bytes {start}-{len(data) - 1}/{len(data)}"})
        return FakeResponse(data, gate=gate)
    return opener


def wait_status(mgr, want, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if mgr.status()["status"] in want:
            return mgr.status()
        time.sleep(0.01)
    raise AssertionError(f"status never {want}: {mgr.status()}")


class DownloadManagerTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.asset = {"name": "AnFRoom-0.3.0-android.apk", "url": URL,
                      "size": len(DATA), "sha256": SHA}

    def test_one_tap_downloads_verifies_and_activates(self):
        mgr = DownloadManager(self.dir, opener=opener_for())
        mgr.start(self.asset)
        st = wait_status(mgr, {"done"})
        self.assertTrue(st["verified"])
        self.assertEqual(st["sha256"], SHA)
        self.assertEqual(st["percent"], 100)
        with open(mgr.final_path(), "rb") as f:
            self.assertEqual(f.read(), DATA)

    def test_checksum_from_sha256sums_asset(self):
        asset = dict(self.asset, sha256=None)
        mgr = DownloadManager(self.dir, opener=opener_for())
        mgr.start(asset, checksums_url=URL.rsplit("/", 1)[0]
                  + "/SHA256SUMS.txt")
        self.assertTrue(wait_status(mgr, {"done"})["verified"])

    def test_no_published_checksum_is_unverified_not_faked(self):
        asset = dict(self.asset, sha256=None)
        mgr = DownloadManager(self.dir, opener=opener_for())
        mgr.start(asset)
        st = wait_status(mgr, {"done"})
        self.assertIsNone(st["verified"])
        self.assertEqual(st["sha256"], SHA)

    def test_checksum_mismatch_quarantined_never_activates(self):
        mgr = DownloadManager(self.dir, opener=opener_for(b"corrupt" * 100))
        asset = dict(self.asset, size=700)
        mgr.start(asset)
        st = wait_status(mgr, {"failed"})
        self.assertEqual(st["error"], "checksum_mismatch")
        self.assertFalse(st["verified"])
        self.assertIsNone(mgr.final_path())
        self.assertFalse(os.path.exists(
            os.path.join(self.dir, self.asset["name"])))
        # Retry re-downloads from scratch and can then verify.
        mgr.opener = opener_for()
        mgr.state["size"] = len(DATA)
        mgr.resume()
        self.assertTrue(wait_status(mgr, {"done"})["verified"])

    def test_checksum_unavailable_fail_closed_retry_rechecks(self):
        # Sums published but uncheckable (fetch fails, then the file
        # is not listed): fail closed, never activate, part kept.
        # Retry re-checks the sums against the complete part only:
        # the asset is never re-fetched and an unknown-size asset
        # never range-requests past its end (the old dead-loop).
        calls, mode = [], {"sums": "raise"}

        def opener(url, headers):
            calls.append((url, dict(headers)))
            if url.endswith("SHA256SUMS.txt"):
                if mode["sums"] == "raise":
                    raise OSError("sums unreachable")
                listed = mode["sums"] == "listed"
                name = self.asset["name"] if listed else "other.zip"
                return FakeResponse(f"{SHA}  {name}\n".encode())
            if headers.get("Range"):
                raise AssertionError("complete part must not fetch")
            return FakeResponse(DATA, headers={"Content-Length": ""})

        asset = dict(self.asset, sha256=None, size=None)
        mgr = DownloadManager(self.dir, opener=opener)
        mgr.start(asset, checksums_url=URL.rsplit("/", 1)[0]
                  + "/SHA256SUMS.txt")
        for sums in ("raise", "unlisted"):
            mode["sums"] = sums
            if sums != "raise":
                mgr.resume()  # retry: re-check, still blocked
            st = wait_status(mgr, {"failed"})
            self.assertEqual(st["error"], "checksum_unavailable", st)
            self.assertFalse(st["verified"])
            self.assertIsNone(mgr.final_path())
            self.assertEqual(st["downloaded"], len(DATA))
        asset_calls = [u for u, _ in calls
                       if not u.endswith("SHA256SUMS.txt")]
        self.assertEqual(len(asset_calls), 1)  # never re-downloaded
        # Once the sums list the file, the same retry verifies the
        # kept part and only then activates.
        mode["sums"] = "listed"
        mgr.resume()
        st = wait_status(mgr, {"done"})
        self.assertTrue(st["verified"])
        self.assertEqual(len([u for u, _ in calls
                              if not u.endswith("SHA256SUMS.txt")]), 1)
        with open(mgr.final_path(), "rb") as f:
            self.assertEqual(f.read(), DATA)

    def test_pause_resume_uses_range(self):
        gate = threading.Event()
        seen = []
        mgr = DownloadManager(self.dir,
                              opener=opener_for(seen=seen, gate=gate))
        mgr.start(self.asset)
        time.sleep(0.05)
        gate.set()  # let first chunk(s) through, then pause mid-stream
        mgr.pause()
        st = mgr.status()
        self.assertIn(st["status"], ("paused", "done"))
        if st["status"] == "paused":
            self.assertGreater(st["downloaded"], 0)
            partial = st["downloaded"] < len(DATA)
            mgr.resume()
            wait_status(mgr, {"done"})
            ranges = [h.get("Range") for _, h in seen if h.get("Range")]
            if partial:
                self.assertTrue(ranges,
                                "resume must send a Range header")
            else:
                # Paused with a complete .part: resume verifies it
                # without fetching (no Range, no 416 dead-loop).
                self.assertEqual(ranges, [])

    def test_cancel_removes_partial(self):
        gate = threading.Event()
        mgr = DownloadManager(self.dir, opener=opener_for(gate=gate))
        mgr.start(self.asset)
        time.sleep(0.05)
        gate.set()
        st = mgr.cancel()
        self.assertEqual(st["status"], "cancelled")
        self.assertFalse(os.path.exists(os.path.join(
            self.dir, self.asset["name"] + ".part")))
        self.assertIsNone(mgr.final_path())

    def test_noop_controls_and_double_start_do_not_deadlock(self):
        # Regression: status() under a plain Lock deadlocked every
        # no-op control (owner pause/resume/cancel after done hung
        # the HTTP handler; Windows CI timeout).
        mgr = DownloadManager(self.dir, opener=opener_for())
        self.assertEqual(mgr.pause()["status"], "idle")
        self.assertEqual(mgr.resume()["status"], "idle")
        self.assertEqual(mgr.cancel()["status"], "idle")
        gate = threading.Event()
        mgr = DownloadManager(self.dir,
                              opener=opener_for(gate=gate))
        mgr.start(self.asset)
        time.sleep(0.05)
        again = mgr.start(self.asset)  # same asset: no-op, no hang
        self.assertEqual(again["status"], "downloading")
        gate.set()
        wait_status(mgr, {"done"})
        self.assertEqual(mgr.pause()["status"], "done")
        self.assertEqual(mgr.resume()["status"], "done")
        self.assertEqual(mgr.cancel()["status"], "done")

    def test_hostile_name_and_url_refused(self):
        mgr = DownloadManager(self.dir, opener=opener_for())
        for bad in (dict(self.asset, name="../evil.apk"),
                    dict(self.asset, name="a/b.apk"),
                    dict(self.asset, url="https://evil.example/x.apk"),
                    dict(self.asset,
                         url="https://huggingface.co/x/resolve/main/y"),
                    dict(self.asset, size=10 ** 12)):
            with self.assertRaises(ValueError, msg=str(bad)):
                mgr.start(bad)

    def test_oversized_stream_aborts(self):
        mgr = DownloadManager(self.dir, opener=opener_for(DATA + b"x"))
        mgr.start(self.asset)  # published size is len(DATA)
        st = wait_status(mgr, {"failed"})
        self.assertIn("larger", st["error"])

    def test_restart_turns_downloading_into_paused(self):
        mgr = DownloadManager(self.dir, opener=opener_for())
        mgr.state = {"status": "downloading", "name": self.asset["name"],
                     "url": URL, "size": len(DATA), "downloaded": 10}
        mgr._save_meta()
        again = DownloadManager(self.dir, opener=opener_for())
        self.assertEqual(again.status()["status"], "paused")
        again.resume()
        wait_status(again, {"done"})

    def _seed_paused(self, directory, count, size, sha, opener):
        with open(os.path.join(directory, self.asset["name"] + ".part"),
                  "wb") as f:
            f.write(DATA[:count])
        mgr = DownloadManager(directory, opener=opener)
        mgr.state = {"status": "paused", "name": self.asset["name"],
                     "url": URL, "size": size, "downloaded": count,
                     "error": None, "expected_sha256": sha,
                     "checksums_url": None}
        mgr._save_meta()
        return DownloadManager(directory, opener=opener)

    def test_complete_partial_resume_skips_fetch_no_416_loop(self):
        # Died after the last byte, before hash/rename: resume must
        # verify the complete .part, never send Range: bytes=<size>-
        # (a 416 there dead-looped every retry).
        calls = []

        def opener(url, headers):
            calls.append((url, dict(headers)))
            raise AssertionError("complete partial must not fetch")

        mgr = self._seed_paused(self.dir, len(DATA), len(DATA), SHA,
                                opener)
        mgr.resume()
        st = wait_status(mgr, {"done", "failed"})
        self.assertEqual(st["status"], "done", st)
        self.assertTrue(st["verified"])
        self.assertEqual(calls, [])
        with open(mgr.final_path(), "rb") as f:
            self.assertEqual(f.read(), DATA)

    def test_wrong_content_range_restarts_not_splices(self):
        # Unknown size + SHA (source-zip fallback): a 206 starting
        # anywhere but the partial offset (or with no Content-Range)
        # must restart from scratch, never splice onto the partial.
        for label, headers in (
                ("wrong-start",
                 {"Content-Range":
                  f"bytes 0-{len(DATA) - 1}/{len(DATA)}"}),
                ("missing", {})):
            with self.subTest(label=label):
                seen = []

                def opener(url, hdrs, headers=headers, seen=seen):
                    seen.append(hdrs.get("Range"))
                    if hdrs.get("Range"):
                        return FakeResponse(DATA, status=206,
                                            headers=headers)
                    return FakeResponse(DATA)

                mgr = self._seed_paused(tempfile.mkdtemp(), 40_000,
                                        None, None, opener)
                mgr.resume()
                st = wait_status(mgr, {"done", "failed"})
                self.assertEqual(st["status"], "done", st)
                self.assertIsNone(st["verified"])  # honest, no SHA
                self.assertEqual(seen, ["bytes=40000-", None])
                with open(mgr.final_path(), "rb") as f:
                    self.assertEqual(f.read(), DATA)  # not 145k splice

    def test_wrong_content_range_twice_fails_never_splices(self):
        def opener(url, headers):
            start = 40_000 if not headers.get("Range") else 0
            return FakeResponse(
                DATA[start:], status=206,
                headers={"Content-Range":
                         f"bytes {start}-{len(DATA) - 1}/{len(DATA)}"})

        mgr = self._seed_paused(self.dir, 40_000, None, None, opener)
        mgr.resume()
        st = wait_status(mgr, {"done", "failed"})
        self.assertEqual(st["status"], "failed", st)
        self.assertIn("wrong offset", st["error"])
        self.assertIsNone(mgr.final_path())
        # Partial untouched: nothing was spliced onto it.
        self.assertEqual(os.path.getsize(
            os.path.join(self.dir, self.asset["name"] + ".part")),
            40_000)

    def test_parse_checksums(self):
        got = parse_checksums(f"{SHA}  dir/app.apk\njunk line\n"
                              f"{'0' * 64} *other.zip\n")
        self.assertEqual(got["app.apk"], SHA)
        self.assertEqual(got["other.zip"], "0" * 64)


class UpdatePayloadTest(unittest.TestCase):
    def test_digest_and_checksums_and_licence_carried(self):
        payload = {"tag_name": "v0.3.0", "draft": False, "name": "x",
                   "published_at": "2026-12-28T00:00:00Z", "body": "",
                   "html_url": "https://github.com/mwalikokelvo/"
                               "AnFRoom/releases/tag/v0.3.0",
                   "assets": [
                       {"name": "AnFRoom-0.3.0-android.apk",
                        "size": len(DATA), "digest": "sha256:" + SHA,
                        "browser_download_url": URL},
                       {"name": "SHA256SUMS.txt", "size": 90,
                        "browser_download_url":
                            URL.rsplit("/", 1)[0] + "/SHA256SUMS.txt"}]}
        info = release_info(payload, "0.2.0")
        self.assertEqual(info["assets"][0]["sha256"], SHA)
        self.assertTrue(info["checksums_url"].endswith("SHA256SUMS.txt"))
        self.assertNotIn("release_url", info)
        self.assertIn("no licence file", info["licence"])


class NoRerouteGuardTest(unittest.TestCase):
    def test_no_external_download_reroute_in_shell(self):
        for name in ("app.js", "intake.js", "portable.js", "toolbox.js",
                     "update.js", "app-shelf.js", "more.js",
                     "account-sync.js"):
            text = (STATIC / name).read_text(encoding="utf-8")
            self.assertNotIn("window.open", text, name)
            self.assertNotIn("huggingface", text.lower(), name)
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        # Dialog is lazy (shell budget): app.js only loads it.
        self.assertIn('"/update.js"', app)
        dialog = (STATIC / "update.js").read_text(encoding="utf-8")
        self.assertIn("Download now", dialog)
        self.assertIn('"/update-download"', dialog)
        self.assertIn("/update-download-status", dialog)
        self.assertNotIn("/api/update_download", dialog)
        self.assertNotIn("release_url", dialog)
        self.assertNotIn("releases/tag", dialog)
        for text in (app, dialog):
            self.assertNotIn("on the release page", text)
            self.assertNotIn("Opened the download", text)


if __name__ == "__main__":
    unittest.main()



class LocalServerResumeTest(unittest.TestCase):
    """Resume over a real socket: a synthetic local HTTP server
    honouring (or ignoring) Range, reached through an opener that
    maps the pinned release URL onto loopback. No fake response
    objects, so the 206/200 handling is exercised end to end."""

    def _serve(self, honor_range=True):
        import urllib.request
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        seen_ranges = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                rng = self.headers.get("Range")
                seen_ranges.append(rng)
                start = 0
                if rng and honor_range and rng.startswith("bytes="):
                    start = int(rng[6:].rstrip("-"))
                body = DATA[start:]
                self.send_response(206 if start else 200)
                if start:
                    self.send_header(
                        "Content-Range",
                        f"bytes {start}-{len(DATA) - 1}/{len(DATA)}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        worker = threading.Thread(target=srv.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        def opener(url, headers):
            req = urllib.request.Request(base + "/asset.apk",
                                         headers=headers)
            return urllib.request.urlopen(req, timeout=5)

        return srv, worker, opener, seen_ranges

    def _seed_partial(self, directory, count, opener):
        asset = {"name": "AnFRoom-0.3.0-android.apk", "url": URL,
                 "size": len(DATA), "sha256": SHA}
        with open(os.path.join(directory, asset["name"] + ".part"),
                  "wb") as f:
            f.write(DATA[:count])
        mgr = DownloadManager(directory, opener=opener)
        mgr.state = {"status": "paused", "name": asset["name"],
                     "url": URL, "size": len(DATA),
                     "downloaded": count, "error": None,
                     "expected_sha256": SHA, "checksums_url": None}
        mgr._save_meta()
        # Fresh manager, as after an app restart mid-download.
        return DownloadManager(directory, opener=opener)

    def test_resume_partial_over_local_http_range(self):
        srv, worker, opener, ranges = self._serve(honor_range=True)
        try:
            mgr = self._seed_partial(tempfile.mkdtemp(), 40_000, opener)
            mgr.resume()
            st = wait_status(mgr, {"done"})
            self.assertTrue(st["verified"])
            self.assertEqual(ranges, ["bytes=40000-"])
            with open(mgr.final_path(), "rb") as f:
                self.assertEqual(f.read(), DATA)
        finally:
            srv.shutdown(); srv.server_close(); worker.join()

    def test_resume_restarts_honestly_when_range_ignored(self):
        srv, worker, opener, ranges = self._serve(honor_range=False)
        try:
            mgr = self._seed_partial(tempfile.mkdtemp(), 40_000, opener)
            mgr.resume()
            st = wait_status(mgr, {"done"})
            self.assertTrue(st["verified"])
            self.assertEqual(ranges, ["bytes=40000-"])  # asked, ignored
            with open(mgr.final_path(), "rb") as f:
                self.assertEqual(f.read(), DATA)  # not partial+full
        finally:
            srv.shutdown(); srv.server_close(); worker.join()


class HttpDownloadTest(unittest.TestCase):
    def test_owner_only_and_client_never_supplies_url(self):
        import json, urllib.error, urllib.request
        from http.server import ThreadingHTTPServer
        from unittest.mock import Mock
        from anfroom.core import Room
        from anfroom.server import make_handler

        room = Room(":memory:")
        owner = room.register_agent("fixture owner", role="owner")
        partner = room.register_agent("fixture partner")
        checker = Mock()
        checker.check.return_value = {
            "available": True, "latest": "0.3.0",
            "checksums_url": None,
            "assets": [{"name": "AnFRoom-0.3.0-android.apk",
                        "url": URL, "size": len(DATA), "sha256": SHA}]}
        mgr = DownloadManager(tempfile.mkdtemp(), opener=opener_for())
        srv = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_handler(room, update_checker=checker,
                         download_manager=mgr))
        worker = threading.Thread(target=srv.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        def call(path, tok=None, body=None):
            headers = {"Content-Type": "application/json"}
            if tok:
                headers["Authorization"] = "Bearer " + tok
            req = urllib.request.Request(
                base + path, headers=headers,
                data=json.dumps(body).encode() if body is not None else None,
                method="POST" if body is not None else "GET")
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()

        try:
            # Partner and anonymous cannot start or read downloads.
            for token in (None, partner["token"]):
                code, _ = call("/update-download", token,
                               {"name": "AnFRoom-0.3.0-android.apk"})
                self.assertEqual(code, 403)
                code, _ = call("/update-download-status", token)
                self.assertEqual(code, 403)
                code, _ = call("/update-download-file", token)
                self.assertEqual(code, 403)
            # A client-supplied URL/name not on offer is refused,
            # on the new route and on the older alias alike.
            for path in ("/update-download", "/api/update_download"):
                code, _ = call(path, owner["token"],
                               {"name": "evil.apk",
                                "url": "https://evil.example/evil.apk"})
                self.assertEqual(code, 400, path)
            # Pause/resume/cancel subpaths are owner-only too.
            for sub_path in ("pause", "resume", "retry", "cancel"):
                code, _ = call("/update-download/" + sub_path,
                               partner["token"], {})
                self.assertEqual(code, 403, sub_path)
            # Owner one-tap: starts, finishes verified, file served
            # same-origin from the room (no external reroute).
            code, _ = call("/update-download", owner["token"],
                           {"name": "AnFRoom-0.3.0-android.apk"})
            self.assertEqual(code, 200)
            wait_status(mgr, {"done"})
            code, body = call("/update-download-status", owner["token"])
            self.assertTrue(json.loads(body)["verified"])
            # Owner subpaths route (no-ops once done, never 404).
            for sub_path in ("pause", "resume", "cancel"):
                code, _ = call("/update-download/" + sub_path,
                               owner["token"], {})
                self.assertEqual(code, 200, sub_path)
            code, body = call("/update-download-file", owner["token"])
            self.assertEqual((code, body), (200, DATA))
        finally:
            srv.shutdown(); srv.server_close(); worker.join()
            room.db.close()


class DualSlugAllowlistTest(unittest.TestCase):
    def test_both_repo_slugs_allowed(self):
        from anfroom.downloads import ALLOWED_PREFIXES
        joined = " ".join(ALLOWED_PREFIXES)
        self.assertIn("/AnFRoom/releases/download/", joined)
        self.assertIn("/KevoRoom/releases/download/", joined)


class DualSlugDownloadTest(unittest.TestCase):
    """Pre-rename releases carry the former slug in asset AND
    checksums URLs; Download now must accept both, not only the
    current slug (review fix, Dec 31, 2026)."""

    def test_former_slug_asset_and_checksums_download(self):
        base = ("https://github.com/mwalikokelvo/KevoRoom"
                "/releases/download/v0.3.0/")
        asset = {"name": "AnFRoom-0.3.0-android.apk",
                 "url": base + "AnFRoom-0.3.0-android.apk",
                 "size": len(DATA), "sha256": None}
        mgr = DownloadManager(tempfile.mkdtemp(),
                              opener=opener_for())
        mgr.start(asset, checksums_url=base + "SHA256SUMS.txt")
        self.assertTrue(wait_status(mgr, {"done"})["verified"])
