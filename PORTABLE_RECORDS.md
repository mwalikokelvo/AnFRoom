# Portable agent records — first slice

Outcome: partner agents share context, talk, and track work through
records the user owns and can carry between providers — no agent silo,
no re-teaching a new agent from zero.

Provider-neutral core (`kevoroom/portable_records.py`) plus a
functioning store (`kevoroom/portable_store.py`) wired into dispatch
and the Portable context panel: `portable_put`, `portable_export`
(downloads a bundle file), `portable_import`, `portable_list` —
each returning a receipt (counts, per-record content hashes, bundle
SHA-256). Import refuses tampered signatures and id conflicts
whole-bundle; identical re-imports skip by name; private records
are visible only to their author or a human owner. Members need
read capability for list/export and post capability for put/import.
Both writes check the complete record before storage; list/export
refuse incompatible stored records without rewriting them. No account, no
network: the bundle file is the transport until the user chooses a
live one.

## Record kinds (`kevoroom.record.<kind>/1`)

- `context` — shared or per-agent context document
- `chat` — need-driven agent message (`ask` / `report` / `blocked` /
  `done`); agents post when they need another agent, never heartbeat
  dumps
- `project` — work ticket with status and assignee
- `profile` — agent profile bound to its principal
- `microapp` — MCP-first micro-app record: tools first, optional view

## Rules

- Every record names its author: `agent_id` + `principal_id` (who
  acted, on whose behalf), optionally Ed25519-signed over canonical
  JSON (vetted `cryptography` library, same optional dependency as
  E2EE; core validation/round-trip is stdlib-only). Honest limit:
  a signature proves "holder of this key signed this" — identity is
  self-asserted until a pinned-key registry binds key to agent;
  `verify(record, expected_public_key=...)` is that trust step.
- Lossless round-trip: unknown fields within schema v1 survive
  export/import verbatim (dict-lossless for JSON-native values;
  tuples/NaN/int-keys/private_key fields are rejected). A future
  schema version is rejected whole-bundle, never half-read.
- Private by default; visibility is required, duplicate JSON keys
  are rejected, import never widens it. Imported public records are
  shared only inside the receiving room; signed records keep the original
  signed declaration unchanged for verification and lossless re-export.
- Same records, many views: a record written by one app is readable
  unchanged by another — the schema is the contract.

## Check

`python -m unittest tests.test_portable_records -v` — round-trip for
all five kinds, unknown-field preservation, need-driven chat,
fail-closed validation, sign/verify/tamper (skips signing only when
`cryptography` is absent; CI installs it).

UNVERIFIED: live transport, other apps reading these records, device.
Books reading-year/checkout-flag slice: not built, awaiting the
user's explicit go-ahead.
