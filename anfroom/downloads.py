"""One-tap in-app downloads (user rule, Dec 28, 2026).

One click and the download starts inside the app; the user is never
rerouted to HuggingFace, a release page, or any browser to fetch a
model, voice, pack, map, or update. The source may be a CDN under
the hood (GitHub redirects release assets to its asset CDN); the
user stays in the app with progress, pause/resume, cancel, retry,
SHA-256 verification, and an honest activate step.

Security shape: the client never supplies a URL. It names an asset
from the server's own cached release metadata, and this module only
accepts URLs pinned to this repo's release downloads / tag archives,
following redirects only to GitHub's asset hosts over HTTPS. A
checksum mismatch never activates: the file stays quarantined as
``.part`` and the state says so. When no checksum is published the
hash is reported as computed-but-unverified, never dressed up.
When sums are published but cannot be checked (fetch failed or the
file is not listed) the download fails closed as
``checksum_unavailable`` and never activates; retry re-checks the
sums against the complete ``.part`` instead of re-downloading it
or dead-looping on a range request past its end.
"""
import hashlib, json, os, re, threading, urllib.request

# Dual-slug window: current repo slug plus the former slug
# (named migration exception) so in-app update downloads keep
# working across the GitHub repo rename, in either order.
ALLOWED_PREFIXES = (
    "https://github.com/mwalikokelvo/AnFRoom/releases/download/",
    "https://github.com/mwalikokelvo/AnFRoom/archive/refs/tags/",
    "https://github.com/mwalikokelvo/KevoRoom/releases/download/",
    "https://github.com/mwalikokelvo/KevoRoom/archive/refs/tags/",
)
# Checksums live beside the assets: either slug's release-download
# prefix, never an archive prefix and never only the current slug
# (pre-rename releases carry the former slug in every asset URL).
_CHECKSUM_PREFIXES = tuple(
    p for p in ALLOWED_PREFIXES if "/releases/download/" in p)
_REDIRECT_HOSTS = ("github.com", "objects.githubusercontent.com",
                   "release-assets.githubusercontent.com",
                   "codeload.github.com")
MAX_BYTES = 2 * 1024 ** 3          # hard disk-fill ceiling
CHUNK = 262_144
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,119}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")


class _PinnedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        from urllib.parse import urlparse
        u = urlparse(newurl)
        if u.scheme != "https" or u.hostname not in _REDIRECT_HOSTS:
            raise ValueError("download redirect left the pinned hosts")
        return super().redirect_request(req, fp, code, msg, headers,
                                        newurl)


def _content_range_start(resp):
    """Start offset of a 206 Content-Range, or None if absent/bad."""
    headers = getattr(resp, "headers", None)
    value = headers.get("Content-Range") if headers else None
    m = re.match(r"^bytes (\d+)-(\d+)/(?:\d+|\*)$",
                 str(value or "").strip())
    if not m or int(m.group(2)) < int(m.group(1)):
        return None
    return int(m.group(1))


def _open(url, headers):
    req = urllib.request.Request(url, headers=headers)
    return urllib.request.build_opener(_PinnedRedirects).open(
        req, timeout=30)


def parse_checksums(text):
    """SHA256SUMS body -> {filename: sha256}. Lines that do not parse
    exactly are ignored; a name is never trusted beyond a basename."""
    out = {}
    for line in (text or "").splitlines()[:500]:
        m = re.match(r"^([0-9a-fA-F]{64})[ \t]+\*?(\S+)\s*$", line)
        if m:
            out[os.path.basename(m.group(2))] = m.group(1).lower()
    return out


class DownloadManager:
    """One update download at a time, resumable across restarts.

    opener(url, headers) -> response with .status/.headers/.read(n)
    is injectable so tests never touch the network.
    """

    def __init__(self, dest_dir, opener=None):
        self.dest = dest_dir
        self.opener = opener or _open
        # RLock: status() is called while holding the lock on the
        # no-op paths (pause/resume/cancel idle or done, start
        # of the same asset while downloading).
        self._lock = threading.RLock()
        self._thread = None
        self._stop = threading.Event()   # pause or cancel requested
        self._cancel = False
        self.state = {"status": "idle"}
        self._load_meta()

    # -- paths / persistence -------------------------------------------
    def _meta_path(self):
        return os.path.join(self.dest, ".download.json")

    def _paths(self, name):
        return (os.path.join(self.dest, name + ".part"),
                os.path.join(self.dest, name))

    def _save_meta(self):
        try:
            os.makedirs(self.dest, exist_ok=True)
            tmp = self._meta_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.state, f)
            os.replace(tmp, self._meta_path())
        except OSError:
            pass  # state still lives in memory; disk is best-effort

    def _load_meta(self):
        try:
            with open(self._meta_path(), encoding="utf-8") as f:
                saved = json.load(f)
        except (OSError, ValueError):
            return
        if not isinstance(saved, dict) or not _NAME.match(
                str(saved.get("name", ""))):
            return
        # A download interrupted by a restart is paused, never
        # silently "downloading" with no thread behind it.
        if saved.get("status") == "downloading":
            saved["status"] = "paused"
            saved["error"] = "interrupted by restart; resume to continue"
        part, final = self._paths(saved["name"])
        if saved.get("status") == "done" and not os.path.exists(final):
            saved["status"] = "failed"
            saved["error"] = "downloaded file is missing; retry"
        saved["downloaded"] = (os.path.getsize(part)
                               if os.path.exists(part)
                               else saved.get("downloaded", 0))
        self.state = saved

    # -- public API -----------------------------------------------------
    def status(self):
        with self._lock:
            out = dict(self.state)
        total, got = out.get("size"), out.get("downloaded") or 0
        out["percent"] = (min(100, int(got * 100 / total))
                          if total else None)
        return out

    def start(self, asset, checksums_url=None):
        """asset: {name, url, size, sha256?} from server metadata."""
        name = str(asset.get("name", ""))
        url = str(asset.get("url", ""))
        if not _NAME.match(name) or ".." in name:
            raise ValueError("bad download name")
        if not url.startswith(ALLOWED_PREFIXES):
            raise ValueError("download URL is not pinned to this repo")
        size = asset.get("size")
        if size is not None and (not isinstance(size, int)
                                 or size < 0 or size > MAX_BYTES):
            raise ValueError("download size is not acceptable")
        sha = str(asset.get("sha256") or "").lower()
        if sha and not _SHA.match(sha):
            raise ValueError("bad published checksum")
        if checksums_url and not str(checksums_url).startswith(
                _CHECKSUM_PREFIXES):
            raise ValueError("checksum URL is not pinned to this repo")
        with self._lock:
            if self.state.get("status") == "downloading":
                if self.state.get("name") == name:
                    return self.status()
                raise ValueError("another download is already running")
            if size is None and self.state.get("name") == name and \
                    self.state.get("error") == \
                    "checksum_unavailable":
                # The .part is complete (only the sums check
                # failed); its length is the size, so retry goes
                # straight to re-checking the sums. Without this,
                # an unknown-size asset resumed with a range past
                # the end and dead-looped on every retry.
                part, _ = self._paths(name)
                got = self.state.get("downloaded")
                if isinstance(got, int) and os.path.exists(part) \
                        and os.path.getsize(part) == got:
                    size = got
            self.state = {
                "status": "downloading", "name": name, "url": url,
                "size": size, "downloaded": 0, "error": None,
                "sha256": None, "expected_sha256": sha or None,
                "verified": None, "checksums_url": checksums_url}
            self._stop.clear(); self._cancel = False
            self._save_meta()
            self._thread = threading.Thread(target=self._run,
                                            daemon=True)
            self._thread.start()
        return self.status()

    def pause(self):
        with self._lock:
            if self.state.get("status") != "downloading":
                return self.status()
            self._cancel = False; self._stop.set()
        self._join()
        return self.status()

    def resume(self):
        with self._lock:
            st = self.state
            if st.get("status") not in ("paused", "failed"):
                return self.status()
            asset = {"name": st["name"], "url": st["url"],
                     "size": st.get("size"),
                     "sha256": st.get("expected_sha256")}
            checksums = st.get("checksums_url")
        # A checksum mismatch must re-download from scratch: resuming
        # corrupt bytes can never verify. Checksum-unavailable keeps
        # its complete .part: retry only re-checks the sums.
        if st.get("error") == "checksum_mismatch":
            part, _ = self._paths(st["name"])
            try: os.remove(part)
            except OSError: pass
        return self.start(asset, checksums)

    def cancel(self):
        with self._lock:
            if self.state.get("status") not in ("downloading",
                                                "paused", "failed"):
                return self.status()
            self._cancel = True; self._stop.set()
            name = self.state.get("name")
        self._join()
        part, _ = self._paths(name)
        try: os.remove(part)
        except OSError: pass
        with self._lock:
            self.state = {"status": "cancelled", "name": name}
            self._save_meta()
        return self.status()

    def final_path(self):
        """Path of the verified/finished file, or None. A checksum
        mismatch or unfinished download never yields a path."""
        with self._lock:
            st = dict(self.state)
        if st.get("status") != "done":
            return None
        _, final = self._paths(st["name"])
        return final if os.path.exists(final) else None

    def _join(self):
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=35)

    # -- worker ----------------------------------------------------------
    def _set(self, **kw):
        with self._lock:
            self.state.update(kw); self._save_meta()

    def _expected_sha(self, st):
        if st.get("expected_sha256"):
            return st["expected_sha256"]
        url = st.get("checksums_url")
        if not url:
            return None
        try:
            with self.opener(url, {"User-Agent": "AnFRoom"}) as r:
                body = r.read(262_144).decode("utf-8", "replace")
            return parse_checksums(body).get(st["name"])
        except Exception:
            return None  # unverified, said plainly in the status

    def _run(self):
        with self._lock:
            st = dict(self.state)
        part, final = self._paths(st["name"])
        try:
            os.makedirs(self.dest, exist_ok=True)
            offset = os.path.getsize(part) if os.path.exists(part) else 0
            if st.get("size") is not None and offset > st["size"]:
                os.remove(part); offset = 0  # stale/corrupt partial
            if st.get("size") is not None and offset == st["size"]:
                # Complete partial (died after last byte, before
                # hash/rename): fetching would draw a 416 and
                # dead-loop every retry. Go straight to verify.
                open(part, "ab").close()  # size 0: part may not exist
                self._set(downloaded=offset)
                self._finish(st, part, final, offset)
                return
            for attempt in (0, 1):
                headers = {"User-Agent": "AnFRoom"}
                if offset:
                    headers["Range"] = f"bytes={offset}-"
                with self.opener(st["url"], headers) as resp:
                    status = getattr(resp, "status", 200)
                    if status == 206 and \
                            _content_range_start(resp) != offset:
                        # A 206 starting elsewhere would splice
                        # wrong bytes onto the partial (silent when
                        # size/SHA are unknown): restart from
                        # scratch once, then fail honestly.
                        if attempt == 0 and offset:
                            offset = 0
                            continue
                        raise ValueError(
                            "server resumed at the wrong offset")
                    if offset and status != 206:
                        offset = 0  # Range ignored: restart honestly
                    total = st.get("size")
                    length = resp.headers.get("Content-Length") \
                        if getattr(resp, "headers", None) else None
                    if total is None and length \
                            and str(length).isdigit():
                        total = offset + int(length)
                        if total > MAX_BYTES:
                            raise ValueError(
                                "download exceeds size ceiling")
                        self._set(size=total)
                    got = offset
                    self._set(downloaded=got)
                    with open(part, "ab" if offset else "wb") as f:
                        while True:
                            if self._stop.is_set():
                                self._set(
                                    status="cancelled" if self._cancel
                                    else "paused", downloaded=got)
                                return
                            chunk = resp.read(CHUNK)
                            if not chunk:
                                break
                            got += len(chunk)
                            if got > MAX_BYTES or (total is not None
                                                   and got > total):
                                raise ValueError(
                                    "download larger than published size")
                            f.write(chunk)
                            self._set(downloaded=got)
                break
            if total is not None and got != total:
                raise ValueError("download ended early; resume to finish")
            self._finish(st, part, final, got)
        except Exception as e:
            if self._stop.is_set():
                self._set(status="cancelled" if self._cancel else "paused")
            else:
                self._set(status="failed",
                          error=str(e)[:200] or "download failed")

    def _finish(self, st, part, final, got):
        h = hashlib.sha256()
        with open(part, "rb") as f:
            for chunk in iter(lambda: f.read(CHUNK), b""):
                h.update(chunk)
        digest = h.hexdigest()
        expected = self._expected_sha(st)
        if not expected and st.get("checksums_url"):
            # Sums published but unconfirmable: fail closed, distinct
            # from no checksum published at all.
            self._set(status="failed", error="checksum_unavailable",
                      sha256=digest, verified=False, downloaded=got)
            return
        if expected and digest != expected:
            # Quarantine: never renamed into place, never activatable.
            self._set(status="failed", error="checksum_mismatch",
                      sha256=digest, expected_sha256=expected,
                      verified=False, downloaded=got)
            return
        if self._stop.is_set():
            # Cancel/pause landed during hashing: never activate.
            self._set(status="cancelled" if self._cancel else "paused",
                      downloaded=got, sha256=digest, verified=None)
            return
        os.replace(part, final)
        self._set(status="done", error=None, downloaded=got,
                  sha256=digest, expected_sha256=expected,
                  verified=True if expected else None)
