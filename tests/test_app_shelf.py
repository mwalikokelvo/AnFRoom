import hashlib
import io
import json
import unittest

from anfroom import app_shelf
from anfroom.qr_svg import qr_matrix, qr_svg

RELEASE = {
    "tag_name": "v0.2.0", "prerelease": False,
    "published_at": "2026-12-27T07:35:51Z", "draft": False,
    "assets": [
        {"name": "AnFRoom-0.2.0-android.apk", "size": 36843205,
         "digest": "sha256:" + "a" * 64,
         "browser_download_url":
             "https://github.com/mwalikokelvo/AnFRoom/releases/"
             "download/v0.2.0/AnFRoom-0.2.0-android.apk"},
        {"name": "AnFRoom-0.2.0-windows-x64.exe", "size": 15290565,
         "browser_download_url":
             "https://github.com/mwalikokelvo/AnFRoom/releases/"
             "download/v0.2.0/AnFRoom-0.2.0-windows-x64.exe"},
        {"name": "SHA256SUMS.txt", "size": 491,
         "browser_download_url":
             "https://github.com/mwalikokelvo/AnFRoom/releases/"
             "download/v0.2.0/SHA256SUMS.txt"},
    ],
}


def opener_for(release):
    def opener(req, timeout=15):
        return io.BytesIO(json.dumps([release]).encode())
    return opener


class ShelfTests(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(app_shelf.classify_asset("x.apk"), "android")
        self.assertEqual(app_shelf.classify_asset("x.ipa"), "ios")
        self.assertEqual(app_shelf.classify_asset("x-windows.zip"),
                         "windows")
        self.assertEqual(app_shelf.classify_asset("x.AppImage"), "linux")
        self.assertEqual(app_shelf.classify_asset("x.dmg"), "macos")
        self.assertIsNone(app_shelf.classify_asset("SHA256SUMS.txt"))

    def test_parse_release_download_stays_on_shelf(self):
        app = app_shelf.APPS[3]
        entry = app_shelf.parse_release(app, RELEASE)
        self.assertEqual(entry["version"], "v0.2.0")
        self.assertEqual(entry["platforms"], ["android", "windows"])
        for a in entry["assets"]:
            self.assertTrue(a["download_path"].startswith(
                "/shelf/download?app=anfroom"))
            self.assertNotIn("github.com", a["download_path"])

    def test_update_verdict_honest(self):
        self.assertEqual(
            app_shelf.update_verdict("0.1.1", "v0.2.0")["state"],
            "update_available")
        self.assertEqual(
            app_shelf.update_verdict("0.2.0", "v0.2.0")["state"],
            "up_to_date")
        self.assertEqual(app_shelf.update_verdict("", "")["state"],
                         "unknown")

    def test_resolve_asset_only_ours(self):
        asset, url = app_shelf.resolve_asset(
            "anfroom", "AnFRoom-0.2.0-android.apk",
            opener=opener_for(RELEASE))
        self.assertEqual(asset["sha256"], "a" * 64)
        with self.assertRaises(ValueError):
            app_shelf.resolve_asset("anfroom", "../secret",
                                    opener=opener_for(RELEASE))
        with self.assertRaises(ValueError):
            app_shelf.resolve_asset("anfroom", "evil.apk",
                                    opener=opener_for(RELEASE))
        with self.assertRaises(ValueError):
            app_shelf.resolve_asset("spotify", "x.apk",
                                    opener=opener_for(RELEASE))

    def test_verify_sha256(self):
        data = b"hello shelf"
        good = hashlib.sha256(data).hexdigest()
        self.assertEqual(app_shelf.verify_sha256(data, good)["state"],
                         "verified")
        self.assertEqual(app_shelf.verify_sha256(data, "b" * 64)["state"],
                         "mismatch")
        self.assertEqual(app_shelf.verify_sha256(data, "")["state"],
                         "unknown")

    def test_ios_guidance_states_7day_limit(self):
        g = app_shelf.guidance(["android"])
        self.assertIn("7 days", g["ios"])
        self.assertIn("3", g["ios"])

    def test_qr_svg_and_matrix(self):
        svg = qr_svg("https://example.invalid/shelf/download?app=anf")
        self.assertIn("<svg", svg)
        version, rows = qr_matrix("HELLO")
        self.assertEqual(version, 1)
        self.assertEqual(len(rows), 21)
        # finder pattern corners dark
        self.assertTrue(rows[0][0] and rows[0][20] and rows[20][0])

    def test_qr_for_rejects_bad_base(self):
        with self.assertRaises(ValueError):
            app_shelf.qr_for("anfroom", "x.apk",
                             "https://evil.example/path?x=1")
        out = app_shelf.qr_for("anfroom", "x.apk",
                               "http://192.168.1.10:8765")
        self.assertIn("/shelf/download?app=anfroom", out["url"])
        self.assertIn("<svg", out["svg"])

    def test_catalog_offline_labelled(self):
        def boom(req, timeout=15):
            raise OSError("offline")
        cat = app_shelf.catalog(opener=boom, now=10**9)
        self.assertEqual(len(cat["apps"]), 4)
        for entry in cat["apps"]:
            self.assertIn("Could not check", entry["fetch_error"])
            self.assertEqual(entry["update"]["state"], "unknown")


if __name__ == "__main__":
    unittest.main()


class DualSlugShelfTest(unittest.TestCase):
    """Shelf resolve must accept the former repo slug pre-rename,
    in both the live and cached paths (review fix, Dec 31, 2026)."""

    def _former_release(self):
        rel = json.loads(json.dumps(RELEASE))
        rel["html_url"] = ("https://github.com/mwalikokelvo/"
                           "KevoRoom/releases/tag/v0.2.0")
        for a in rel["assets"]:
            a["browser_download_url"] = a[
                "browser_download_url"].replace(
                    "/AnFRoom/", "/KevoRoom/")
        return rel

    def test_resolve_former_slug_live_and_cached(self):
        rel = self._former_release()
        asset, url = app_shelf.resolve_asset(
            "anfroom", "AnFRoom-0.2.0-android.apk",
            opener=opener_for(rel))
        self.assertIn("/KevoRoom/releases/download/", url)
        entry = app_shelf.parse_release(app_shelf.APPS[3], rel)
        self.assertEqual(entry["repo_slug"], "KevoRoom")
        saved = app_shelf._CACHE.get("anfroom")
        app_shelf._CACHE["anfroom"] = (0, dict(entry, fetch_error=""))
        try:
            asset, url = app_shelf.resolve_asset(
                "anfroom", "AnFRoom-0.2.0-android.apk")
            self.assertIn("/KevoRoom/releases/download/", url)
        finally:
            if saved is None:
                app_shelf._CACHE.pop("anfroom", None)
            else:
                app_shelf._CACHE["anfroom"] = saved
