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
