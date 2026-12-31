# Factory review rounds — recorded lenses, wait-all, a real cap

Dec 17, 2026. A software-factory pattern was studied as ideas
only (GPL source; no code, prompts or look copied — everything
here is original, on our own core). The audit found our gates
already stricter than the pattern (Prompt Pyramid, green-CI merge
Gate, builder never verifies, design gate, parked exact-call
approvals, eval verdicts, worktrees, registry) and exactly one
structural piece missing: review was **one boolean**. Several
lanes had merged with a second reviewer still owed, claimed in PR
text. This is the fix: independent review recorded, per lens, per
job, pinned to the SHA actually reviewed.

## What exists (`kevoroom/factory.py`, sole writer of its state)

A job is an existing gated, claimed task — no parallel job system,
no synced job folders. Three tables: `factory_jobs`,
`factory_verdicts`, `factory_fixes` (one verdict per lens per round, never
overwritten).

- **Spec, factory-only.** `factory_start(surfaces, assumptions,
  acceptance_criteria, risk)`: 1–12 criteria, assumptions named.
  Deliberately *not* new required Prompt Pyramid fields, so
  existing tasks and the registry seed are untouched; whether the
  seed would survive a stricter global gate was not tested and is
  not claimed. Unknown surfaces are refused — a typo must never
  silently drop the security lens.
- **Routed lenses, by code.** `code` always; `security` on auth,
  data, network, secrets, release, signing, spending, public or
  access surfaces, or high risk; `ux`+`ui` only when the job
  touches UI. A parser is not charged UI review, and non-required
  lenses read **n/a**, never a faked PASS.
- **Deterministic checks before reviewers.** `factory_submit`
  records `{command, result, guard}` and refuses red outright.
  Local tests + guard here; green CI stays the merge gate (private
  minutes are scarce). The head SHA is pinned for the round.
- **Verdicts.** Reviewer ≠ builder, `verify` capability, room
  member, SHA must match the pin (a stale review never counts),
  CHANGES needs named findings, PASS with an unmet criterion is
  refused as the contradiction it is, evidence required (the ui
  lens names its screenshot proof; a ui PASS means structure +
  proof supplied, the visual verdict stays UNVERIFIED until the
  owner looks on a real device). The verdict that would complete
  an all-PASS round is refused while any criterion was never
  confirmed met — checked before it is recorded, so the round
  stays in review and the lens can resubmit.
- **Take-it-far loop (user, Dec 28, 2026).** Every build runs
  draft -> fresh hostile review, weakest first -> fix+proof ->
  iterate, enforced here, not in prose. Findings carry severity
  1-5 + evidence (plain text stays accepted at severity 3);
  severe (>=4) needs evidence, a PASS carrying one is refused,
  and an open severe finding blocks the next `factory_submit`
  until `factory_fix` records summary + proof at the new head
  SHA, then blocks `passed` (owner approve included) until a
  fresh review round re-judges that head. Self-review was and
  stays refused; no `passed` without a completed review round.
  `factory_job`/`factory_export` carry the receipt: iterations,
  reviews, severe findings, fixes with proof, open severe.
- **Correction -> check + proof pack (user, Dec 29 2026).**
  A correction claimed fixed at `factory_submit`/`factory_verdict`
  (`corrections[]`, or a finding marked `status: fixed`) must name
  the lint/type/test that catches it now (`check`); missing is
  refused -- prose is not a check. `passed` requires a proof pack
  `{checks_run, skipped, unverified, artifacts}` with `checks_run`
  and `artifacts` non-empty, supplied at submit, verdict, or
  `factory_decide` approve of a complete round (owner included);
  a refused final PASS leaves the lens pending and the job open.
  A new submit resets the pack, so last round's proof never passes
  a new head. The pack and corrections ride `factory_job` /
  `factory_export`. Ban list, checker and CI wiring landed in
  PR #216 (`tools/c2c_bans.json`, `tools/correction_to_check.py`,
  `.github/CODEOWNERS`); changing them needs independent review,
  never the same PR that trips them. Live-partner proof is
  UNVERIFIED until a real job runs through it.
- **Wait-all.** Verdicts land in any order; the round closes only
  when every required lens is in. Missing is `pending`, named in
  every read, never pass. The builder reacts to one consolidated
  findings list, not the first reviewer.
- **Cap, plainly: max 2 rework rounds** (initial + 2 = up to 3
  review rounds). Still CHANGES after the second rework, the code
  itself escalates. No silent fourth round.
- **Needs-human card**, built by code and linked to an existing
  owner decision: why (cap exhausted / escalation surface /
  builder asked), criteria met vs unmet (unmet wins; never-
  confirmed is unmet), findings by lens, rounds + SHAs, exact
  questions (one per unmet criterion and escalation surface, plus
  the builder's own), recommendation. `factory_decide`: approve,
  or rework with a written note and a fresh cap. The decision row
  records the outcome immutably; the card keeps what was shown.
  Answering a factory decision through the generic `decide` is
  refused, so a job can never be stranded waiting.
- **Escalation by surface.** Signing, release, spending, public
  and access jobs go to the owner even when every lens passes.
- **No bypass, anywhere.** The factory never merges and never
  approves the merge Gate; `passed` only means the task may face
  verify, the Gate, green CI and the owner, unchanged. Plain
  `complete_task` refuses a factory job (only `factory_submit`
  opens its round), and plain `verify_task` refuses one that has
  not passed, so
  pending lenses cannot be skipped through the old boolean. An
  owner approve on an *unfinished* round resumes that round with
  its lenses intact — it does not skip them.
- **Reads.** `factory_job`, `factory_board` (owner; jobs by state,
  pending named), `factory_export` — the job folder as markdown on
  demand (spec, checks, verdict-first lens sections, card), a read,
  nothing synced.
- **Wired in the same PR** (the alwayson/design-gate lesson: no
  third unwired library): server TOOLS for all nine calls, lens
  chips on task cards (PASS/CHANGES/pending/n-a in text, never
  colour-only; round, rework n of 2, criteria n/m, who is waited
  on), and the needs-human card in the decision list with Approve /
  Rework-with-note. `textContent` only, existing tokens.

- **Video -> skill/agent intake (Dec 28, 2026).**
  `factory_video_agent` accepts a video study engine's draft --
  framework beats (seen/said/changed, each labelled observed,
  inference or gap; unlabelled refused), top 3 timestamps naming
  real beats, generated SKILL.md -- and starts the normal
  take-it-far job on it (parser+automation+network surfaces, so
  the security lens judges the generated agent). The draft is
  never stored whole: name, SHA-256, beat counts and labels are
  the receipt. Comment-funnel bait in the draft is refused.
  Gemini bring-your-own-key is Tier B public-only: intake must
  declare a public source, private material is refused, the job
  records sensitivity=public, and no key is accepted or stored.
  `factory_video_proof` records a passing proof run with receipt;
  `passed` (verdict round and owner approve alike) is refused
  until the proof sits at the exact pinned head. Severe findings
  still block iteration until `factory_fix` proof plus a fresh
  round, unchanged. Engine, device and live-provider behaviour
  are UNVERIFIED; tests are local and in-memory.

## Honest limits

- Identity and dissent now live in the council layer (COUNCIL.md):
  self-declared identity snapshots per verdict, diversity labels,
  second seats, challenge, rebuttal, adjudication, handoff packets
  and escaped-green debt. Self-declared stays self-declared; one
  reviewer may still hold several lenses, now visibly.
- Checks are the builder's recorded statement that local tests and
  guard passed; CI on the PR is the independent deterministic
  proof, and the Gate still wants its github.com evidence.
- A PR reference can ride a submit (`pr_ref`, COUNCIL.md); there is
  still no Gate-proposal link, and the pinned SHA is the real join.
- Releasing a claim mid-job strands the job with its named builder
  until the owner sorts it out; no silent reassignment.
- Live partners, real-device UI judgement and a real multi-round
  job are UNVERIFIED. Tests are local and in-memory.

## Out of scope, named (registry, not silent scope)

Parked-approval executor wiring, always-on server routes, intake
agent, cost/time per job, concurrency scheduler, COORDINATION.md
single-writer process change (owner decision: queue lines written
by the queue owner only, partners claim in the room), per-app
slices (apps get surface routing later; UI touched → screenshot
lens), auto-assigning reviewers. Cross-family enforcement landed
in COUNCIL.md (high risk only; normal risk is label-only).

## Rejected from the pattern

Auto-merge on confidence, bypass-permissions modes, LAN dashboard,
same-family-only review sold as independence, local merge to main,
a file board every agent writes.
