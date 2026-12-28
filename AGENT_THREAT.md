# Agent-threat guards

The biggest security threat is the connected agent itself: email,
calendar, docs/files, contacts/customer DB, website, browser,
messaging, payments/finance and code/repos in one agent means one
compromise — or one poisoned input — reaches everything. Four
changes, enforced in dispatch (`kevoroom/agent_guard.py`), not a
panel show:

1. **Restrict sensitive access.** Least-privilege scopes per agent,
   per connected tool, per action (`read/write/send/delete/spend/
   publish`). Default-deny: unknown agent/tool/action or no grant is
   refused before any handler runs, and the refusal is receipted.
   Only the owner grants or revokes; an agent granting itself scope
   is refused and receipted as an escalation attempt.
2. **Separate agent permissions.** Grants are per agent, never
   shared. The connected-tools risk map is computed from the actual
   grants: each surface, its sensitivity tier, who holds which
   action, and blast-radius paths (sensitive read → external
   send/publish/spend in one agent).
3. **Approval for financial/consequential actions.** `send`,
   `delete`, `publish` and `spend` need a persisted proposal
   approved by a human who is not the requester, bound to the exact
   payload hash, expiring in 15 minutes, consumed exactly once.
   Self-approval, replay and payload-swap are refused.
4. **Independent monitoring.** Grants, denials, approval decisions,
   fence/trifecta blocks and executions land in an append-only,
   hash-chained receipt log; verification detects tampering at the
   first broken receipt, and a separate anchor row makes tail
   truncation or wiping the receipts table fail verification.
   Wiping the whole database on the same device still can; that is
   the same-device limit below. The monitor cannot be disabled or cleared
   from inside the room — by an agent or the owner; the attempt is
   refused and receipted.

Plus:

- **Sensitive-data fence.** Secret-shaped (including base64/hex/
  percent-encoded/spaced disguises), private and financial payloads
  cannot go to an external destination without scope + approval.
  Receipts carry classification kinds and hashes, never values.
  The fence also runs inside main dispatch on external-capable room
  methods (`post`, `offline_enqueue`, `send_steer`,
  `portable_export`, `export`) for non-owner agents, and Factory
  decision attempts by non-owners are receipted in the monitor.
- **Lethal-trifecta checker.** Private data + untrusted content +
  external communication in one task forces approval (or strip a
  leg); any pair alone is allowed per scope. Enforced in the
  connected-tool gateway (legs derived there). In main room
  dispatch the untrusted-content leg is caller-declared, so the
  fence is the mechanical part there; omitting context cannot
  manufacture a leg. Legs are per call: splitting private read,
  untrusted read and external send across separate calls or agents
  is not tracked as one task — a named limit, not a solved case.

## Honest boundary

This room executes no email/calendar/payment itself.
`guard_tool_call` is the dispatch gateway a connected-tool adapter
must pass through; an executor wired in-process
(`agent_guard.register_executor`) runs only after scope + fence +
trifecta + approval all pass. With no executor wired the call parks
with a receipt and nothing leaves the room — it never fakes
success, an approval is not consumed by a parked call, and a
parked call that still needs approval says so instead of claiming
the guards passed. The owner is exempt from the room-dispatch
fence (the human acting); Factory decisions stay owner-only and
non-owner attempts are receipted. An
adapter that bypasses this gateway is outside the room's reach,
the same boundary as the edit gate. Live connected-tool behaviour
is UNVERIFIED until a real adapter is wired and exercised.

## Proof

`tests/test_agent_guard.py` — hostile, through dispatch: default-
deny, self-grant escalation, self-approval, replay, payload swap,
expired/denied approvals, disguised-secret and financial exfil,
trifecta all-legs blocked / pairs allowed, receipt tamper,
monitor-disable/clear, dispatch fence, Factory attempt.
