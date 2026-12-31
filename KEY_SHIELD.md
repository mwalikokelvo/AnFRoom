# Key Shield

Move an API key without the agent ever seeing it. The owner
registers a secret once, bound to one exact host[:port] and one
header; everyone after that holds only `{{secret:name}}`.

## How it works
- `key_shield_register` (owner only): name, exact host[:port],
  header, secret, TTL seconds (default 900 = 15 min, 10..3600).
  No silent overwrite of an active name.
- `key_shield_list` (owner only): placeholders, hosts, headers,
  countdowns, use counts. Never values.
- `key_shield_send` (owner, or an agent the owner granted this
  shield to at registration — scoped by name+host+header+scheme,
  optional use cap): broker substitutes the secret
  into the approved header only, for the exact approved
  scheme+host:port (https, or loopback-http only when registered
  as http). Placeholder (or the secret itself)
  in URL, body or any other header is refused; one placeholder per
  request; redirects are returned, never followed with the secret
  header; replies are redacted (exact, URL-encoded, base64,
  hex and JSON-escape forms) before returning; Accept-Encoding
  is refused so echoes stay redactable.
- `key_shield_forget` (owner only): deletes now, with a receipt.
- `key_shield_audit` (owner only): register/use/refusal/expire/
  forget log + delete receipts (name, host, times, uses — never
  values).

A timer deletes each shield at its TTL even if nobody touches the
vault, and expiry is also checked on every operation, so a shield
cannot be used at or after its expiry instant. A request already
on the wire when the TTL passes or the owner forgets cannot be
unsent; it is not counted as a use, and the delete receipt marks
`in_flight_at_delete`. Emergency stop (global pause) stops
register/send; forget still works. Approved-hostname DNS is not
pinned: a rebinding resolver could point an approved name at
another address — the owner-approved name is the boundary.

## Factory
Factory jobs may reference `{{secret:name}}` placeholders in
submit/evidence text. Secret-shaped values are refused by a shape
check reusing the security desk patterns. Shape check only — not
proof a field is clean; an unrecognised key format can slip past.

## Honest limits
Memory-only on this machine: secrets are never written to the
database, disk or logs, clear on restart, and expire on TTL. Not a
vault against local malware or anyone who can read this process's
memory. OS-keychain storage with self-deleting entries is the
desktop app's side; this room does not fake it. The panel demo
uses a fake key, client-side only, and registers nothing.
