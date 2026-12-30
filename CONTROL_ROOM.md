# Agent control room

Outcome: one board for delegated agent work — what needs attention,
what is working, what is pinned — plus an ACP agent registry the owner
can add to and test, a session diff viewer, and delegation receipts.

## What is real

- **Sessions** persist in SQLite (`cr_sessions`) with a validated
  status machine (`idle/working/needs_attention/done/failed`;
  `done -> idle` and friends are refused) and a transition history.
  The board groups from stored state: Needs attention / Working /
  Pinned (pinned wins over status, badge still shows it) / Idle & done.
- **ACP registry** (`cr_agents`, owner-only): add an agent by name with
  a stdio command, an HTTP endpoint, or the built-in mock. Duplicate
  names and credential-bearing URLs are refused. **Test** sends one
  ACP-style JSON-RPC `initialize` handshake:
  - stdio: spawned argv-only, never a shell, 6s cap, bounded stdout,
    killed on timeout. This runs the command the owner typed — that is
    the point of a registry, and why every method is owner-only.
  - http: one POST, 6s cap, response size-capped.
  - mock: answers in-process, labelled mock in the UI, the verdict and
    the stored last-test. It never claims a real agent answered.
  A passing test proves only that something answered `initialize` at
  test time. Registering does not run tasks on the agent.
- **Diff viewer**: unified diffs are parsed server-side (files, +/-
  counts, hunks, binary/rename/new/deleted, hunk content that looks
  like headers). Per-file included/pending choices persist on the
  session; totals shown are for included files, with full totals named.
- **Delegation receipt**: Markdown/JSON export of who (agent), task,
  status, evidence, included/pending files and transition history,
  generated from stored state. A receipt records what was recorded; it
  does not prove the work was verified.

## Check

`python -m unittest tests.test_control_room -v` — board grouping,
persisted transitions, invalid-jump refusal, pin/unpin, mock labelled,
registry validation, real stdio handshake against a synthetic agent
script, real HTTP handshake against a loopback server, missing-binary
honest failure, diff parse/toggle/receipt, owner-only.

Device/PWA judgement UNVERIFIED until tried on a phone.
