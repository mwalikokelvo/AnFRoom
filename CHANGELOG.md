# Changelog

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
- Honest limits unchanged: unsigned Windows exe, self-signed
  APK, E2EE crypto desktop-only, device/live-partner proof
  UNVERIFIED.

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
