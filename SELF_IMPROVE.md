# Self-improvement loop — granted by default in the buildup

User, Dec 28 2026: the system "has been granted the ability to
self improve by default in its buildup"; opt-out is done "with
my permission first" — it may not opt itself out without the
owner's permission; the rest is free unless danger is
anticipated in the action, then pause and ask plainly.

## What exists (`kevoroom/self_improve.py`, sole writer)

- **Default ON.** A fresh install gets `enabled=1`
  (`DEFAULT_ENABLED`, inserted on first ensure, including from
  `factory_start` in the buildup). No opt-in step. Factory job
  summaries and the factory board carry the state.
- **Cannot opt itself out.** Non-owner disable/resume attempts
  are refused, ledgered (`self_opt_out_refused`), and recorded
  as requests awaiting the owner (`request_disable` /
  `decide_disable`). Only the owner's explicit permission turns
  it off; the panel button reads "Turn off — needs your
  permission". Off really stops forward steps (observe /
  propose / review / fix / prove / apply refuse); rollback,
  status and ledger still work.
- **Loop.** Observe registered local check targets (rule:
  `int_range:LO:HI`, `nonempty_text`, `no_placeholder_text`) →
  failure becomes a cycle → propose → fresh hostile review by a
  different actor (self-review and fixer-review refused) →
  fix the weakest point named → fresh review → proof (rule
  re-run on the proposed value) → apply locally with a
  rollback snapshot → rollback restores it. Stale cycles
  (target changed since observed) are refused at apply.
- **Fences in code.** Spend / post / send externally / secret
  access or use / merge / release / publish are refused for the
  loop even with owner approval claimed; refusals are
  ledgered. Least privilege: only observe/propose/review/
  fix_local/prove/apply_local/rollback scopes exist. Security
  trifecta (private data + untrusted content + external
  communication) needs the owner's approval for that exact
  action, and an agent claiming owner approval is refused.
- **Danger pauses and asks.** Destructive, irreversible,
  security-weakening, data-loss or trifecta-risk actions pause
  with a plain-language risk message and wait for the owner's
  permission; safe improvements proceed freely.
- **Ledger.** Append-only (SQLite triggers refuse update and
  delete), one receipt per step with actor and timestamp,
  exportable as markdown (`self_improve_export`).
- **Synthetic proof.** `self_improve_synthetic_proof` seeds
  `sandbox_retry_limit=0` against `int_range:1:5`, runs the
  full loop with two distinct recorded loop identities
  (proposer vs reviewer, labelled synthetic), proves rollback
  restores 0, then applies the fix (3) for real.

## Honest scope

Targets are registered local values; no external AI is called
by this module, nothing leaves the room, and it never merges,
releases, spends, posts, or reads secrets. Agents drive cycles
through the API. Live partners and on-device UI are UNVERIFIED
until the owner looks on a real device.
