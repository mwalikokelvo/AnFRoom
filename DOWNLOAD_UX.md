# Download UX — one click, in-app, never rerouted

User rule (Dec 28, 2026, permanent): one click and the download
starts in-app; never reroute the user to HuggingFace or another
site to get a model/voice/pack/update. Source may be a CDN under
the hood; user stays in app with progress/resume/SHA/install.

## Audit (Dec 28, 2026) — every download/install surface

KevoRoom has no model, voice-pack, or map downloads (no HuggingFace
reference anywhere in the repo). If one is added it must use
`kevoroom/downloads.py`, the shared in-app downloader.

| # | Surface | Before | Now |
|---|---------|--------|-----|
| 1 | Update dialog, matching platform build | **External reroute**: `window.open(asset_url)` — and in the Android WebView off-origin navigation is blocked, so the tap did nothing at all | One tap downloads in-app: progress %, pause/resume (Range), cancel, retry, SHA-256 verify, honest OS activate label |
| 2 | Update dialog, no matching build (macOS/iOS/unknown) | **External reroute** to the release page to choose | In-app asset chooser with sizes; iOS labelled no build; one tap per file |
| 3 | Update check rate-limited by GitHub | **External reroute** to the release page | Pinned source zip downloads in-app, labelled; "Check again" re-checks in-app for app builds |
| 4 | Marketplace install/rollback/uninstall | In-app API, preview + scope confirm, signed local catalogue | Unchanged (already in-app) |
| 5 | Intake "Download original" | In-app ranged download to a blob; **silently broken in Android WebView** (no download listener) | Android `DownloadListener` + bridge saves blob downloads to Downloads |
| 6 | Bot export `.bot.json` | Blob download; broken on Android as above | Same bridge |
| 7 | ACK proof JSON export | Blob download; broken on Android | Same bridge |
| 8 | Portable records export | Blob download; broken on Android | Same bridge |
| 9 | Toolbox result file | Blob download; broken on Android | Same bridge |
| 10 | Desk update gate (`desk_update_*` API) | State machine only, no UI, downloads nothing | Manual/planner surface, labelled here; the real download is surface 1 |
| 11 | PWA install | Manifest only; browser/OS prompt | Manual (OS-owned prompt; no in-app button can force it) |
| 12 | E2EE optional dependency | Error message says `pip install …` | Manual (terminal step, labelled in the message; core stays stdlib) |
| 13 | ffmpeg for reel render | Error message says install ffmpeg | Manual (labelled in the message; no substitute faked) |
| 14 | Tip jar link | External, labelled "external, unlocks nothing" | Not a download; stays, honestly labelled |

## How the update download works

- The client names an asset from the server's own cached release
  metadata; it never supplies a URL. URLs are pinned to this repo's
  release downloads / tag archives; redirects only to GitHub asset
  hosts over HTTPS.
- Size is shown before the tap, with a large-download Wi-Fi warning
  at 20 MB+. Licence line is shown (no licence file is published
  with the release yet — said plainly, not invented).
- Progress, pause/resume (HTTP Range; a server that ignores Range
  restarts honestly), cancel (partial removed), retry. State
  persists beside the database; a restart turns "downloading" into
  "paused", never a fake spinner.
- SHA-256: verified against the asset digest or the published
  SHA256SUMS before the file can be used. Mismatch quarantines the
  file and blocks install; retry re-downloads from scratch. No
  published checksum = hash shown as unverified, never faked.
- Activate is an honest OS step, labelled per platform: Android
  installer confirmation (bridge + read-only content provider,
  install permission asked by Android), Windows installer, macOS
  disk image (unsigned warning), Linux AppImage, or source unzip +
  restart with rollback. Nothing installs silently. "Save a copy to
  this device" streams the verified file same-origin from the room.
- Owner-only endpoints; partner/anonymous requests get 403.

Device proof (Android installer prompt, Downloads save, WebView
bridge) is UNVERIFIED until run on a real phone.
