# Changelog

## Unreleased

- Update download route finished: the dialog POSTs same-origin
  `/update-download` (pause/resume/retry/cancel subpaths; the older
  `/api/update_download*` alias still works), progress polls
  `/update-download-status`, and no release-page URL is carried in
  the update payload at all — there is no route out of the app to
  fetch an update. Dialog code moved to lazy `update.js` (loaded
  after the dashboard renders, not precached), bringing the shell
  back inside its budget. Resume proven against a synthetic local
  HTTP server (Range honoured and ignored). Device proof
  UNVERIFIED.

- Key Shield: owner-only memory-only secret broker — agents hold
  `{{secret:name}}` placeholders, injection only to the approved
  host/header, TTL expiry with delete receipts, redacted audit,
  factory guard strips placeholders then shape-scans. Device and
  live-partner proof UNVERIFIED.

- Factory take-it-far loop: severity-ranked weakest-first findings,
  severe findings block iterate/passed until fix+proof at the new
  head and a fresh review round; receipt in job/export. Device and
  live-partner proof UNVERIFIED.

## 0.2.0

First downloadable apps release. Before this, releases were source
only; now every platform gets a real app. The v0.2.0 assets were
built locally on the build VM (GitHub Actions minutes exhausted
until Jan 1, 2027) and smoke-tested there; CI re-verifies the
packaging workflow when Actions resumes. Note the shipped Windows
form (NSIS installer + embeddable-Python zip with KevoRoom.bat,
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
