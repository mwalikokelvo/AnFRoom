# Changelog

## 0.2.0

First downloadable apps release. Before this, releases were source
only; now every platform gets a real app built by CI.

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
