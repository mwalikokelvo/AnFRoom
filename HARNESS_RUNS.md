# Harness runs — same task, honest winner

The tool around a model decides what it reads first, whether it asks
before deciding, and whether it proves the work before reporting.
Comparing tools is only honest on the same task, same prompt and same
starting commit — `kevoroom/harness_runs.py` refuses anything else.

- `compare(runs, need)` — needs: `ask-first`, `decide-and-prove`,
  `decide-and-learn`, `fastest-verified`, `cheapest-verified`. A run
  wins only with evidence actually run (all tests pass, build and
  typecheck pass); unverified runs are named and cannot win. When
  models differ, the report says it compares tool+model, not harness
  alone. Scope violations (editing outside the asked area) count
  against a run; disagreements with the brief that it reports count
  for it.
- `one_line_change(before, after)` — change one instruction line,
  rerun, and attribute the behaviour delta only if exactly one line
  moved; more than that is UNVERIFIED attribution.
- `selection_gate(parent, candidate)` — making a revision and deciding
  to keep it are separate jobs. The candidate replaces the parent only
  when it beats it on a held-out check; practice/dev gains that do not
  survive held-out are named as flattery, not shipped.

Wired: `harness_compare` / `harness_one_line` / `harness_selection`
dispatch tools and the "Harness runs" panel (More group) in the web UI.
Original implementation; no third-party code or text copied.

## Workbench (dispatch → parallel → review → winner)

`kevoroom/harness_workbench.py` builds the rest of the harness loop,
original equivalents of the three styles in the study:

- `plan_dispatch(task, start_commit, ...)` — one task to ask-first /
  decide-and-prove / decide-and-learn lanes in parallel waves, fair by
  construction (same task_id/prompt_hash/start_commit, own branch,
  tool allowlist, equal token/cost budget, stop conditions, report-back
  fields). High risk drops shell; merge/spend/send/release are never
  lane tools.
- `context_pack(items, token_budget)` — memory/context handling:
  pinned rules first, best priority-per-token next, dropped items as
  named stubs, secret-looking paths refused outright.
- `record_tool_calls(lane_plan, calls)` — tool-use ledger: allowlist
  violations are scope violations; the call that crosses token/cost
  budget is named.
- `usage_summary(runs)` — token/cost tracking with cost per verified
  run; unverified runs counted and named, never averaged away.
- `review_loop(author, reviewer, rounds)` — independent review loop:
  author never reviews own lane, fixed-but-unverified stays open, a
  repeated finding or exhausted rounds escalates instead of merging.
- `dispatch_tasks(room, actor, room_id, ...)` — plan plus one
  Proposed board task per lane; gate queues it, partners claim/run.
- `run_board(lanes)` — parallel board: running/blocked/review/done
  counts and the next action; a blocked lane never stalls the others.

Wired: `harness_dispatch` / `harness_context` / `harness_tool_calls` /
`harness_usage` / `harness_review` / `harness_board` dispatch tools and
the dispatch planner in the Harness runs panel. Winner selection stays
`compare()` above. UNVERIFIED: device, live partner runs.
