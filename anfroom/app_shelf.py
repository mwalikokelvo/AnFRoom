"""Always&Forever app shelf — our own catalogue and installer.

Patterns studied from Publik/Iris (catalogue + guided install), built
original for our four apps only. Rules that shape this module:

* One click and the download starts here. The shelf server streams the
  release asset through itself; the user is never rerouted to GitHub,
  HuggingFace, or any other site to fetch our apps.
* Only our own allowlisted repositories. No premium clones, no piracy,
  no paywall bypass, nothing locked — every app is free and ad-free.
* SHA-256 shown from the release digest and verified after download
  when the file is checked here; a mismatch is named, never hidden.
* Install guidance is honest per platform: Android APK direct install;
  iOS free route is AltStore/SideStore with a free Apple ID, which
  means a 7-day refresh and a 3-app limit — stated in the panel, not
  buried. No $99 developer account is assumed or required.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.request

from .qr_svg import qr_svg

OWNER = "mwalikokelvo"
APPS = [
    {"id": "anf", "name": "AnF", "repo": "AnF",
     "blurb": "AI companion — wake, talk, read, music, notes. "
              "Local brain on the phone, no account needed.",
     "varieties": ["Glass (default)", "14 design varieties in-app"]},
    {"id": "anfbooks", "name": "AnFBooks", "repo": "AnFBooks",
     "blurb": "Reading and listening — your books, your voices, "
              "offline. Install over the existing app, never uninstall.",
     "varieties": ["Reader themes in-app", "Voice pack preview"]},
    {"id": "anfspanish", "name": "AnFSpanish", "repo": "AnFSpanish",
     "blurb": "Spanish–English dictionary and learning — graded "
              "stories, street Spanish, offline phrasebook.",
     "varieties": ["Argentina voice", "Design varieties in-app"]},
    {"id": "anfroom", "name": "AnFRoom", "repo": "AnFRoom",
     "blurb": "Private partner coordination — rooms, errands, "
              "the shelf you are looking at.",
     "varieties": ["Toolbox 92 tools", "Local analytics, default off"]},
]
_APP_BY_ID = {a["id"]: a for a in APPS}

_PLATFORMS = ("android", "windows", "linux", "macos", "ios")
_CACHE = {}
_CACHE_TTL = 3600


def classify_asset(name):
    """Platform for a release asset filename, or None if not installable."""
    n = name.lower()
    if n.endswith(".apk"):  # .aab cannot install directly on a phone
        return "android"
    if n.endswith(".ipa"):
        return "ios"
    if n.endswith((".exe", ".msi")) or ("windows" in n and n.endswith(".zip")):
        return "windows"
    if n.endswith((".appimage", ".deb", ".rpm")) or \
            ("linux" in n and n.endswith((".tar.gz", ".tgz", ".zip"))):
        return "linux"
    if n.endswith(".dmg") or ("macos" in n or "darwin" in n or
                              "apple-silicon" in n) and \
            n.endswith((".zip", ".tar.gz")):
        return "macos"
    return None


def _version_key(tag):
    nums = [int(x) for x in re.findall(r"\d+", tag or "")]
    return tuple(nums + [0] * (4 - len(nums)))[:4]


def update_verdict(installed, latest_tag):
    """Honest update state; unknown stays unknown."""
    if not latest_tag:
        return {"state": "unknown",
                "label": "Latest version unknown — check failed, "
                         "nothing claimed."}
    if not installed:
        return {"state": "unknown",
                "label": f"Latest is {latest_tag}; installed version "
                         "not reported."}
    if not re.search(r"\d", str(installed)):
        return {"state": "unknown",
                "label": f"Latest is {latest_tag}; installed version "
                         f"{installed!r} not understood."}
    if _version_key(installed) > _version_key(latest_tag):
        return {"state": "up_to_date",
                "label": f"Installed {installed} is newer than the "
                         f"shelf latest {latest_tag}."}
    if _version_key(installed) < _version_key(latest_tag):
        return {"state": "update_available",
                "label": f"Update available: {installed} → {latest_tag}. "
                         "One click below starts the download here."}
    return {"state": "up_to_date",
            "label": f"Up to date ({installed})."}


def _release_slug(app, release):
    """Slug this release actually lives under (dual-slug window for
    the renamed room repo): read from its own URLs, pinned to the
    app's repo or its named fallback; else the app's repo."""
    allowed = (app["repo"], _REPO_FALLBACK.get(app["repo"]))
    urls = [release.get("html_url")]
    urls += [a.get("browser_download_url")
             for a in release.get("assets") or []
             if isinstance(a, dict)]
    for url in urls:
        if isinstance(url, str):
            m = re.match(r"https://github\.com/" + OWNER +
                         r"/([^/]+)/", url)
            if m and m.group(1) in allowed:
                return m.group(1)
    return app["repo"]


def parse_release(app, release):
    """Shelf entry from a GitHub release object (pure, testable)."""
    assets = []
    for a in release.get("assets") or []:
        platform = classify_asset(a.get("name", ""))
        if not platform:
            continue
        digest = a.get("digest") or ""
        sha = digest.split(":", 1)[1] if digest.startswith("sha256:") else ""
        if not re.fullmatch(r"[0-9a-f]{64}", sha or ""):
            sha = ""
        from urllib.parse import quote as _q
        assets.append({
            "platform": platform,
            "name": a["name"],
            "size": a.get("size") or 0,
            "sha256": sha,
            "download_path": f"/shelf/download?app={app['id']}"
                             f"&asset={_q(a['name'])}",
        })
    assets.sort(key=lambda x: (_PLATFORMS.index(x["platform"]), x["name"]))
    return {
        "id": app["id"], "name": app["name"], "blurb": app["blurb"],
        "repo_slug": _release_slug(app, release),
        "varieties": app["varieties"],
        "version": release.get("tag_name") or "",
        "prerelease": bool(release.get("prerelease")),
        "published_at": release.get("published_at") or "",
        "assets": assets,
        "platforms": sorted({a["platform"] for a in assets},
                            key=_PLATFORMS.index),
    }


# Former repo slug (named migration exception): the shelf tries
# the current slug first and falls back across the repo rename.
_REPO_FALLBACK = {"AnFRoom": "KevoRoom"}


def _fetch_release(repo, opener=None):
    try:
        return _fetch_release_once(repo, opener)
    except Exception:
        fallback = _REPO_FALLBACK.get(repo)
        if not fallback:
            raise
        return _fetch_release_once(fallback, opener)


def _fetch_release_once(repo, opener=None):
    url = f"https://api.github.com/repos/{OWNER}/{repo}/releases?per_page=5"
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "AlwaysForever-AppShelf"})
    open_fn = opener or urllib.request.urlopen
    with open_fn(req, timeout=15) as resp:
        releases = json.loads(resp.read().decode("utf-8"))
    live = [r for r in releases if not r.get("draft")]
    def has_assets(r):
        return any(classify_asset(a.get("name", ""))
                   for a in r.get("assets") or [])
    for rel in live:  # newest stable with installable assets first
        if not rel.get("prerelease") and has_assets(rel):
            return rel
    for rel in live:
        if has_assets(rel):
            return rel
    return live[0] if live else {}


def catalog(opener=None, now=None, installed=None):
    """Full shelf. Network failure per app is labelled, never faked."""
    now = time.time() if now is None else now
    installed = installed or {}
    entries = []
    for app in APPS:
        hit = _CACHE.get(app["id"])
        if hit and now - hit[0] < _CACHE_TTL and opener is None:
            entry = dict(hit[1])
        else:
            try:
                entry = parse_release(app, _fetch_release(app["repo"], opener))
                entry["fetch_error"] = ""
            except Exception as e:  # offline / rate limit: say so
                entry = parse_release(app, {})
                entry["fetch_error"] = (
                    f"Could not check releases ({type(e).__name__}). "
                    "Showing no version rather than guessing one.")
            _CACHE[app["id"]] = (now if not entry["fetch_error"] else now - _CACHE_TTL + 300, entry)
        inst = installed.get(app["id"]) if isinstance(installed, dict) else None
        entry["update"] = update_verdict(
            inst if isinstance(inst, str) else None, entry["version"])
        if entry["prerelease"] and entry["update"]["state"] == "update_available":
            entry["update"]["label"] += " (preview build)"
        entry["guidance"] = guidance(entry["platforms"])
        entries.append(entry)
    return {"apps": entries,
            "rule": "One click starts the download here. You are never "
                    "rerouted to another site to get our apps.",
            "free": "All four apps are free and ad-free. Nothing is "
                    "locked, no premium tier, no account required."}


def guidance(platforms):
    """Per-platform install truth, including the iOS free-route limits."""
    out = {}
    if "android" in platforms:
        out["android"] = ("Tap Download — the APK downloads here. "
                          "Open it and allow install from this app if "
                          "Android asks. Updates install over the old "
                          "app; your data stays.")
    if "windows" in platforms:
        out["windows"] = ("Tap Download — the installer downloads here. "
                          "If SmartScreen warns (unsigned build): "
                          "More info → Run anyway, after checking the "
                          "SHA-256 below matches.")
    if "linux" in platforms:
        out["linux"] = ("Tap Download — the file downloads here. "
                        "AppImage: make executable and run. "
                        ".deb/.rpm: install with your package manager.")
    if "macos" in platforms:
        out["macos"] = ("Tap Download — the file downloads here. "
                        "Builds are not notarized: right-click → Open "
                        "the first time. Never disable Gatekeeper "
                        "globally.")
    out["ios"] = ("No App Store listing and no paid developer account. "
                  "Free route: AltStore or SideStore with your free "
                  "Apple ID over cable/Wi-Fi. Honest limits: apps stop "
                  "opening after 7 days until refreshed, and only 3 "
                  "sideloaded apps fit at once. Where no IPA is "
                  "published yet, the web/PWA version is the route — "
                  "labelled, not dressed as a native install.")
    return out


def resolve_asset(app_id, asset_name, opener=None):
    """Validate a download request against the live catalogue.

    Returns (asset_dict, upstream_url). Only assets actually present in
    our own latest releases resolve — no open proxy, no arbitrary URL.
    """
    app = _APP_BY_ID.get(app_id)
    if not app:
        raise ValueError("unknown app")
    if not asset_name or "/" in asset_name or "\\" in asset_name:
        raise ValueError("bad asset name")
    hit = _CACHE.get(app_id)
    if hit and opener is None and not hit[1].get("fetch_error"):
        slug = hit[1].get("repo_slug")
        if slug not in (app["repo"], _REPO_FALLBACK.get(app["repo"])):
            slug = app["repo"]
        for a in hit[1].get("assets") or []:
            if a["name"] == asset_name:
                return ({"name": asset_name, "size": a["size"],
                         "sha256": a["sha256"]},
                        f"https://github.com/{OWNER}/{slug}"
                        f"/releases/download/{hit[1]['version']}"
                        f"/{asset_name}")
        raise ValueError("asset not in latest release")
    release = _fetch_release(app["repo"], opener)
    for a in release.get("assets") or []:
        if a.get("name") == asset_name and classify_asset(asset_name):
            url = a.get("browser_download_url") or ""
            prefixes = tuple(
                f"https://github.com/{OWNER}/{slug}/releases/"
                for slug in (app["repo"],
                             _REPO_FALLBACK.get(app["repo"]))
                if slug)
            if not url.startswith(prefixes):
                raise ValueError("asset URL outside our releases")
            digest = a.get("digest") or ""
            sha = digest.split(":", 1)[1] if digest.startswith("sha256:") else ""
            if not re.fullmatch(r"[0-9a-f]{64}", sha or ""):
                sha = ""
            return ({"name": asset_name, "size": a.get("size") or 0,
                     "sha256": sha}, url)
    raise ValueError("asset not in latest release")


def verify_sha256(data: bytes, expected: str):
    """Receipt for a downloaded file; unknown expected stays unknown."""
    actual = hashlib.sha256(data).hexdigest()
    if not expected:
        return {"state": "unknown", "actual": actual,
                "label": "No published SHA-256 for this asset — "
                         "integrity not claimed."}
    ok = actual.lower() == expected.lower()
    return {"state": "verified" if ok else "mismatch", "actual": actual,
            "expected": expected.lower(),
            "label": "SHA-256 verified — file matches the release."
                     if ok else
                     "SHA-256 MISMATCH — do not install this file."}


def qr_for(app_id, asset_name, base_url):
    """QR SVG encoding this shelf's own download path on the user's
    chosen base (LAN address or relay). Scanning starts the download
    from the shelf — no external QR service sees the URL."""
    if app_id not in _APP_BY_ID:
        raise ValueError("unknown app")
    if not asset_name or "/" in asset_name:
        raise ValueError("bad asset name")
    if not classify_asset(asset_name):
        raise ValueError("asset is not an installable build")
    from urllib.parse import urlparse
    parsed = urlparse((base_url or "").rstrip("/"))
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("bad port in base URL")
    if parsed.scheme not in ("http", "https") or not parsed.hostname \
            or parsed.path not in ("", "/") or parsed.query \
            or parsed.username or parsed.password \
            or (port is not None and not 1 <= port <= 65535) \
            or ".." in parsed.hostname or parsed.hostname.startswith("-"):
        raise ValueError("base URL must be http(s)://host[:port] "
                         "with no path — your LAN or relay address")
    base = f"{parsed.scheme}://{parsed.netloc}"
    from urllib.parse import quote
    url = (f"{base}/shelf/download?app={app_id}"
           f"&asset={quote(asset_name)}")
    return {"url": url, "svg": qr_svg(url),
            "label": "Scan with the phone camera — the download "
                     "starts from this shelf."}
