# Changelog

## Unreleased

- Native app window: packaged Windows/macOS builds open AnFRoom
  in its own window, not a browser tab (--browser opts in; native
  failure is labelled before any fallback; Linux needs GTK/WebKit
  system libraries for the native window, else labelled browser
  fallback). Android: port conflict reuses a healthy same-version
  room or falls back to a nearby port (sign-in token is per-origin,
  so re-paste it there; room data is kept), plain Retry dialog
  instead of a raw error screen. Stale-server guard: if an older
  room server holds the port, the launcher names it instead of
  flashing shut while the browser shows the old build.
- Declutter: signed-out first screen is sign-in (empty Views /
  activity / board / talk pill hidden until sign-in), display
  controls fold into one Display menu, duplicate Digest panel
  removed (summary stays in hero, digest API unchanged), Bridge
  Desk preview/checklist/export wired to the server (was dead).

- Mobile bottom tab bar: on narrow screens the rail groups become
  a fixed bottom tab bar in Bar navigation (non-Bar drawers keep
  their own layout), with safe-area insets and fast-scroll
  top-actions hiding. Device/taste UNVERIFIED.

## 0.2.2

- Renamed to AnFRoom everywhere user-facing and internal (package,
  assets, installer, PWA). Install identity, signing, crypto domain
  strings, relay address and sync namespace are unchanged, and
  existing data folders, databases, storage keys and environment
  names are read as before (dual-read migration), so updating over
  0.2.1 keeps sign-in and room data.
- Update system completed: automatic check on start and on close,
  manual "Check for a newer release", popup with Download now /
  Remind me later / Skip version (reminder and skip persisted),
  one-click in-app download with progress, install over existing.
  Release lookup and download allowlist accept both the current
  and former repository slug across the repo rename.

## 0.2.1

Corrective release. Supersedes the v0.2.0 packages, which are on
install hold: packaged startup could open another local service
if its own bind failed. 0.2.1 waits for its own bound server and
fails closed on an occupied port (#164).

- Update detection works end to end: version truth, no-token
  path, honest status (#151).
- Plaintext workflows refused in encrypted rooms; imported plans
  confined to their folder and never trusted as approved (#161).
- Receiver-acknowledged handoffs with deadline escalation (#167).
- Project pack UI click-path with honest metric dates/labels;
  Forget clears the pack fully (#159).
- Reel Studio readiness tied to preview/source constraints;
  no false ready (#162).
- Workflow files UTF-8 on every platform; APK contents verified
  inside the nested archive (#166).
- Drag-and-drop intake for documents/media with committed-file
  preservation (#168, #170); portable record export/import with
  receipts and consistent permissions (#171, #173); partner runs,
  edit gate and session receipts wired in (#172); model-claim
  fit/hype check (#156).
- One-account app-data sync (#152): account paths handled before
  download routes, owner/token generation fence on the update
  dialog; Windows pack manifest keys are POSIX and legacy packs
  still verify. Two-device proof UNVERIFIED.
- Signal receipt export (#165), owner-switch private boundary
  (#169: candidate token never persisted before the owner check,
  prior-owner panels cleared on switch/Forget), and decision
  board + launchpad (#179, lazy on Work open, labelled controls).
  Device/live-partner proof UNVERIFIED.

- Update download route finished: the dialog POSTs same-origin
  `/update-download` (pause/resume/retry/cancel subpaths; the older
  `/api/update_download*` alias still works), progress polls
  `/update-download-status`, and no release-page URL is carried in
  the update payload at all — there is no route out of the app to
  fetch an update. Dialog stays lazy `update.js` (loaded only when
  an update is available, not precached); shell caps unchanged.
  Resume proven against a synthetic local HTTP server (Range
  honoured and ignored, wrong-offset 206 never spliced). Device
  proof UNVERIFIED.

- Fresh-Context Probe: partner/model plain vs told-test vs persona vs reverse-coded prompts, probe_plan/probe_report dispatch, manual answers labelled, shift/effect-size, one-click JSON/CSV. Device UNVERIFIED.

- Process folders: partners share one folder per process instead of an agent per process — `python -m anfroom.process_folder` init/lint/packet/pack/verify/index, format v1 shared with AnF/Books/Spanish/spine; verify is the room gate for shared packs (zip-slip rejected, hash manifest when present, lint-only receipt for app-made zips, secrets withheld, nothing auto-executed). Folder does not run itself. Tests `tests/test_process_folder.py`. Device UNVERIFIED.

- Stack Desk: 24 good/better/best platform picks claim-checked
  Dec 28, 2026, rule-filtered picker, egress/MAU/email/fee cost
  calculator, ours-map + Cloudflare consolidation plan. Signups,
  domains, payments, deploys are user taps. Device UNVERIFIED.

- Key Shield: owner-only memory-only secret broker — agents hold
  `{{secret:name}}` placeholders, injection only to the approved
  host/header, TTL expiry with delete receipts, redacted audit,
  factory guard strips placeholders then shape-scans. Device and
  live-partner proof UNVERIFIED.

- Factory take-it-far loop: severity-ranked weakest-first findings,
  severe findings block iterate/passed until fix+proof at the new
  head and a fresh review round; receipt in job/export. Device and
  live-partner proof UNVERIFIED.

- Honest limits unchanged: unsigned Windows exe, self-signed
  APK, E2EE crypto desktop-only, device/live-partner proof
  UNVERIFIED.

## 0.2.0

First downloadable apps release. Before this, releases were source
only; now every platform gets a real app. The v0.2.0 assets were
built locally on the build VM (GitHub Actions minutes exhausted
until Jan 1, 2027) and smoke-tested there; CI re-verifies the
packaging workflow when Actions resumes. Note the shipped Windows
form (NSIS installer + embeddable-Python zip with AnFRoom.bat,
script in packaging/windows/) differs from the CI workflow's
PyInstaller portable exe; both run the same room code.

- Android APK: on-device room host (embedded Python, loopback,
  private database) with in-app WebView, plus optional connection
  to an HTTPS room host. Self-signed for sideloading.
- Windows portable exe + zip; Linux tar.gz portable + AppImage.
  Desktop apps run the full room server on loopback and open it in
  the browser; data in the per-user data folder.
- Deep-green/gold arch-and-key icons at all sizes/masks.
- Includes everything merged since 0.1.1: harness runs + workbench,
  persistent session planner, study accountability, listing pack,
  outreach desk, fleet routing, human-gate/attention/retention
  privacy fixes, session-plan truth, fleet readiness, cron truth.
- Honest limits: unsigned Windows exe (SmartScreen warning),
  self-signed APK (not store signing), E2EE client crypto bundled
  on desktop only, device/live-partner/soak proof UNVERIFIED.

## 0.1.1

Offline-relay P1 corrective (source only).

## 0.1.0

First tangible release (source only).
