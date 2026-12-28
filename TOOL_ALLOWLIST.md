# Per-member tool allowlists + audit

The owner can pin a member to an exact set of room dispatch tools
(`tool_allowlist_set`). Enforcement is in the server dispatch path
(`kevoroom/server.py` + `kevoroom/tool_allowlist.py`): a pinned member's
non-allowlisted call is denied before it runs, and both allows and
denies are written to `tool_call_audit` (`tool_call_audit` reads it,
owner only). `guard_tool_call` gives the same guarantee to in-process
callers: on denial the wrapped function is never invoked (tested).

Honest limits:
- The owner is never pinned (named in the audit reason).
- Unpinned members keep today's role/capability checks; pinning is the
  owner's explicit act so nothing silently breaks.
- `whoami`/`heartbeat` stay callable while pinned (liveness).
- This gates room tools only; it cannot stop a partner using tools
  outside this room.
