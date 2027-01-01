"""Per-member tool allowlists with audit (treg-style), actually enforced.

The owner may pin a member to an explicit set of dispatch tools. Once a
member is pinned, the server dispatch path checks every call: a tool
outside the set is denied *before* it runs and the denial is written to
``tool_call_audit``; allowed calls are audited too. Unpinned members keep
today's behaviour (role/capability checks in each method still apply) —
pinning is the owner's explicit act, so nothing silently breaks.

Honest limits: the owner is never pinned (owner bypass is named in the
audit reason). This gates room dispatch tools only; it cannot stop a
partner using tools outside this room. ``whoami``/``heartbeat`` stay
callable while pinned so a pinned member can still prove liveness.
"""
from __future__ import annotations

import re

from .core import _now

ALWAYS_ALLOWED = {"whoami", "heartbeat"}
_TOOL_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS member_tool_pins(
 agent_id TEXT PRIMARY KEY, pinned_by TEXT, created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS member_tool_allowlist(
 agent_id TEXT, tool TEXT, PRIMARY KEY(agent_id, tool));
CREATE TABLE IF NOT EXISTS tool_call_audit(
 id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id TEXT, tool TEXT,
 decision TEXT, reason TEXT, created INTEGER);
"""


def _ensure(room):
    # check_tool_call runs on every non-owner dispatch: once the tables
    # exist this must be a plain read -- executescript implicitly
    # commits any pending transaction on the shared connection.
    have = {r[0] for r in room.db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN"
        " ('member_tool_pins','member_tool_allowlist','tool_call_audit')")}
    if len(have) < 3:
        room.db.executescript(SCHEMA)
        room.db.commit()


def _audit(room, agent_id, tool, decision, reason):
    room.db.execute(
        "INSERT INTO tool_call_audit(agent_id,tool,decision,reason,created)"
        " VALUES(?,?,?,?,?)", (agent_id, tool, decision, reason[:200], _now()))
    room.db.commit()


def set_allowlist(room, actor, agent_id, tools):
    """Owner pins a member to exactly `tools` (empty list = pinned to none)."""
    room._require_owner(actor)
    target = room._agent(agent_id)
    if target["role"] == "owner":
        raise ValueError("the owner cannot be pinned")
    if not isinstance(tools, list) or len(tools) > 200:
        raise ValueError("tools must be a list of at most 200 tool names")
    cleaned = []
    for tool in tools:
        if not isinstance(tool, str) or not _TOOL_RE.match(tool):
            raise ValueError(f"bad tool name {tool!r}")
        if tool not in cleaned:
            cleaned.append(tool)
    _ensure(room)
    now = _now()
    room.db.execute(
        "INSERT INTO member_tool_pins(agent_id,pinned_by,created,updated)"
        " VALUES(?,?,?,?) ON CONFLICT(agent_id) DO UPDATE SET"
        " pinned_by=excluded.pinned_by, updated=excluded.updated",
        (agent_id, actor["id"], now, now))
    room.db.execute("DELETE FROM member_tool_allowlist WHERE agent_id=?",
                    (agent_id,))
    room.db.executemany(
        "INSERT INTO member_tool_allowlist(agent_id,tool) VALUES(?,?)",
        [(agent_id, t) for t in cleaned])
    room.db.commit()
    room._audit(actor["id"], "tool_allowlist_set",
                f"{target['name']}: {len(cleaned)} tools")
    return {"agent_id": agent_id, "name": target["name"], "pinned": True,
            "tools": sorted(cleaned),
            "always_allowed": sorted(ALWAYS_ALLOWED)}


def clear_allowlist(room, actor, agent_id):
    room._require_owner(actor)
    target = room._agent(agent_id)
    _ensure(room)
    room.db.execute("DELETE FROM member_tool_pins WHERE agent_id=?", (agent_id,))
    room.db.execute("DELETE FROM member_tool_allowlist WHERE agent_id=?",
                    (agent_id,))
    room.db.commit()
    room._audit(actor["id"], "tool_allowlist_cleared", target["name"])
    return {"agent_id": agent_id, "name": target["name"], "pinned": False,
            "tools": []}


def list_allowlists(room, actor):
    room._require_owner(actor)
    _ensure(room)
    out = []
    for pin in room.db.execute(
            "SELECT p.agent_id, a.name, p.updated FROM member_tool_pins p"
            " JOIN agents a ON a.id=p.agent_id ORDER BY a.name"):
        tools = [r[0] for r in room.db.execute(
            "SELECT tool FROM member_tool_allowlist WHERE agent_id=?"
            " ORDER BY tool", (pin["agent_id"],))]
        out.append({"agent_id": pin["agent_id"], "name": pin["name"],
                    "pinned": True, "tools": tools, "updated": pin["updated"]})
    return out


def check_tool_call(room, actor, tool):
    """Enforce + audit one call. Returns receipt or raises PermissionError."""
    if not isinstance(tool, str) or not _TOOL_RE.match(tool):
        raise ValueError("bad tool name")
    agent = room._agent(actor["id"])
    _ensure(room)
    if agent["revoked"]:
        _audit(room, agent["id"], tool, "deny", "agent revoked")
        raise PermissionError("agent revoked")
    if agent["role"] == "owner":
        _audit(room, agent["id"], tool, "allow", "owner (never pinned)")
        return {"allowed": True, "tool": tool, "reason": "owner (never pinned)"}
    pinned = room.db.execute(
        "SELECT 1 FROM member_tool_pins WHERE agent_id=?",
        (agent["id"],)).fetchone()
    if not pinned:
        return {"allowed": True, "tool": tool,
                "reason": "not pinned; role checks still apply"}
    if tool in ALWAYS_ALLOWED:
        _audit(room, agent["id"], tool, "allow", "liveness tool while pinned")
        return {"allowed": True, "tool": tool,
                "reason": "liveness tool while pinned"}
    allowed = room.db.execute(
        "SELECT 1 FROM member_tool_allowlist WHERE agent_id=? AND tool=?",
        (agent["id"], tool)).fetchone()
    if allowed:
        _audit(room, agent["id"], tool, "allow", "on member allowlist")
        return {"allowed": True, "tool": tool, "reason": "on member allowlist"}
    _audit(room, agent["id"], tool, "deny", "not on member allowlist")
    raise PermissionError(
        f"tool {tool!r} is not on this member's allowlist; call blocked and audited")


def guard_tool_call(room, actor, tool, fn):
    """Run fn only if the call is allowed; a denial never invokes fn."""
    check_tool_call(room, actor, tool)
    return fn()


def audit_trail(room, actor, agent_id=None, limit=100):
    room._require_owner(actor)
    _ensure(room)
    limit = max(1, min(int(limit), 500))
    if agent_id:
        rows = room.db.execute(
            "SELECT * FROM tool_call_audit WHERE agent_id=?"
            " ORDER BY id DESC LIMIT ?", (agent_id, limit))
    else:
        rows = room.db.execute(
            "SELECT * FROM tool_call_audit ORDER BY id DESC LIMIT ?", (limit,))
    return [dict(r) for r in rows]
