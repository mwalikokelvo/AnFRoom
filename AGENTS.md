# AGENTS.md — Kevo Room

Private partner-coordination room. User decides · Dot owns queue ·
Codex builds · Kevo reviews/merges (green, independent review, one at
a time) · Grok bots keep lanes · Claude advises/builds when invited.
Main locked: branch + PR. Ponytail: smallest change that fully
solves it. Ad-free, no premium upsell, never commit secrets, no
spending, private/sideloaded only unless the user decides otherwise.

## Prompt Pyramid forever gate (User, Dec 13, 2026)
Everything passes through this before building — every task, study,
build and PR. See PROMPTING.md; enforced by `kevoroom/prompting.py`.

1. Outcome: the finished thing, not steps.
2. Check: a pass/fail check you can run.
3. Research: read repo/docs/source first; cite what you read.
4. Interview: when unclear, ask the user plain questions one at a
   time, write the spec (Version 1 vs Later), then build.
5. Examples: 1–3 real examples of good output / taste.

No massive prompts, IMPORTANT/ALL CAPS pressure, "think hard" or
"keep going, don't be lazy" as substitutes. Ungated tasks are intake
only (`Proposed`): interview, `attach_prompt_gate`, then claim.
Registry `queued`/`built` need the gate; `learned` is intake.
Every PR fills the Prompt Pyramid checklist in the PR template.

## Working rules
- Naming: never write the user's personal name in code, docs, seed
  data, tests, commit messages or PR text. Use `user`/`User` for the
  person (possessive: the user's), `owner` for the owner role/fixture,
  and `Always&Forever` for the brand/full-name form. Identifiers too:
  the waiting-on-the-user status/action/API keys were renamed to the
  `user` form on Dec 17, 2026 with shape-based DB migration and input
  aliases (nothing breaks; the old strings are never written again).
  Signing/package names and the owner username in repo URLs/API paths
  and `Kevo` stay as-is.
- Tests: `python -m unittest discover -s tests -v`
  (CI installs `requirements-e2ee.txt` first; core is stdlib-only).
- Evidence or UNVERIFIED on completion; never verify your own work.
- CLAIM = PROOF (user, Dec 22, 2026): no 'built/queued/merged/released/done' claim without checking the canonical source (this repo / canonical spine / filesystem) in the same breath. Never declare work missing from one unchecked location. One canonical folder per system; diverged duplicates are detected and unified, never written to in parallel. The user never follows up agent claims; agents audit their own and report false ones plainly.
- Public rooms never grant decision/merge/release/spending authority.
- Every install starts empty; no secrets or personal memory bundled.
- Harvest after every study/PR: `harvest_check` per-app verdict or
  reject with evidence; shared core once, each app only its slice.
- Corrections become rules once (`add_rule`), applied everywhere.
- CLAIM = PROOF (user, Dec 22, 2026): no built/queued/merged/released/
  done claim without checking the canonical source (this repo / canonical
  spine / filesystem) in the same breath; never declare work missing from
  one unchecked location; diverged duplicates are unified, never written
  in parallel; agents audit their own claims.

- Download UX (user, Dec 28, 2026, permanent): one click and the
  download starts in-app; never reroute the user to HuggingFace or
  another site to get a model/voice/pack/map/update. Source may be
  a CDN under the hood; user stays in app with progress,
  pause/resume, cancel, retry, SHA-256 verify, size warning,
  licence, and an honest OS activate label. Shared core:
  `kevoroom/downloads.py`; audit in `DOWNLOAD_UX.md`. Manual/OS
  steps are labelled manual in the UI, never dressed as in-app.

## Correction -> check (User, Dec 29, 2026, permanent)
Every correction becomes a lint rule, type, or test instead of another
prose line. Banned patterns live in `tools/c2c_bans.json` (id, pattern,
why, replacement, source) and are enforced by
`tools/correction_to_check.py` in CI and `tests/test_correction_to_check.py`.
A ban always names its replacement. Escape: same-line
`c2c-allow: <ID> <reason>` plus reviewer sign-off in the PR; bare
escapes fail. Changing the ban list, the checker, or CI needs
independent review (`.github/CODEOWNERS`; convention-only until branch
protection requires code-owner review — never relax protection to
force a merge). Review reads the proof pack (PR template: core-journey
command + result, desktop + mobile screenshots for UI), not only the
diff. Cheap lint first, proof pack on the core journey only.
Factory gate: a correction claimed fixed at submit/verdict must
link its lint/type/test, and `passed` requires a proof pack
(`kevoroom/factory.py`); refusing is the point, not a bug.
