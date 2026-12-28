# Decision board + launchpad tracker (idea-rescue, Dec 27)

Scout C10 / Dissector launchpad-tracker, rescued from the ideas
ledger. Original implementation; patterns only.

## Decision board — only decisions
`decision_board` returns ONLY pending decision asks plus escalated
review streams whose ask is already answered (clearing still owed).
Answered/withdrawn history never appears. An escalation surfaces as
its pending ask and is counted once, never twice. The wake notice
is content-free by construction — count + oldest-waiting timestamp,
never a question, workstream or answer — so it is safe on a lock
screen / phone PWA. Answering records the answer only (human_gate
rules unchanged: human-only, answer != action). UI: Decision board
panel (`static/decisions.js`, lazy-loaded on first Work-group
open, not deferred/SW-precached), option buttons or free text.

## Launchpad tracker — done-check before pickup, proof before close
A card cannot be created without a done-check the server can run:
`contains`, `not_contains`, `sha256`, `min_words`, `json_has_key`,
`matches` (bounded, risky patterns refused). Checks are declarative
assertions over proof text — never shell — so "executable" cannot
become remote code execution. Pickup is atomic and named (second
pickup refused naming the taker). Submitting proof runs the check:
pass closes with a receipt (taker, kind, proof sha256); fail stays
taken and the attempt count rises, never hidden. Only the taker or
a human submits proof or releases (hold-to-confirm in the UI);
release returns the card to the pool with history intact.

Micro-interaction slice (Scout C12, partial): button-to-progress on
answer/load/proof with `prefers-reduced-motion` respected, and
hold-to-confirm release. The rest of C12 stays stranded.

Not built here: per-partner API use without seeing the key (secret
placeholder broker) — separate slice, needs its own design.
