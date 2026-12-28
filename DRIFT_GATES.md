# Drift gates — opinion along the process

Owner direction, Dec 28 2026: full automation leaves no room, time
or space for human opinion during the process; off a little becomes
off a lot, then restart. Gate every stage — slow down to go faster.
Opinion injection along the process makes a better product.

## What actually works (drift_gates.py, panel, dispatch)

- **Drift meter per factory stage** (plan/build/review/fix/proof/
  land): declared intended items vs actual artifact items, plus
  finding severities, computed to a 0–100 score and band
  on-track (<20) / drifting (20–49) / off-course (≥50). Missing and
  extra items are named. Empty intent for a stage is refused, so
  the meter cannot be gamed to zero by declaring nothing.
- **Opinion slots, batched**: a gate that opens enters the needs-you
  queue; all waiting requests across jobs render as ONE numbered
  decision list, answered by number — no partial drip. Only the
  drifted stage's forward step waits (`drift_advance` refuses that
  stage; other stages and other jobs advance — proven in tests).
  A waiting gate cannot be rechecked away or rewritten around by
  redeclaring intent; owner opinion comes first, then recheck.
- **Cost math in every receipt**: stage index, drift, estimated
  rework units now vs at the end (10 units/stage × stages touched
  × drift/100), units saved by correcting now. Labelled estimate,
  never measured time.
- **Gate presets**: `every_stage` / `drift_threshold` (default,
  threshold 20, the drifting band start) / `danger_only` / `off`. Off needs owner
  permission: an agent may only tighten gates, never loosen or
  disable them (refusal ledgered). Danger flags pause for the
  owner under every preset, off included — labelled in the panel.
- **Opinion injection receipts**: owner opinion recorded and the
  course change actually applied — `correct_course` (stage redo,
  recheck required), `update_intent` (intent replaced, recheck
  required), `accept_drift` (actual becomes intent, accepted
  score kept). Receipts appear in the factory job export.
- **Factory wiring**: `factory_submit` refuses while a plan/build
  drift gate waits; the factory summary and export carry the drift
  section. factory.py stays sole writer of factory_jobs; drift
  writes only its own tables. The factory still never merges.

## Synthetic proof

Seeded job drifts at stage 2 (build): intent parser/tests/docs,
actual parser/shiny-ui plus a sev-5 finding → 72/100 off-course,
gate catches it, a parallel job still advances, owner opinion
corrects course, recheck 0/100, advance proceeds. Cost estimate:
rework now 15 units vs 44 at the end — 29 saved. Labelled
synthetic; run it from the panel or `drift_synthetic_proof`.

## Honest scope

Drift measures declared intent vs declared actual and recorded
findings. It does not inspect code, judge quality beyond what was
declared, or call any external AI. Cost units are an estimate.
Device UNVERIFIED — panel not yet judged on a real device.
