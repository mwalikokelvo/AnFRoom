"""Auto-update check: notify only, never install or restart.

The room server asks GitHub for the latest release at most once per
six hours on success (fifteen minutes after a failure, so a room
started offline recovers) and the PWA asks this server, so clients
never hammer GitHub and no token ever reaches a browser. The repo
is public, so no token is needed; ANFROOM_GITHUB_TOKEN (read-only,
server environment only) is optional, and a rejected token retries
once unauthenticated instead of silently disabling detection.
ANFROOM_UPDATE_CHECK=off disables the check entirely. The popup
stays silent unless a newer release exists, but the owner-only
endpoint reports an honest status (update_available / up_to_date /
unavailable / disabled) so "could not check" is never dressed up as
"up to date". No telemetry: the only outbound request is the
release lookup itself.

Self-update is deliberately not implemented: replacing and
restarting a running Python server from inside itself is unsafe
(half-written code, lost room state, no rollback). One tap in the
popup downloads the update inside the app (see downloads.py:
progress, pause/resume, cancel, SHA-256 verify); the user is never
rerouted to a release page or browser. Activating stays an honest,
labelled OS step (installer prompt / unzip + restart / reload).
"""
import json, os, re, threading, time, urllib.error, urllib.request

from . import __version__ as CURRENT_VERSION

# Dual-repo window (named migration exception): this build must
# update cleanly before AND after the GitHub repo rename, so both
# the current and the former repo slug are tried, current first,
# and release assets under either slug are accepted. The former
# slug is dropped only in a later release, once renamed-repo
# installs are the norm.
_REPO_SLUGS = ("AnFRoom", "KevoRoom")
RELEASES_API = ("https://api.github.com/repos/mwalikokelvo/AnFRoom"
                "/releases/latest")
RELEASES_APIS = tuple(
    "https://api.github.com/repos/mwalikokelvo/" + slug +
    "/releases/latest" for slug in _REPO_SLUGS)
_DOWNLOAD_PREFIXES = tuple(
    "https://github.com/mwalikokelvo/" + slug + "/releases/download/"
    for slug in _REPO_SLUGS)
CACHE_SECONDS = 6 * 60 * 60
FAILURE_CACHE_SECONDS = 15 * 60
NOTES_MAX = 240  # What's new: at most 3 short bullets
_SEMVER = re.compile(
    r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")


def parse_semver(text):
    """Comparable semver key, or None. Prerelease < its release;
    numeric identifiers compare numerically and below alphanumeric."""
    if not isinstance(text, str):
        return None
    m = _SEMVER.match(text.strip())
    if not m:
        return None
    major, minor, patch, pre = m.groups()
    if pre is None:
        return (int(major), int(minor), int(patch), 1, ())
    idents = []
    for part in pre.split("."):
        if not part:
            return None
        idents.append((0, int(part), "") if part.isdigit()
                      else (1, 0, part))
    return (int(major), int(minor), int(patch), 0, tuple(idents))


def is_newer(latest, current=CURRENT_VERSION):
    a, b = parse_semver(latest), parse_semver(current)
    return a is not None and b is not None and a > b


def should_prompt(latest, skipped="", snooze_until=0, now=None):
    """Mirror of the PWA rule: skip hides exactly that version (a
    newer one pops again); Later snoozes for 24h from the tap."""
    if not latest or latest == skipped:
        return False
    return (time.time() if now is None else now) >= (snooze_until or 0)


def _clean_text(value, limit):
    if not isinstance(value, str):
        return ""
    text = "".join(c for c in value if c in "\n\t" or ord(c) >= 32)
    text = text.strip()
    return text[:limit] + ("..." if len(text) > limit else "")


_PLATFORM_RE = re.compile(
    r"\b(androids?|windows|win32|win64|linux(?:es)?|macos(?:es)?|"
    r"macs?|ios(?:es)?|iphones?|"
    r"chromes?|chrome[\s_-]?os(?:es)?|cros(?:es)?|chromebooks?|"
    r"crostinis?|os(?:es)?|operating systems?|"
    r"ipads?|ipods?|ubuntus?|debians?|fedoras?|x86_64|arm64)\b|"
    r"apple silicon",
    re.I)
# Walls, not mentions: checksum/licence/asset/download *instructions*
# drop, while a genuine change that merely names one ("Install is
# faster", "Verify button is clearer") stays.
_NOTE_WALL = re.compile(
    r"sha-?256|sha256sums|checksums?|hashfile|shasum|certutil|"
    r"\b[0-9a-f]{32,}\b|full changelog|smartscreen|"
    r"\.(apk|exe|dmg|appimage|tar\.gz|zip|msi)\b|"
    r"\b(APK|EXE|DMG|MSI|AppImage)\b|"
    r"^(downloads?|installs?|installations?|uninstall|extract|run|"
    r"open|drag|chmod|verify|get)\b[^.]*\b(file|asset|build|app|"
    r"package|installer|archive|below|here|now|from|over|checksum|"
    r"signature)\b|"
    r"\b(to|please|then|and) (download|install|uninstall|extract)\b|"
    r"\b(download|install)(s|ing|ed)? (the|a|an|it|from|below|here|"
    r"now|over|by)\b|"
    r"\bverify (the|your|its|a)\b|"
    r"^licen[cs]es?\b\s*[:.-]|licensed under|no licen[cs]e file|"
    r"^(assets?|downloads?|installations?|installs?|platforms?|"
    r"operating systems?|systems?|os(?:es)?|checksums?|licen[cs]es?)"
    r"\b\s*[:.-]|"
    r"^(assets?|downloads?|installations?|installs?|platforms?|"
    r"operating systems?|systems?|os(?:es)?|checksums?|licen[cs]es?)$|"
    r"^release notes?$|^changelog$", re.I)
_HEAD_SKIP = re.compile(
    r"^(how to |getting started|setups?|upgrades?|"
    r"(downloads?|installs?|installing|installations?|checksums?|"
    r"sha-?256|verify|verifications?|assets?|licen[cs]es?|"
    r"platforms?|operating systems?|os(?:es)?|systems?|"
    r"system requirements?|"
    r"supported (platforms?|operating systems?|os(?:es)?)|"
    r"update instructions?)\b"
    r"(?!\s+(speed|progress|resume|manager|button|picker|page|"
    r"improvements?|fixes|reliability|is|are)\b))", re.I)


_HEAD_CLEAR = re.compile(
    r"^(what'?s new|what changed|changes|highlights|features|"
    r"new in)\b", re.I)


def _skip_heading(head):
    head = re.sub(r"[*_`#>\s]+", " ", head.lower()).strip()
    return bool(_PLATFORM_RE.search(head) or _HEAD_SKIP.search(head))


def brief_notes(value):
    """What's new, brief and plain: at most 3 short bullets.

    Release bodies are markdown walls with every platform's download
    instructions; none of that reaches the popup. Headings (ATX,
    setext, quoted, bold), fences, tables, rules, reference links,
    HTML, platform-named sections/lines and download/checksum walls
    are dropped and markdown marks stripped. Folded <details> blocks
    drop whole, summary or summary-less. A skipped section stays
    skipped through its subheadings. The server does not know the
    client's platform, so platform-specific lines are dropped rather
    than risk showing another platform's instructions; generic
    changes remain.
    """
    if not isinstance(value, str):
        return []
    lines = value.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out, skip_level, fence, comment = [], None, "", False
    details_depth = 0
    i = 0
    while i < len(lines) and len(out) < 3:
        raw, i = lines[i], i + 1
        line = "".join(c for c in raw if c == "\t" or ord(c) >= 32)
        if comment:
            if "-->" not in line:
                continue
            line, comment = line.split("-->", 1)[1], False
        line = re.sub(r"<!--.*?-->", "", line)
        if "<!--" in line:
            line, comment = line.split("<!--", 1)[0], True
        stripped = line.strip()
        fence_m = re.match(r"(```+|~~~+)", stripped)
        if fence:
            if fence_m and fence_m.group(1)[0] == fence:
                fence = ""
            continue
        low = stripped.lower()
        if details_depth or "<details" in low or \
                "</details" in low:
            # Folded detail never reaches the brief, summary or
            # summary-less, nested or same-line; only text outside
            # the block is kept. Depth is separate from skip_level
            # so closing a block cannot reopen a skipped section.
            outside, last = [], 0
            for m in re.finditer(r"</?details\b[^>]*>", stripped,
                                 re.I):
                if not details_depth:
                    outside.append(stripped[last:m.start()])
                tag = m.group(0)
                if tag.startswith("</"):
                    details_depth = max(0, details_depth - 1)
                elif not tag.endswith("/>"):
                    details_depth += 1
                last = m.end()
            tail = stripped[last:]
            incomplete = re.search(r"<details\b[^>]*$", tail, re.I)
            if incomplete:
                if not details_depth:
                    outside.append(tail[:incomplete.start()])
                details_depth += 1
            elif not details_depth:
                outside.append(tail)
            stripped = " ".join(outside).strip()
            if not stripped:
                continue
            line = stripped
            fence_m = re.match(r"(```+|~~~+)", stripped)
        if fence_m:
            fence = fence_m.group(1)[0]
            continue
        if not stripped:
            continue
        # Indented code (a nested list item is not code).
        if re.match(r"(    |\t)\S", line) and not re.match(
                r"\s*(?:[-*+]|\d+[.)])\s", line):
            continue
        summary = re.search(r"<summary[^>]*>(.*?)</summary>", stripped,
                            re.I)
        if summary:  # orphan summary: folded label, never a bullet
            stripped = (stripped[:summary.start()] +
                        stripped[summary.end():]).strip()
            if not stripped:
                continue
        if re.match(r"([-*_])(\s*\1){2,}$", stripped):
            continue
        # Setext heading: text line underlined with === or ---.
        heading = None
        if i < len(lines) and re.fullmatch(
                r"\s*(=+|-+)\s*", lines[i]) and not re.match(
                r"(?:[-*+]|\d+[.)])\s", stripped):
            heading = (1 if lines[i].strip().startswith("=") else 2,
                       stripped)
            i += 1
        else:
            bare = re.sub(r"^(?:>\s?)+", "", stripped)
            m = re.match(r"(#{1,6})\s*([A-Za-z].*?)\s*#*$", bare)
            bold = re.fullmatch(r"(?:\*\*|__)(.+?)(?:\*\*|__):?", bare)
            label = re.fullmatch(r"([A-Za-z][^:]{1,40}):", bare)
            if m:
                heading = (len(m.group(1)), m.group(2))
            elif bold and len(bold.group(1)) <= 60:
                heading = (2, bold.group(1))
            elif label and len(label.group(1).split()) <= 5:
                heading = (2, label.group(1))
        if heading:
            level, head = heading
            if skip_level is not None and level > skip_level and \
                    not _HEAD_CLEAR.search(head.strip()):
                continue  # subheading of a skipped section
            skip_level = level if _skip_heading(head) else None
            continue
        if skip_level is not None:
            continue
        if "|" in stripped or re.match(r"\[[^\]]+\]:\s*\S", stripped):
            continue  # table row / reference-link definition
        clean = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", stripped,
                       flags=re.I)
        if re.search(r"<(script|style)\b", clean, re.I):
            continue
        for _ in range(3):  # nested image-in-link and friends
            clean = re.sub(r"!\[[^\]]*\](?:\([^)]*\)|\[[^\]]*\])?",
                           "", clean)
            clean = re.sub(r"\[([^\]]+)\](?:\([^)]*\)|\[[^\]]*\])",
                           r"\1", clean)
        had_url = bool(re.search(r"https?://|www\.", clean))
        clean = re.sub(r"<https?://[^>]+>", "", clean)
        clean = re.sub(r"(?:https?://|www\.)\S+", "", clean)
        clean = re.sub(r"<[^>]+>", "", clean)
        clean = re.sub(r"&(?:#\d+|#x[0-9a-fA-F]+|[a-zA-Z]+);", " ",
                       clean)
        clean = re.sub(r"^(?:>\s?)+", "", clean)
        clean = re.sub(r"^(?:[-*+\u2022]|\d+[.)])\s+"
                       r"(?:\[[ xX]\]\s+)?", "", clean)
        clean = re.sub(r"(\*\*|__|~~|`)", "", clean)
        clean = re.sub(r"(^|\s)[*_]([^*_]+)[*_](?=\s|$|[.,;:])",
                       r"\1\2", clean)
        clean = re.sub(r"\s+", " ", clean).strip(" \t-–—:;,.[]()")
        if had_url and clean.lower() in (
                "see", "here", "details", "more", "link", "read more"):
            continue
        if len(clean) < 3 or _NOTE_WALL.search(clean) or \
                _PLATFORM_RE.search(clean):
            continue
        if clean.lower() in [o.lower() for o in out]:
            continue
        if len(clean) > 90:
            clean = clean[:89].rsplit(" ", 1)[0].rstrip() + "\u2026"
        if len(" ".join(out + [clean])) > NOTES_MAX:
            continue  # a shorter later bullet may still fit
        out.append(clean)
    return out


def _safe_url(value, prefixes=_DOWNLOAD_PREFIXES):
    if isinstance(prefixes, str):
        prefixes = (prefixes,)
    return value if isinstance(value, str) and \
        value.startswith(prefixes) and len(value) <= 500 else ""


def _pick_assets(assets):
    """All downloadable assets (checksum files are not the update);
    name/size/url only, URLs pinned to this repo's release downloads.
    A release ships per-platform builds (Android/Windows/Linux), so
    the server must not guess: the client picks its own platform
    from in-app buttons when none matches. Picking the first asset sent
    desktop owners the Android APK (v0.2.0 asset order)."""
    out = []
    if not isinstance(assets, list):
        return out
    for asset in assets[:50]:
        if not isinstance(asset, dict):
            continue
        name = _clean_text(asset.get("name"), 120)
        url = _safe_url(asset.get("browser_download_url"))
        size = asset.get("size")
        low = name.lower()
        if not name or not url or low.endswith(
                (".sha256", ".sha512", ".sig", ".asc")) or \
                "checksum" in low or "sha256sums" in low:
            continue
        digest = asset.get("digest")
        sha = digest[7:].lower() if isinstance(digest, str) and \
            re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest) else None
        out.append({"name": name, "url": url, "sha256": sha,
                    "size": size if isinstance(size, int)
                    and size >= 0 else None})
    return out


def _checksums_url(assets):
    """Pinned SHA256SUMS asset URL, so the in-app download can verify
    against the published checksum instead of trusting the bytes."""
    if not isinstance(assets, list):
        return None
    for asset in assets[:50]:
        if not isinstance(asset, dict):
            continue
        name = _clean_text(asset.get("name"), 120).lower()
        if "sha256" in name and name.endswith((".txt", ".sha256")):
            url = _safe_url(asset.get("browser_download_url"))
            if url:
                return url
    return None


def _payload_slug(payload):
    """Which repo slug this release actually lives under (dual-slug
    window): read it from the release/asset URLs, pinned to the two
    known slugs; anything else falls back to the current slug."""
    urls = [payload.get("html_url")]
    assets = payload.get("assets")
    if isinstance(assets, list):
        urls += [a.get("browser_download_url") for a in assets
                 if isinstance(a, dict)]
    for url in urls:
        if isinstance(url, str):
            m = re.match(r"https://github\.com/mwalikokelvo/"
                         r"(AnFRoom|KevoRoom)/", url)
            if m:
                return m.group(1)
    return _REPO_SLUGS[0]


def _source_asset(tag, latest, slug=None):
    """Pinned source-zip fallback: releases may carry no asset, and
    the owner still needs a real download, not just a web page. The
    archive URL uses the slug the release lives under, so it works
    before the repo rename as well as after."""
    if not re.fullmatch(r"[0-9A-Za-z._+-]{1,64}", tag or ""):
        return None
    if slug not in _REPO_SLUGS:
        slug = _REPO_SLUGS[0]
    return {"name": "AnFRoom-" + latest + "-source.zip", "size": None,
            "sha256": None,
            "url": "https://github.com/mwalikokelvo/" + slug +
                   "/archive/refs/tags/" + tag + ".zip"}


def _asset_or_source(payload, tag, latest):
    assets = _pick_assets(payload.get("assets"))
    if len(assets) == 1:
        return assets[0]
    if assets:
        return None
    return _source_asset(tag, latest, _payload_slug(payload))


def _assets_or_source(payload, tag, latest):
    assets = _pick_assets(payload.get("assets"))
    if assets:
        return assets
    source = _source_asset(tag, latest, _payload_slug(payload))
    return [source] if source else []


def release_info(payload, current=CURRENT_VERSION):
    """Sanitised popup payload from a GitHub release object, or the
    silent shape for anything malformed / not newer."""
    silent = {"current": current, "available": False, "latest": None,
              "status": "unavailable", "reason": "malformed"}
    if not isinstance(payload, dict) or payload.get("draft"):
        return silent
    tag = payload.get("tag_name")
    if parse_semver(tag) is None:
        return silent
    latest = tag.strip().lstrip("v")
    if not is_newer(tag, current):
        return {"current": current, "available": False,
                "latest": latest, "status": "up_to_date",
                "reason": None}
    return {
        "current": current, "available": True, "latest": latest,
        "status": "update_available", "reason": None,
        "name": _clean_text(payload.get("name"), 120),
        "published_at": _clean_text(payload.get("published_at"), 40),
        "notes": brief_notes(payload.get("body")),
        # No release-page URL is carried at all: there is no route
        # out of the app to fetch an update (Dec 28 rule).
        # asset only when unambiguous; assets lets the client choose
        # its platform. No asset at all -> pinned source zip.
        "asset": _asset_or_source(payload, tag.strip(), latest),
        "assets": _assets_or_source(payload, tag.strip(), latest),
        "checksums_url": _checksums_url(payload.get("assets")),
        # Folded into the popup's collapsed detail, never a wall:
        # no licence file is published; say so plainly instead of
        # inventing one. Free and ad-free, nothing locked.
        "licence": "Free and ad-free; no licence file is published "
                   "with this release yet.",
    }


def _fetch(url, headers):
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read(262_145)
    except urllib.error.HTTPError as e:
        # 403/429 rate-limit must read as rate_limited, not "offline":
        # urlopen raises for non-2xx, so return the status honestly.
        return e.code, b""


def _fetch_latest_tag():
    """Rate-limit fallback: github.com/releases/latest redirects to
    the tag page and is not under the 60/hr unauthenticated API cap
    (shared IPs exhaust it; verified live 403). Tag only, pinned
    host/path; the pinned source zip then downloads in-app and the
    dialog offers an in-app re-check. Returns the tag or None."""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    for slug in _REPO_SLUGS:
        req = urllib.request.Request(
            "https://github.com/mwalikokelvo/" + slug +
            "/releases/latest",
            headers={"User-Agent": "AnFRoom/" + CURRENT_VERSION})
        try:
            opener.open(req, timeout=5)
            continue
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location", "") if e.headers else ""
            m = re.fullmatch(
                r"https://github\.com/mwalikokelvo/(AnFRoom|KevoRoom)"
                r"/releases/tag/([0-9A-Za-z._+-]{1,64})", loc)
            if m:
                return m.group(2), m.group(1)
        except Exception:
            continue
    return None


class UpdateChecker:
    """Six-hour cached check. fetcher(url, headers) -> (status,
    bytes) is injectable so tests never touch the network."""

    def __init__(self, fetcher=None, environ=None, current=None,
                 tag_fetcher=None):
        self.fetcher = fetcher or _fetch
        self.tag_fetcher = tag_fetcher or _fetch_latest_tag
        self.environ = os.environ if environ is None else environ
        self.current = current or CURRENT_VERSION
        self._lock = threading.Lock()
        self._cached_at = None
        self._cached = None

    def check(self, now=None, force=False):
        now = time.time() if now is None else now
        with self._lock:
            if self._cached is not None and not force:
                ttl = FAILURE_CACHE_SECONDS if \
                    self._cached.get("status") == "unavailable" \
                    else CACHE_SECONDS
                if now - self._cached_at < ttl:
                    return dict(self._cached)
            result = self._check_once()
            result["checked_at"] = int(now)
            self._cached, self._cached_at = result, now
            return dict(result)

    def _check_once(self):
        def unavailable(reason):
            return {"current": self.current, "available": False,
                    "latest": None, "status": "unavailable",
                    "reason": reason}
        if (self.environ.get("ANFROOM_UPDATE_CHECK") or
                self.environ.get("KEVOROOM_UPDATE_CHECK", "")).strip() \
                .lower() in ("off", "0", "false"):
            return {"current": self.current, "available": False,
                    "latest": None, "status": "disabled",
                    "reason": None}
        headers = {"Accept": "application/vnd.github+json",
                   "User-Agent": "AnFRoom/" + self.current}
        token = (self.environ.get("ANFROOM_GITHUB_TOKEN") or
                 self.environ.get("KEVOROOM_GITHUB_TOKEN", "")).strip()
        if token:  # optional, server-side only; never returned/logged
            headers["Authorization"] = "Bearer " + token
        try:
            status, raw = 404, b""
            for api in RELEASES_APIS:
                status, raw = self.fetcher(api, headers)
                if token and status in (401, 404):
                    # Expired/wrong-scope token must not kill
                    # detection on a public repo: retry once with
                    # no token.
                    plain = {k: v for k, v in headers.items()
                             if k != "Authorization"}
                    status, raw = self.fetcher(api, plain)
                if status != 404:
                    break  # 404 = slug not (yet) renamed; try next
            if status != 200:
                if status in (403, 429):
                    found = self.tag_fetcher()
                    tag, slug = (found if isinstance(found, tuple)
                                 else (found, _REPO_SLUGS[0]))
                    if slug not in _REPO_SLUGS:
                        slug = _REPO_SLUGS[0]
                    if tag and parse_semver(tag) is not None:
                        info = release_info(
                            {"tag_name": tag, "draft": False,
                             "html_url": "https://github.com/"
                             "mwalikokelvo/" + slug +
                             "/releases/tag/" + tag,
                             "assets": []}, self.current)
                        if info.get("available"):
                            # Assets unknown without the API: never
                            # reroute to the release page and never
                            # guess a platform build. The pinned
                            # source zip is known from the tag alone
                            # and downloads in-app; the dialog labels
                            # it and offers a re-check for app builds.
                            info["rate_limited"] = True
                        return info
                return unavailable(
                    "rate_limited" if status in (403, 429)
                    else "http_" + str(status))
            if len(raw) > 262_144:
                return unavailable("malformed")
            return release_info(json.loads(raw.decode("utf-8")),
                                self.current)
        except Exception:
            return unavailable("offline")  # no detail leaks out
