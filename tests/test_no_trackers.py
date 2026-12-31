"""No trackers, analytics, session replay, fingerprinting, remote
scripts/fonts/CDN, beacons or third-party iframes may load in the
shipped room, before consent or ever. User-initiated requests (the
relay the owner connects to, GitHub release-metadata update check,
errands the owner asks for) are features, not trackers; what is
banned is any third party observing the room.

Naming a tracker to detect or reject it is not loading it: the
security desk's signature table and the stack desk's skip-verdict
catalog name trackers precisely so they stay out, and a citation
URL in catalog data loads nothing. So browser-loaded and packaging
files (.js/.html/.css/.webmanifest/.gradle/.xml/.txt) keep the full
name ban, while Python backend files are banned from the load
itself: a remote asset tag, a tracker host in src/href/url(), a
server fetch to a tracker host, or an SDK/beacon call. A tracker
injected from Python still fails; a ban-list entry does not.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRACKERS = [
    r"googletagmanager|google-analytics|analytics\.google|\bgtag\s*\(|dataLayer",
    r"connect\.facebook\.net|facebook\.net/.*fbevents|\bfbq\s*\(",
    r"hotjar|fullstory|clarity\.ms|mixpanel|segment\.(io|com)|amplitude\.com",
    r"@sentry|sentry\.io|posthog|analytics\.tiktok|tiktok.*pixel",
    r"fingerprintjs|session[- ]?replay|rrweb|logrocket|plausible\.io|matomo",
    r"fonts\.googleapis|fonts\.gstatic|cdnjs\.cloudflare|unpkg\.com|cdn\.jsdelivr",
    r"sendBeacon",
    r"firebase|crashlytics|\bAD_ID\b|advertising.?id",
]
EXTS = {".py", ".js", ".html", ".css", ".gradle", ".xml", ".txt", ".webmanifest"}
# Python backend: ban the load/call, not the name (see docstring).
_HOSTS = (r"(googletagmanager|google-analytics|connect\.facebook"
          r"|hotjar|fullstory|clarity\.ms|mixpanel|segment\.(io|com)"
          r"|amplitude\.com|sentry\.io|posthog|plausible\.io|matomo"
          r"|fonts\.googleapis|fonts\.gstatic|cdnjs\.cloudflare"
          r"|unpkg\.com|cdn\.jsdelivr|firebase|crashlytics)")
PY_LOADS = [
    r"<(script|link|img|iframe)[^>]+(src|href)\s*=\s*[\"']https?://",
    r"(src|href)\s*=\s*[\"'][^\"']*" + _HOSTS,
    r"url\(\s*[\"']?https?://[^)]*" + _HOSTS,
    r"(urlopen|requests\.|httpx\.|fetch\s*\()[^\n]*" + _HOSTS,
    r"\bgtag\s*\(|\bfbq\s*\(|sendBeacon|mixpanel\.init"
    r"|amplitude\.getInstance|analytics\.load\s*\(",
]


class NoTrackersTest(unittest.TestCase):
    def test_shipped_bundle_has_no_trackers(self):
        scanned = 0
        for base in (ROOT / "kevoroom", ROOT / "packaging"):
            for path in sorted(base.rglob("*")):
                if not path.is_file() or path.suffix not in EXTS:
                    continue
                if "__pycache__" in path.parts:
                    continue
                scanned += 1
                text = path.read_text(encoding="utf-8", errors="ignore")
                patterns = PY_LOADS if path.suffix == ".py" else TRACKERS
                for pattern in patterns:
                    self.assertIsNone(
                        re.search(pattern, text, re.IGNORECASE),
                        f"{path.relative_to(ROOT)} must not contain {pattern}")
                if path.suffix == ".html":
                    self.assertIsNone(re.search(
                        r"<(script|link|img|iframe)[^>]+(src|href)\s*=\s*[\"']https?://",
                        text, re.IGNORECASE),
                        f"{path.relative_to(ROOT)} loads a remote asset/frame")
                if path.suffix == ".css":
                    self.assertIsNone(re.search(
                        r"@import\s+url\([\"']?https?:|url\([\"']?https?:",
                        text, re.IGNORECASE),
                        f"{path.relative_to(ROOT)} loads remote fonts/styles")
        req = (ROOT / "requirements-e2ee.txt").read_text(encoding="utf-8")
        for pattern in TRACKERS:
            self.assertIsNone(re.search(pattern, req, re.IGNORECASE))
        self.assertGreater(scanned, 50)

    def test_python_load_ban_catches_injection_not_banlists(self):
        # The exemption above must not become a hole: injected loads
        # and server fetches to tracker hosts fail, while detector
        # signatures and citation URLs pass.
        bad = [
            '<script src="https://www.googletagmanager.com/gtag/js">',
            'urlopen("https://posthog.com/capture")',
            "navigator.sendBeacon('/x')",
            "gtag('config', 'G-1')",
        ]
        ok = [
            'source="https://posthog.com/pricing"',
            '("hotjar", r"hotjar\\.com/c")',
            'name="PostHog", verdict="skip"',
        ]
        for sample in bad:
            self.assertTrue(
                any(re.search(p, sample, re.IGNORECASE) for p in PY_LOADS),
                f"load not caught: {sample}")
        for sample in ok:
            self.assertFalse(
                any(re.search(p, sample, re.IGNORECASE) for p in PY_LOADS),
                f"ban-list/citation wrongly flagged: {sample}")

    def test_pwa_shell_and_csp_are_same_origin(self):
        static = ROOT / "kevoroom" / "static"
        sw = (static / "sw.js").read_text(encoding="utf-8")
        self.assertNotIn("http://", sw)
        self.assertNotIn("https://", sw)
        server = (ROOT / "kevoroom" / "server.py").read_text(encoding="utf-8")
        self.assertIn("default-src 'self'", server)
        self.assertIn("script-src 'self'", server)
        self.assertIn("connect-src 'self'", server)


if __name__ == "__main__":
    unittest.main()
