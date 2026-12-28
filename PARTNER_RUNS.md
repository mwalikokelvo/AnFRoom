# Partner runs — missions, edit approvals, session receipts

Dec 27, 2026 functioning-honesty round. Slices #118 (orchestration
plan), #122 (approve-every-edit gate) and #123 (session tree receipt)
landed as libraries with no caller — panel/planner show. This is the
wiring that makes each do its stated work, in `kevoroom/partner_runs.py`
plus the Partner runs UI panel, recording into run replay (#119).

## What actually functions
- **Mission dispatch** (`mission_create/list/get/event`): plans a role
  team (reviewer model differs from coder; private work never falls
  back to a public tier; secret fields *and* secret-shaped values
  refused), then creates one real room task per role and returns a
  receipt. Tasks are Proposed intake until a Prompt Pyramid gate is
  supplied or attached — never silently buildable. Outcomes record
  under dependency order (a reviewer cannot complete before the
  coder); pause/resume and dead-mission resume read the event log.
  Team agents must be registered partners; dispatch invents nobody.
- **Approve every edit** (`edit_gate_request/list/decide/consume`):
  reads flow with no request stored; partner edits/commands wait
  pending; only the owner decides, never the requester; approval is
  consumed exactly once, bound to agent + tool + summary hash, and
  expires in 15 minutes. Tool aliases (`edit_file`, `apply_patch`,
  `exec`, `git_push`, …) classify as ask; unknown tools ask.
- **Session receipts** (`session_create/list/get/append/compact/
  queue/run_faux/receipt`): append-only trees persist per room;
  branching appends under older nodes, compaction keeps the original
  branch, steers drain before follow-ups, and the receipt binds the
  exact path by SHA-256. Nodes are immutable once written.
- **Replay**: mission and session events record into a local-only
  replay recording automatically.

## Honest boundaries (labelled in the UI too)
- This room runs **no agent, shell, or subscription CLI**. Partners
  claim room tasks and build in their own worktrees; missions
  coordinate and prove, they do not execute.
- An adapter that never calls `edit_gate_consume` is **not gated** by
  this room. The gate binds adapters that check in; it cannot reach
  into a partner process that does not.
- **No live provider** is connected for sessions. Scripted replies
  are a labelled dry run; exhaustion stops, never invents. Real
  partner replies append as nodes.
- Private/invite rooms only; E2EE rooms refuse plaintext partner-run
  records; public rooms never grant this authority.
- Device and live-partner behaviour: UNVERIFIED until proven on a
  real install with real partners.

## Check
`python -m unittest tests.test_partner_runs tests.test_orchestration
tests.test_edit_gate tests.test_session_tree tests.test_replay -v`
