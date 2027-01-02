import json, threading, unittest, urllib.error, urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import Mock

from anfroom import __version__
from anfroom.core import Room
from anfroom.server import STATIC, make_handler
from anfroom.update_check import (CACHE_SECONDS,
                                    FAILURE_CACHE_SECONDS,
                                    UpdateChecker, brief_notes,
                                    is_newer, parse_semver, release_info,
                                    should_prompt)


def payload(tag="v0.2.0", **over):
    base = {"tag_name": tag, "name": "Room 0.2.0", "draft": False,
            "published_at": "2026-12-22T00:00:00Z",
            "body": "Notes <script>alert(1)</script> " + "x" * 900,
            "html_url": "https://github.com/mwalikokelvo/AnFRoom"
                        "/releases/tag/v0.2.0",
            "assets": [
                {"name": "checksums.sha256", "size": 90,
                 "browser_download_url": "https://github.com/"
                 "mwalikokelvo/AnFRoom/releases/download/v0.2.0/"
                 "checksums.sha256"},
                {"name": "anfroom.zip", "size": 123456,
                 "browser_download_url": "https://github.com/"
                 "mwalikokelvo/AnFRoom/releases/download/v0.2.0/"
                 "anfroom.zip"}]}
    base.update(over)
    return base


class SemverTest(unittest.TestCase):
    def test_newer_equal_older(self):
        self.assertTrue(is_newer("v0.2.0", "0.1.0"))
        self.assertTrue(is_newer("1.0.0", "0.9.9"))
        self.assertFalse(is_newer("0.1.0", "0.1.0"))
        self.assertFalse(is_newer("v0.1.0", "0.1.0"))
        self.assertFalse(is_newer("0.0.9", "0.1.0"))

    def test_prerelease_ordering(self):
        self.assertTrue(is_newer("0.2.0", "0.2.0-rc.1"))
        self.assertFalse(is_newer("0.2.0-rc.1", "0.2.0"))
        self.assertTrue(is_newer("0.2.0-rc.2", "0.2.0-rc.1"))
        self.assertTrue(is_newer("0.2.0-rc.10", "0.2.0-rc.2"))
        self.assertTrue(is_newer("0.2.0-beta", "0.2.0-alpha.1"))
        self.assertTrue(is_newer("0.2.0+build9", "0.1.0"))
        self.assertFalse(is_newer("0.1.0+build9", "0.1.0"))

    def test_malformed_versions(self):
        for bad in ("", "v1", "1.2", "a.b.c", "1.2.3-", None, 123, {}):
            self.assertIsNone(parse_semver(bad), bad)
            self.assertFalse(is_newer(bad, "0.1.0"), bad)


class ReleaseInfoTest(unittest.TestCase):
    def test_newer_release_sanitised(self):
        info = release_info(payload(), "0.1.0")
        self.assertTrue(info["available"])
        self.assertEqual(info["latest"], "0.2.0")
        self.assertEqual(info["current"], "0.1.0")
        self.assertIsInstance(info["notes"], list)
        self.assertLessEqual(len(info["notes"]), 3)
        # Licence restored folded in More detail, not deleted.
        self.assertIn("licence", info)
        from anfroom.server import STATIC_FILES
        self.assertEqual(STATIC_FILES["/update.css"],
                         ("update.css", "text/css; charset=utf-8"))
        # Payload contract: server emits assets, client reads assets.
        self.assertIn("assets", info)
        client = (STATIC / "update.js").read_text(encoding="utf-8")
        self.assertIn("info.assets", client)
        self.assertNotIn("info.list", client)
        # Checked-copy branches pinned: pinned, sums-only, none,
        # and unverified install is labelled as such.
        for text in ("Checked before install.",
                     "Published sums must check it before install.",
                     "Sums must list and match it, or install is blocked.",
                     "Published sums couldn't be checked",
                     "Retry check",
                     "No published check for this file.",
                     "Install unverified update",
                     # Spaced Chrome OS / reported platform never
                     # falls through to a guessed Linux build.
                     r"chrome\s?os", "userAgentData?.platform"):
            self.assertIn(text, client)
        # Fail-closed sums are never copy-dressed as optional, and
        # the raw error code is never the user-facing message.
        self.assertNotIn("checked when they list", client)
        self.assertNotIn("checked when listed", client)
        # Chooser disable selector must match the created class.
        import re as _re
        created = _re.search(r'"row (update-[a-z]+)"', client).group(1)
        self.assertIn("choices.querySelectorAll", client)
        self.assertNotIn("update-choices", client)
        downloads = (STATIC.parent / "downloads.py").read_text()
        self.assertIn("checksum_unavailable", downloads)
        # Checksum asset skipped; the real asset is offered with size.
        self.assertEqual(info["asset"]["name"], "anfroom.zip")
        self.assertEqual(info["asset"]["size"], 123456)

    def test_brief_notes_max_three_plain_no_platform_wall(self):
        body = ("## Download\n- Windows: run the .exe\n"
                "- Android: install the APK\n## What changed\n"
                "- **Faster** sync\n- [Clearer](https://example.com) popup\n"
                "- Fixed a crash\n- A fourth change\n"
                "SHA256SUMS below; verify the checksum.\n"
                "## Linux\n- Linux-only fix\n")
        self.assertEqual(brief_notes(body),
                         ["Faster sync", "Clearer popup", "Fixed a crash"])
        self.assertEqual(brief_notes(None), [])
        self.assertLessEqual(len(brief_notes("x" * 900)[0]), 90)

    def test_brief_notes_video_regression_no_other_platform(self):
        # Jan 1 owner video, Windows: popup showed macOS Apple
        # Silicon instructions and raw ** markdown from the old
        # server's release body. Brief notes must carry neither.
        body = ("# AnFRoom\n## Download\n"
                "- **macOS (Apple Silicon):** open the .dmg\n"
                "- **Windows:** run the .exe\n"
                "## What changed\n- **Faster** room sync\n")
        notes = brief_notes(body)
        self.assertEqual(notes, ["Faster room sync"])
        joined = " ".join(notes)
        for banned in ("macOS", "Apple", "**", "#", "Windows"):
            self.assertNotIn(banned, joined)

    def test_brief_notes_heading_state_and_walls(self):
        # Setext/bold/quoted/no-space headings open a skipped
        # section; subheadings of a skipped section stay skipped;
        # a generic heading recovers.
        for head in ("Download\n===", "**Download**", "> ## Download",
                     "##Download", "## Download\n### Fixes"):
            body = head + "\nRun the setup wizard\n" \
                "## What changed\n- Faster sync\n"
            self.assertEqual(brief_notes(body), ["Faster sync"], head)
        nested = ("## Changes\n### Android\n#### Fixes\n"
                  "- Secret thing\n### Details\n- Faster sync\n")
        self.assertEqual(brief_notes(nested), ["Faster sync"])
        # Walls: plural checksums, bare digest, reference links,
        # tables, rules, fences, indented code, HTML comments,
        # bare platform builds, www links, nested image-links.
        walls = ("- SHA256SUMS\n- checksums: abc\n- " + "a" * 64 +
                 "\n- [Release notes][1]\n[1]: https://e.com\n"
                 "File | Size\n---|---\n---\n~~~\ncertutil x\n~~~\n"
                 "    certutil x\n<!-- hidden\nsecret\n-->\n"
                 "- APK build\n- iPhone build\n- Win64 build\n"
                 "- See www.example.com\n"
                 "- [![alt](x.png)](https://e.com)\n- Faster sync\n")
        self.assertEqual(brief_notes(walls), ["Faster sync"])
        details = ("<details><summary>Windows</summary>\n"
                   "Run the setup wizard\n</details>\n- Faster sync\n")
        self.assertEqual(brief_notes(details), ["Faster sync"])

    def test_brief_notes_mentions_are_not_walls(self):
        # Genuine changes merely naming a noise word stay; a
        # heading naming one is not a download section either.
        body = ("## Machine learning fixes\n- Install is faster\n"
                "- Download resumes after pause\n"
                "- Verify button is clearer\n")
        self.assertEqual(brief_notes(body),
                         ["Install is faster",
                          "Download resumes after pause",
                          "Verify button is clearer"])
        self.assertEqual(brief_notes(
            "## Installation improvements\n- Faster sync\n"),
            ["Faster sync"])
        # Deduped, checkbox marks stripped, cap lets a short
        # later bullet fit instead of stopping at a long one.
        self.assertEqual(brief_notes(
            "- [ ] Faster sync\n- Faster sync\n- Clearer popup\n"),
            ["Faster sync", "Clearer popup"])
        long = "- " + "word " * 17 + "\n- " + "word " * 17 + \
            "\n- " + "word " * 17 + "\n- Short fix\n"
        notes = brief_notes(long)
        self.assertLessEqual(len(notes), 3)
        self.assertLessEqual(len(" ".join(notes)), 240)
        self.assertIn("Short fix", notes)

    def test_brief_notes_plural_headings_and_os_lines(self):
        # Plural download/install headings and platform/OS sections
        # are walls, in every heading shape; generic lines under
        # them must not leak as What's new.
        for head in ("## Downloads", "## Installations", "Downloads:",
                     "**Installations**", "## Downloads\n### Fixes",
                     "## Platforms", "## Operating systems", "## OS",
                     "## Chrome", "## Chromebooks", "## Crostinis",
                     "## Chrome OSes", "## CrOSes", "## OSes",
                     "## Chromes", "## Chromes'", "## Chrome's",
                     "## CrOS's", "## Linuxes", "## macOSes",
                     "## Systems", "## Supported OSes",
                     "## iPhones", "## Supported platforms",
                     "## System requirements"):
            # Neutral leak line: a wall-shaped line would drop on
            # its own and hide a heading-state leak.
            body = head + "\nSecret folded thing\n" \
                "## What changed\n- Faster sync\n"
            self.assertEqual(brief_notes(body), ["Faster sync"], head)
        # Plural/OS label lines drop; genuine mentions stay.
        body = ("- Downloads below\n- Installations: run setup\n"
                "- Chrome OS: use the web version\n"
                "- Chrome_OS build ready\n- OSes: pick yours\n"
                "- Operating systems listed below\n"
                "- OS build for every device\n"
                "- Chromebooks get a separate build\n"
                "- Chromes get a separate build\n"
                "- Chromes' build is ready\n"
                "- Chrome's build is ready\n"
                "- CrOSes get a separate build\n"
                "- CrOS's build is ready\n"
                "- Downloads resume after pause\n"
                "- Installations are faster\n- Faster sync\n")
        self.assertEqual(brief_notes(body),
                         ["Downloads resume after pause",
                          "Installations are faster", "Faster sync"])
        self.assertEqual(brief_notes(
            "## Downloads speed\n- Faster sync\n"), ["Faster sync"])
        self.assertEqual(brief_notes(
            "## Platform picker\n- Faster sync\n"), ["Faster sync"])

    def test_brief_notes_details_blocks_never_leak(self):
        # Folded detail drops whole: summary-less, generic summary,
        # same-line, nested and unclosed blocks alike. Closing a
        # block must not reopen a skipped section around it.
        cases = [
            ("<details>\nRun the setup wizard\n</details>\n"
             "- Faster sync\n", ["Faster sync"]),
            ("<details><summary>More</summary>\nRun the setup wizard\n"
             "</details>\n- Faster sync\n", ["Faster sync"]),
            ("<details>Run the setup wizard</details>\n"
             "- Faster sync\n", ["Faster sync"]),
            ("<details>\n<details>\nRun the setup wizard\n</details>\n"
             "Still folded\n</details>\n- Faster sync\n",
             ["Faster sync"]),
            ("<details open>\nRun the setup wizard\n- Faster sync\n",
             []),
            ("## Downloads\n<details><summary>More</summary>\n"
             "Run setup\n</details>\nRun the setup wizard\n"
             "## What changed\n- Faster sync\n", ["Faster sync"]),
            ("- Faster sync <details>Run setup</details>\n"
             "- Clearer popup\n", ["Faster sync", "Clearer popup"]),
            ("</details>\n- Faster sync\n", ["Faster sync"]),
            ("- Faster sync\n<details>\nRun the setup wizard\n"
             "</details>\n- Clearer popup\n",
             ["Faster sync", "Clearer popup"]),
        ]
        for body, want in cases:
            self.assertEqual(brief_notes(body), want, body)

    def test_equal_older_draft_and_malformed_are_silent(self):
        for bad in (payload("v0.1.0"), payload("v0.0.1"),
                    payload(draft=True), payload(tag_name="junk"),
                    None, [], "x", {}):
            self.assertFalse(release_info(bad, "0.1.0")["available"])

    def test_hostile_urls_and_assets_dropped(self):
        info = release_info(payload(
            html_url="https://evil.example/releases/tag/v0.2.0",
            assets=[{"name": "x.zip", "size": -1,
                     "browser_download_url": "https://evil.example/x"}]),
            "0.1.0")
        self.assertTrue(info["available"])  # popup still shows
        # No release-page route is carried in the payload at all.
        self.assertNotIn("release_url", info)
        # Hostile asset dropped; pinned source zip is the download.
        self.assertNotIn("evil.example", info["asset"]["url"])
        self.assertEqual(info["asset"]["url"],
            "https://github.com/mwalikokelvo/AnFRoom/archive/"
            "refs/tags/v0.2.0.zip")


class CheckerTest(unittest.TestCase):
    def checker(self, fetcher, env=None):
        return UpdateChecker(fetcher=fetcher, environ=env or {},
                             current="0.1.0", tag_fetcher=lambda: None)

    def test_offline_404_ratelimit_malformed_silent(self):
        def boom(url, headers):
            raise OSError("offline")
        cases = [boom,
                 lambda u, h: (404, b'{"message":"Not Found"}'),
                 lambda u, h: (403, b"rate limit"),
                 lambda u, h: (429, b"rate limit"),
                 lambda u, h: (200, b"not json"),
                 lambda u, h: (200, b"x" * 300000)]
        for fetcher in cases:
            out = self.checker(fetcher).check(now=1000)
            self.assertFalse(out["available"])
            self.assertEqual(out["current"], "0.1.0")

    def test_cached_six_hours_and_token_server_side_only(self):
        calls = []

        def fetch(url, headers):
            calls.append((url, headers))
            return 200, json.dumps(payload()).encode()

        checker = self.checker(fetch, {"ANFROOM_GITHUB_TOKEN": "sekrit"})
        first = checker.check(now=1000)
        again = checker.check(now=1000 + CACHE_SECONDS - 1)
        self.assertEqual(len(calls), 1)  # clients cannot hammer GitHub
        self.assertEqual(first, again)
        checker.check(now=1000 + CACHE_SECONDS)
        self.assertEqual(len(calls), 2)
        self.assertIn("/repos/mwalikokelvo/AnFRoom/releases/latest",
                      calls[0][0])
        self.assertNotIn("sekrit", json.dumps(first))

    def test_multi_platform_assets_never_guess(self):
        # v0.2.0 order: APK first. A desktop must not be handed it.
        names = ["AnFRoom-0.2.0-android.apk",
                 "AnFRoom-0.2.0-windows-x64.exe",
                 "AnFRoom-0.2.0-linux-x86_64.AppImage",
                 "SHA256SUMS.txt"]
        assets = [{"name": n, "size": 10, "browser_download_url":
                   "https://github.com/mwalikokelvo/AnFRoom/releases/"
                   "download/v0.2.0/" + n} for n in names]
        info = release_info(payload("v0.2.0", assets=assets), "0.1.1")
        self.assertTrue(info["available"])
        self.assertIsNone(info["asset"])  # ambiguous: client chooses
        self.assertEqual([a["name"] for a in info["assets"]], names[:3])

    def test_no_token_path_and_bad_token_fallback(self):
        seen = []
        def fetch(url, headers):
            seen.append(dict(headers))
            if "Authorization" in headers:
                return 401, b'{"message":"Bad credentials"}'
            return 200, json.dumps(payload("v0.1.1")).encode()
        # Public repo: no token at all still detects 0.1.0 -> 0.1.1.
        out = self.checker(fetch).check(now=1000)
        self.assertTrue(out["available"])
        self.assertEqual(out["latest"], "0.1.1")
        self.assertEqual(out["status"], "update_available")
        self.assertNotIn("Authorization", seen[0])
        # Expired token retries once unauthenticated, never leaks.
        seen.clear()
        out = self.checker(
            fetch, {"ANFROOM_GITHUB_TOKEN": "expired"}).check(now=1000)
        self.assertTrue(out["available"])
        self.assertEqual(len(seen), 2)
        self.assertNotIn("Authorization", seen[1])
        self.assertNotIn("expired", json.dumps(out))

    def test_same_version_silent_and_honest_status(self):
        def fetch(url, headers):
            return 200, json.dumps(payload("v0.1.1")).encode()
        same = UpdateChecker(fetcher=fetch, environ={},
                             current="0.1.1").check(now=1000)
        self.assertFalse(same["available"])  # no prompt loop
        self.assertEqual(same["status"], "up_to_date")
        self.assertEqual(same["latest"], "0.1.1")
        def boom(url, headers):
            raise OSError("offline")
        out = self.checker(boom).check(now=1000)
        self.assertEqual((out["status"], out["reason"]),
                         ("unavailable", "offline"))
        out = UpdateChecker(fetcher=lambda u, h: (429, b"slow"), environ={}, current="0.1.0", tag_fetcher=lambda: None).check(now=1000)
        self.assertEqual((out["status"], out["reason"]),
                         ("unavailable", "rate_limited"))
        self.assertIn("checked_at", out)

    def test_rate_limit_falls_back_to_tag_redirect(self):
        # Live: unauthenticated API 403s on shared IPs. Detection
        # must still prompt via the pinned releases/latest redirect.
        out = UpdateChecker(
            fetcher=lambda u, h: (403, b"rate limit"), environ={},
            current="0.1.1", tag_fetcher=lambda: "v0.2.0").check(now=1)
        self.assertTrue(out["available"])
        self.assertEqual(out["latest"], "0.2.0")
        # Dec 28 rule: never reroute to the release page. The pinned
        # source zip (known from the tag alone) downloads in-app and
        # the payload is labelled rate_limited for a re-check offer.
        self.assertTrue(out["rate_limited"])
        self.assertEqual(out["asset"]["name"],
                         "AnFRoom-0.2.0-source.zip")
        self.assertTrue(out["asset"]["url"].startswith(
            "https://github.com/mwalikokelvo/AnFRoom/archive/"))
        same = UpdateChecker(
            fetcher=lambda u, h: (429, b""), environ={},
            current="0.2.0", tag_fetcher=lambda: "v0.2.0").check(now=1)
        self.assertEqual(same["status"], "up_to_date")
        dead = UpdateChecker(
            fetcher=lambda u, h: (403, b""), environ={},
            current="0.1.1", tag_fetcher=lambda: None).check(now=1)
        self.assertEqual((dead["status"], dead["reason"]),
                         ("unavailable", "rate_limited"))

    def test_failure_cache_is_short(self):
        calls = []
        def boom(url, headers):
            calls.append(1)
            raise OSError("offline")
        checker = self.checker(boom)
        checker.check(now=1000)
        checker.check(now=1000 + FAILURE_CACHE_SECONDS - 1)
        self.assertEqual(len(calls), 1)
        checker.check(now=1000 + FAILURE_CACHE_SECONDS)
        self.assertEqual(len(calls), 2)  # recovers, not stuck 6h

    def test_disabled_never_fetches(self):
        def fetch(url, headers):
            raise AssertionError("must not fetch")
        out = self.checker(fetch, {"ANFROOM_UPDATE_CHECK": "off"})
        result = out.check(now=1)
        self.assertFalse(result["available"])
        self.assertEqual(result["status"], "disabled")


class DualSlugTest(unittest.TestCase):
    """Repo-rename window: both slugs work, in either order."""

    def checker(self, fetcher, environ=None):
        return UpdateChecker(fetcher=fetcher, environ=environ or {},
                             current="0.1.0",
                             tag_fetcher=lambda: None)

    def test_former_slug_used_until_rename(self):
        urls = []
        def fetch(url, headers):
            urls.append(url)
            if "/AnFRoom/" in url:
                return 404, b"{}"
            return 200, json.dumps(payload()).encode()
        out = self.checker(fetch).check(now=1000)
        self.assertTrue(out["available"])
        self.assertEqual(len(urls), 2)
        self.assertIn("/KevoRoom/", urls[1])

    def test_assets_under_either_slug_accepted(self):
        for slug in ("AnFRoom", "KevoRoom"):
            assets = [{"name": "AnFRoom-0.2.0-android.apk", "size": 10,
                       "browser_download_url":
                       "https://github.com/mwalikokelvo/" + slug +
                       "/releases/download/v0.2.0/"
                       "AnFRoom-0.2.0-android.apk"}]
            info = release_info(payload("v0.2.0", assets=assets),
                                "0.1.1")
            self.assertEqual(len(info["assets"]), 1, slug)

    def test_legacy_env_names_still_read(self):
        def fetch(url, headers):
            raise AssertionError("must not fetch")
        out = self.checker(fetch, {"KEVOROOM_UPDATE_CHECK": "off"})
        self.assertEqual(out.check(now=1)["status"], "disabled")

    def test_source_zip_uses_slug_release_lives_under(self):
        # No assets, release still under the former slug (pre-rename):
        # the pinned source zip must point there, not at a slug that
        # does not exist yet. Hostile html_url falls back pinned.
        former = payload("v0.2.0", assets=[], html_url=
            "https://github.com/mwalikokelvo/KevoRoom"
            "/releases/tag/v0.2.0")
        info = release_info(former, "0.1.1")
        self.assertTrue(info["asset"]["url"].startswith(
            "https://github.com/mwalikokelvo/KevoRoom/archive/"))
        hostile = payload("v0.2.0", assets=[], html_url=
            "https://evil.example/KevoRoom/releases/tag/v0.2.0")
        info = release_info(hostile, "0.1.1")
        self.assertTrue(info["asset"]["url"].startswith(
            "https://github.com/mwalikokelvo/AnFRoom/archive/"))

    def test_rate_limit_source_zip_uses_redirect_slug(self):
        checker = UpdateChecker(
            fetcher=lambda u, h: (429, b""), environ={},
            current="0.1.0",
            tag_fetcher=lambda: ("v0.2.0", "KevoRoom"))
        out = checker.check(now=1)
        self.assertTrue(out["rate_limited"])
        self.assertTrue(out["asset"]["url"].startswith(
            "https://github.com/mwalikokelvo/KevoRoom/archive/"))


class PromptRuleTest(unittest.TestCase):
    def test_skip_and_snooze(self):
        self.assertTrue(should_prompt("0.2.0", now=100))
        self.assertFalse(should_prompt("0.2.0", skipped="0.2.0", now=100))
        # A newer version than the skipped one pops again.
        self.assertTrue(should_prompt("0.3.0", skipped="0.2.0", now=100))
        self.assertFalse(should_prompt("0.2.0", snooze_until=200, now=100))
        self.assertTrue(should_prompt("0.2.0", snooze_until=200, now=200))
        self.assertFalse(should_prompt(None, now=100))


class HttpAndUiTest(unittest.TestCase):
    def test_update_check_route_and_popup_wiring(self):
        room = Room(":memory:")
        owner = room.register_agent("fixture owner", role="owner")
        partner = room.register_agent("fixture partner")
        revoked = room.token_issue(room.auth(owner["token"]), owner["agent_id"])
        room.token_revoke(room.auth(owner["token"]), revoked["token_id"])
        upstream_calls = []
        def fake_fetch(url, headers):
            upstream_calls.append(url)
            return 200, json.dumps(payload(name="Synthetic private update\x01")).encode()
        checker = UpdateChecker(fetcher=fake_fetch, environ={}, current="0.1.0")
        checker.check = Mock(wraps=checker.check)
        srv = ThreadingHTTPServer(
            ("127.0.0.1", 0), make_handler(room, update_checker=checker))
        worker = threading.Thread(target=srv.serve_forever, daemon=True)
        worker.start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            def request(token=None, **headers):
                if token is not None:
                    headers["Authorization"] = "Bearer " + token
                return urllib.request.urlopen(
                    urllib.request.Request(base + "/update-check", headers=headers),
                    timeout=5)
            def deny(token=None, **headers):
                with self.assertRaises(urllib.error.HTTPError) as ex:
                    request(token, **headers)
                with ex.exception as response:
                    self.assertEqual(response.code, 403)
                    self.assertEqual(response.headers.get("Cache-Control"), "no-store")
                    self.assertEqual(set(json.load(response)), {"error"})
            for token in (None, "invalid fixture", partner["token"], revoked["token"]):
                with self.subTest(denied=token is None):
                    deny(token)
            deny(owner["token"], Origin="https://untrusted.example")
            self.assertEqual(upstream_calls, [])
            checker.check.assert_not_called()
            with request(owner["token"], Origin=base) as response:
                self.assertEqual(response.headers.get("Cache-Control"), "no-store")
                data = json.load(response)
            self.assertTrue(data["available"])
            self.assertEqual(data["latest"], "0.2.0")
            self.assertEqual(data["name"], "Synthetic private update")
            self.assertNotIn("\x01", data["name"])
            self.assertEqual(len(upstream_calls), 1)
            # No private details can be read back from the populated cache.
            deny()
            self.assertEqual(len(upstream_calls), 1)
            checker.check.assert_called_once_with(force=False)
        finally:
            srv.shutdown()
            srv.server_close()
            worker.join()
            room.db.close()
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        for text in ("/update-check", "anfroom-update-skip",
                     "anfroom-update-snooze", "21600000", '"/update.js"'):
            self.assertIn(text, app)
        # Dialog moved verbatim to lazy update.js (shell cap intact).
        update = (STATIC / "update.js").read_text(encoding="utf-8")
        for text in ("Download now", "Remind me later", "Skip version",
                     "update-dialog"):
            self.assertIn(text, update)
        self.assertIn('mode: "same-origin"', app)
        self.assertIn('if (!token || !lastDashboard) {', app)
        # Owner-switch fence: a check started for the old owner
        # must not pop the dialog for the new one.
        self.assertIn("gen !== generation", app)
        self.assertIn('"/update-download"', update)
        self.assertNotIn("/api/update_download", update)
        self.assertNotIn("release_url", update)
        self.assertIn('headers: {"Authorization": "Bearer " + token}', app)
        self.assertNotIn("innerHTML", app)
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".update-dialog", css)
        self.assertIn("backdrop-filter", css)
        self.assertIn("prefers-reduced-transparency", css)
        self.assertTrue(parse_semver(__version__))
        # Bump with every release tag, or installs prompt forever
        # for the version they already run (v0.1.1 shipped 0.1.0).
        self.assertEqual(__version__, "0.2.2")  # bump with release tag
        self.assertIn("python -m anfroom", update)
        self.assertIn("Rollback is the old folder", update)
        self.assertIn("pickUpdateAsset", update)
        self.assertIn('"cancel"', update)  # Esc snoozes like Remind me later
        self.assertNotIn("innerHTML", update)
        # Declutter folds, never deletes: licence/file/checksum/
        # other-build chooser live in collapsed More detail.
        for text in ('el("details"', '"More detail"', "info.licence",
                     "info.name", "Published:", "SHA-256 verified",
                     "update-chooser", "No build for this device"):
            self.assertIn(text, update)
        # Manual check answers every outcome and bypasses
        # skip/snooze/shown-once; load failure is said, not silent.
        for text in ("manual: true", "signed_out", "load_failed",
                     "rate-limited", "no build",
                     "showUpdate(info, force)"):
            self.assertIn(text, update + app)
        self.assertIn("opts?.manual", app)
        self.assertIn("s.onerror", app)
        # Download yields its panel immediately, with every control.
        for text in ("Starting download in app", '"Pause"', '"Resume"',
                     "Cancel download", "Retry download",
                     "Install update", "No download is running"):
            self.assertIn(text, update)
        self.assertNotIn("window.open", update)  # never rerouted


class PopupBehaviorTest(unittest.TestCase):
    def test_popup_behavior_executed_in_node(self):
        # Executed regression, not string pins: Chrome OS never
        # guesses a Linux build, chooser pick enables Download,
        # Cancel/failure re-enable the chooser, picking after a
        # checksum failure resets Retry, sums failure is plain
        # words (no raw code), Later snoozes 24h, shown-once holds
        # and manual force reopens.
        import shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node unavailable")
        script = r"""
const fs = require('fs'), assert = require('assert');
class El { constructor(t){this.tagName=t;this.children=[];this.className='';
  this._text='';this.listeners={};this.disabled=false;this.hidden=false;}
  set textContent(v){this._text=String(v);this.children=[];}
  get textContent(){return this._text+' '+
    this.children.map(c=>c.textContent).join(' ');}
  append(...cs){cs.forEach(c=>{c.parent=this;this.children.push(c);});}
  insertBefore(c,r){const i=this.children.indexOf(r);
    this.children.splice(i<0?this.children.length:i,0,c);c.parent=this;}
  setAttribute(k,v){this[k]=v;}
  addEventListener(k,f){(this.listeners[k]??=[]).push(f);}
  async click(){for(const f of this.listeners.click||[])
    await f({currentTarget:this});}
  querySelectorAll(s){const o=[];const w=e=>e.children.forEach(c=>{
    if(s==='button'&&c.tagName==='button')o.push(c);w(c);});w(this);return o;}
  focus(){} showModal(){this.open=true;}
  close(){(this.listeners.close||[]).forEach(f=>f());}
  remove(){if(this.parent)this.parent.children=
    this.parent.children.filter(c=>c!==this);} }
let dialogs = [];
global.document = {getElementById:()=>null,
  createElement:t=>new El(t), head:new El('head'), body:new El('body')};
global.el = (t,text,cls)=>{const e=new El(t); if(text)e.textContent=text;
  if(cls)e.className=cls; if(t==='dialog')dialogs.push(e); return e;};
global.navigator = {userAgent:'Mozilla/5.0 (X11; CrOS x86_64) Chrome/120',
  userAgentData:{platform:'Chrome OS'}, maxTouchPoints:0};
const store = {tok:'x'};
global.localStorage = {getItem:k=>store[k]??null,
  setItem:(k,v)=>store[k]=String(v)};
global.tokenKey='tok'; global.updateSnoozeKey='snooze';
global.updateSkipKey='skip';
let mode = 'downloading';
global.fetch = async (path) => ({ok:true, json:async()=>(
  path.endsWith('/cancel') ? {status:'cancelled',name:'app-linux.tar.gz'}
  : mode === 'failed' ? {status:'failed',name:'app-linux.tar.gz',
                         error:'checksum_unavailable'}
  : {status:'downloading',name:'app-linux.tar.gz',percent:10,
     downloaded:10,size:100})});
eval(fs.readFileSync(process.argv[1],'utf8'));
const info = {latest:'9.9.9',current:'0.1.0',notes:['Faster sync'],
  licence:'Free',checksums_url:'https://x/SHA256SUMS.txt',assets:[
  {name:'app-linux.tar.gz',size:100,sha256:null},
  {name:'app.apk',size:50,sha256:null}]};
(async () => {
  showUpdate(info, true);
  const dlg = dialogs[0];
  const by = t => dlg.querySelectorAll('button')
    .find(b=>b.textContent.startsWith(t));
  assert(by('No build') && by('No build').disabled, 'CrOS guessed a build');
  await by('app-linux').click();
  assert(by('Download now') && !by('Download now').disabled);
  await by('Download now').click();
  assert(by('app.apk').disabled, 'chooser live while downloading');
  await by('Cancel download').click();
  assert(!by('app.apk').disabled, 'Cancel left chooser disabled');
  assert(dlg.textContent.includes('Cancelled; partial removed.'));
  mode = 'failed';
  await by('Download now').click();
  assert(by('Retry check'), 'no Retry check after sums failure');
  assert(dlg.textContent.includes("Published sums couldn't be checked"));
  assert(!dlg.textContent.includes('checksum_unavailable'), 'raw code');
  assert(!by('app.apk').disabled, 'failure left chooser disabled');
  await by('app.apk').click();
  assert(by('Download now'), 'pick did not reset Retry label');
  const before = Date.now();
  await by('Remind me later').click();
  const snooze = Number(store.snooze);
  assert(snooze >= before + 86399000 &&
         snooze <= Date.now() + 86401000, 'Later is not 24h');
  const n = dialogs.length;
  showUpdate(info, false);
  assert.equal(dialogs.length, n, 'shown-once broken');
  showUpdate(info, true);
  assert.equal(dialogs.length, n + 1, 'manual force did not reopen');
  console.log('popup behavioral pass');
})().catch(e => { console.error(e); process.exit(1); });
"""
        r = subprocess.run([node, "-e", script,
                            str(STATIC / "update.js")],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("popup behavioral pass", r.stdout)
