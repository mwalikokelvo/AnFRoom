# Session tree receipt

`kevoroom/session_tree.py` — one original slice adopting agent-toolkit
patterns studied Dec 23, 2026: a unified provider call shape with a
deterministic faux provider for tests, agent-loop events, session-tree
branching/compaction, and a steer-vs-follow-up input queue. Patterns
only; no third-party code copied.

## What it gives partner lanes

- **Append-only history.** A session is a tree of nodes the room owns.
  Appending under an older node branches/forks; no branch is ever
  rewritten, and every leaf is a head (`heads()`).
- **Compaction without deletion.** `compact(head, summary, keep_last)`
  adds a summary node covering a path prefix and replays the kept tail
  on the new branch. `context_for` on the compacted head starts at the
  summary; the original branch still reads in full for audit.
- **Steer vs follow-up.** Steers drain in order before the next
  provider call, ahead of earlier follow-ups. Exactly one follow-up is
  taken, only when the agent would otherwise stop.
- **Provider-agnostic receipt.** `receipt(head)` returns the path,
  node-kind counts, providers seen, all heads, and a SHA-256 over the
  canonical JSON of the path — proof of exactly which history a claim
  rests on, whichever provider produced the replies.
- **Faux provider.** `FauxProvider([...])` replies from a script,
  records every context it saw, and raises when the script runs out
  instead of inventing a reply or silently switching provider.

## Use

```python
from kevoroom.session_tree import (FauxProvider, InputQueue,
                                   SessionTree, run_session)

tree = SessionTree()
root = tree.append(None, "message", "plan the release", role="user")
queue = InputQueue()
queue.steer("shorter, please")
queue.follow_up("now write the notes")
result = run_session(tree, root.id,
                     FauxProvider(["short plan", "notes written"]),
                     queue)
result["events"]   # steer_applied, turn_start, message_appended, ...
result["receipt"]  # head, path, providers, sha256
```

Any real provider only needs `complete(context) -> str` plus a `name`;
the tree records the name on each assistant node and otherwise does
not care which provider answered.

## Boundaries (Version 1 vs later)

- Wired Dec 27, 2026 (functioning-honesty round): sessions persist
  per private room through dispatch (`session_create/list/get/append/
  compact/queue/run_faux/receipt` in `partner_runs.py`) with a
  Partner runs UI panel (start, append, steer/follow-up queue,
  scripted dry run, compaction, receipt). Nodes are frozen after
  construction; a kept reference cannot rewrite history.
- Honest boundary: no live provider is connected. Scripted replies
  run as a labelled dry run and exhaustion stops instead of
  inventing; real partner replies append as nodes. The receipt is
  tamper-evident against the stored SHA-256, not a signature.
  Device/live-provider behaviour is UNVERIFIED.

## Check

`python -m unittest tests.test_session_tree tests.test_partner_runs -v` — branching,
compaction, queue order, faux determinism/exhaustion, event order,
receipt stability/tamper-evidence, and invalid-import rejection.
