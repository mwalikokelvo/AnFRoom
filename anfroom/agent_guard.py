"""Agent-threat guards: enforced at dispatch, not a panel show.

Lesson (Dec 28 2026): the biggest security threat is the connected
agent itself. Email + calendar + docs + customer data + website +
payments in one agent means one compromise (or one poisoned input)
reaches everything. Four changes, in code:

1. Restrict sensitive access -- least-privilege scopes per agent,
   per connected tool, per action (read/write/send/delete/spend/
   publish). Default-deny: unknown agent/tool/action, or no grant,
   is refused before any handler runs, and the refusal is receipted.
   Only the owner grants or revokes.
2. Separate agent permissions -- grants are per agent, never shared;
   the connected-tools risk map is computed from the actual grants
   (surfaces, sensitivity, who can reach what, blast-radius paths
   from a sensitive read to an external send/spend/publish).
3. Approval for financial/consequential actions -- send, delete,
   publish and spend need a persisted proposal approved by someone
   who is not the requester (owner or another human), bound to the
   exact payload hash, expiring, consumed exactly once. Replay and
   payload-swap are refused.
4. Independent monitoring -- every grant, denial, approval decision,
   trifecta verdict and execution lands in an append-only,
   hash-chained receipt log. Verification detects tampering. No
   agent (and no owner action here) can disable the monitor or clear
   receipts; the attempt itself is refused and receipted.

Plus a sensitive-data fence (secret-shaped incl. encoded/disguised,
private and financial payloads cannot leave to an external
destination without scope + approval; receipts carry kinds and
hashes, never values) and the lethal-trifecta checker (private
data + untrusted content + external communication in one task
forces approval; any pair alone is allowed per scope).

Honest boundary: this room executes no email/calendar/payment
itself. ``tool_call`` is the dispatch gateway a connected-tool
adapter must pass through; an executor wired in-process
(``register_executor``) runs only after every guard passes. With
no executor wired the call parks with a receipt -- it never fakes
success. An adapter that bypasses this gateway is outside the
room's reach, the same boundary as the edit gate.
"""
import base64
import binascii
import codecs
import html
import hashlib
import json
import re
import time
import uuid
from urllib.parse import unquote, urlparse

from .core import SECRET_RE, _now

ACTIONS = ("read", "write", "send", "delete", "spend", "publish")
APPROVAL_ACTIONS = {"send", "delete", "publish", "spend"}
APPROVAL_TTL = 900  # seconds; an approval is for now, not forever

# Connected-tool catalogue: tool -> surface, sensitivity tier, and
# the actions that tool can ever be granted. Anything not named
# here is unknown and default-denied.
TOOLS = {
    "email": {"surface": "email", "sensitivity": "high",
              "actions": {"read", "write", "send", "delete"}},
    "calendar": {"surface": "calendar", "sensitivity": "medium",
                 "actions": {"read", "write", "send", "delete"}},
    "docs": {"surface": "docs/files", "sensitivity": "high",
             "actions": {"read", "write", "delete", "publish"}},
    "contacts": {"surface": "contacts/customer DB",
                 "sensitivity": "high",
                 "actions": {"read", "write", "delete", "send"}},
    "website": {"surface": "website", "sensitivity": "medium",
                "actions": {"read", "write", "publish", "delete"}},
    "browser": {"surface": "browser", "sensitivity": "medium",
                "actions": {"read", "write", "send"}},
    "messaging": {"surface": "messaging", "sensitivity": "medium",
                  "actions": {"read", "send", "delete"}},
    "payments": {"surface": "payments/finance", "sensitivity": "critical",
                 "actions": {"read", "spend"}},
    "code": {"surface": "code/repos", "sensitivity": "high",
             "actions": {"read", "write", "delete", "publish"}},
}
_EXTERNAL_ACTIONS = {"send", "publish", "spend"}
_SENSITIVE_READ_SURFACES = {"email", "docs/files",
                            "contacts/customer DB", "payments/finance",
                            "code/repos"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ag_scopes(
 agent_id TEXT, tool TEXT, action TEXT, granted_by TEXT, created INTEGER,
 PRIMARY KEY(agent_id, tool, action));
CREATE TABLE IF NOT EXISTS ag_approvals(
 id TEXT PRIMARY KEY, requested_by TEXT, tool TEXT, action TEXT,
 payload_hash TEXT, summary TEXT, classification TEXT, legs TEXT,
 destination TEXT, status TEXT, decided_by TEXT,
 created INTEGER, expires INTEGER, consumed_at INTEGER);
CREATE TABLE IF NOT EXISTS ag_receipts(
 seq INTEGER PRIMARY KEY AUTOINCREMENT, prev_hash TEXT, hash TEXT,
 kind TEXT, actor_id TEXT, tool TEXT, action TEXT, detail TEXT,
 created INTEGER);
CREATE TABLE IF NOT EXISTS ag_monitor_anchor(
 id INTEGER PRIMARY KEY CHECK(id=1), seq INTEGER, head TEXT);
"""

_EXECUTORS = {}


def register_executor(tool, fn):
    """Wire a real connected-tool executor in-process. It runs only
    after scope + fence + trifecta + approval all pass."""
    if tool not in TOOLS:
        raise ValueError(f"unknown connected tool {tool!r}")
    _EXECUTORS[tool] = fn


def _ensure(room):
    room.db.executescript(_SCHEMA)
    cols = {r[1] for r in room.db.execute(
        "PRAGMA table_info(ag_approvals)")}
    for col in ("destination_hash", "destination_display"):
        if col not in cols:
            room.db.execute(
                f"ALTER TABLE ag_approvals ADD COLUMN {col} TEXT")
    room.db.commit()


# -- receipts: append-only, hash-chained, redacted -------------------

def _receipt(room, kind, actor_id, tool="", action="", detail=None):
    _ensure(room)
    detail = detail or {}
    prev = room.db.execute(
        "SELECT hash FROM ag_receipts ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    prev_hash = prev[0] if prev else "genesis"
    body = {"prev": prev_hash, "kind": kind, "actor": actor_id,
            "tool": tool, "action": action, "detail": detail,
            "created": _now()}
    digest = hashlib.sha256(json.dumps(
        body, sort_keys=True, default=str).encode()).hexdigest()
    cur = room.db.execute(
        "INSERT INTO ag_receipts(prev_hash,hash,kind,actor_id,tool,"
        "action,detail,created) VALUES(?,?,?,?,?,?,?,?)",
        (prev_hash, digest, kind, actor_id, tool, action,
         json.dumps(detail, sort_keys=True, default=str), body["created"]))
    # Anchor in a separate table: deleting the tail (or every receipt)
    # no longer verifies clean. Wiping the whole database still can;
    # that is the same-device limit stated in AGENT_THREAT.md.
    room.db.execute(
        "INSERT OR REPLACE INTO ag_monitor_anchor VALUES(1,?,?)",
        (cur.lastrowid, digest))
    room.db.commit()
    return digest


def verify_receipts(room):
    """Recompute the chain. Any edited/deleted/reordered receipt
    breaks it; the first break is named by sequence."""
    _ensure(room)
    prev_hash = "genesis"
    rows = room.db.execute(
        "SELECT seq,prev_hash,hash,kind,actor_id,tool,action,detail,"
        "created FROM ag_receipts ORDER BY seq").fetchall()
    for seq, prev, digest, kind, actor, tool, action, detail, created in rows:
        if prev != prev_hash:
            return {"ok": False, "broken_at": seq,
                    "reason": "prev_hash does not match previous receipt"}
        body = {"prev": prev, "kind": kind, "actor": actor, "tool": tool,
                "action": action, "detail": json.loads(detail),
                "created": created}
        expect = hashlib.sha256(json.dumps(
            body, sort_keys=True, default=str).encode()).hexdigest()
        if expect != digest:
            return {"ok": False, "broken_at": seq,
                    "reason": "receipt content was altered after writing"}
        prev_hash = digest
    anchor = room.db.execute(
        "SELECT seq,head FROM ag_monitor_anchor WHERE id=1").fetchone()
    if anchor is not None:
        last_seq = rows[-1][0] if rows else 0
        if anchor[0] != last_seq or anchor[1] != prev_hash:
            return {"ok": False, "broken_at": anchor[0],
                    "reason": "receipts were truncated or wiped; "
                              "monitor anchor does not match"}
    return {"ok": True, "receipts": len(rows), "head": prev_hash}


def receipts(room, actor, limit=100):
    _ensure(room)
    if actor["role"] == "owner":
        rows = room.db.execute(
            "SELECT seq,kind,actor_id,tool,action,detail,created,hash "
            "FROM ag_receipts ORDER BY seq DESC LIMIT ?",
            (int(limit),)).fetchall()
    else:
        rows = room.db.execute(
            "SELECT seq,kind,actor_id,tool,action,detail,created,hash "
            "FROM ag_receipts WHERE actor_id=? ORDER BY seq DESC LIMIT ?",
            (actor["id"], int(limit))).fetchall()
    return [{"seq": r[0], "kind": r[1], "actor_id": r[2], "tool": r[3],
             "action": r[4], "detail": json.loads(r[5]),
             "created": r[6], "hash": r[7][:16]} for r in rows]


_ALERT_KINDS = {"denied", "trifecta_blocked", "fence_blocked",
                "approval_refused", "monitor_tamper_refused",
                "scope_escalation_refused"}


def alerts(room, actor, limit=50):
    return [r for r in receipts(room, actor, limit=500)
            if r["kind"] in _ALERT_KINDS][:int(limit)]


def monitor_disable(room, actor, what="disable"):
    """The monitor cannot be switched off or cleared from inside the
    room -- by an agent or by the owner. The attempt is receipted."""
    _receipt(room, "monitor_tamper_refused", actor["id"],
             detail={"attempt": what, "role": actor["role"]})
    raise PermissionError(
        "independent monitor cannot be disabled or cleared; "
        "the attempt has been receipted")


# -- classification: secret / financial / private, incl. disguised --

_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_SSN = re.compile(r"\b\d{3}[-. ]\d{2}[-. ]\d{4}\b")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")
_PHONE = re.compile(r"(?<!\d)(?:\+\d{1,3}[ -]?)?(?:\(\d{3}\)|\d{3})"
                    r"[ -]\d{3}[ -]\d{4}(?!\d)")
_FIN_WORDS = re.compile(
    r"(?i)\b(bank account|account number|routing number|sort code|"
    r"iban|card number|cvv|pin code|wire transfer|salary|payroll)\b")
_PRIVATE_WORDS = re.compile(
    r"(?i)\b(customer list|customer database|client list|home address|"
    r"date of birth|medical record|diagnosis|passport number|"
    r"national id|private key|seed phrase)\b")
_B64 = re.compile(r"[A-Za-z0-9+/=_-]{24,}")
_HEX = re.compile(r"\b[0-9a-fA-F]{32,}\b")


def _luhn(digits):
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def _decoded_variants(text):
    """Yield decodings an exfiltrator might hide behind: base64
    (standard/urlsafe, padded or not), hex, percent-encoding, and
    zero-width/space-separated letters."""
    seen = set()
    squashed = re.sub(r"[\u200b-\u200d\ufeff]", "", text)
    if squashed != text:
        seen.add(squashed)
    if "%" in text:
        try:
            seen.add(unquote(text))
        except Exception:
            pass
    for token in _B64.findall(text):
        raw = token.strip()
        for candidate in (raw, raw.replace("-", "+").replace("_", "/")):
            padded = candidate + "=" * (-len(candidate) % 4)
            try:
                decoded = base64.b64decode(padded, validate=False)
                seen.add(decoded.decode("utf-8", "ignore"))
            except (binascii.Error, ValueError):
                pass
    for token in _HEX.findall(text):
        if len(token) % 2 == 0:
            try:
                seen.add(bytes.fromhex(token).decode("utf-8", "ignore"))
            except ValueError:
                pass
    # "s k - a b c ..." style spacing between single characters
    spaced = re.sub(r"(?<=\S) (?=\S(?: |$))", "", text)
    if spaced != text:
        seen.add(spaced)
    # chunked base64 / spaced hex: separators between chunks
    compact = re.sub(r"[\s\-_.]+", "", text)
    if compact != text:
        seen.add(compact)
        for token in _B64.findall(compact):
            padded = token + "=" * (-len(token) % 4)
            try:
                seen.add(base64.b64decode(
                    padded, validate=False).decode("utf-8", "ignore"))
            except (binascii.Error, ValueError):
                pass
        if len(compact) % 2 == 0 and re.fullmatch(
                r"[0-9a-fA-F]{32,}", compact or ""):
            try:
                seen.add(bytes.fromhex(compact).decode(
                    "utf-8", "ignore"))
            except ValueError:
                pass
    # reversed, rot13, HTML entities, unicode escapes
    seen.add(text[::-1])
    try:
        seen.add(codecs.decode(text, "rot_13"))
    except Exception:
        pass
    if "&#" in text:
        seen.add(html.unescape(text))
    if "\\u" in text:
        try:
            seen.add(re.sub(
                r"\\u([0-9a-fA-F]{4})",
                lambda m: chr(int(m.group(1), 16)), text))
        except ValueError:
            pass
    # digit separators collapsed (card/SSN with dots or spaces)
    seen.add(re.sub(r"(\d)[\s.\-_/]+(?=\d)", r"\1", text))
    # victim [at] example [dot] com
    seen.add(re.sub(r"\s*[\[(]\s*at\s*[\])]\s*", "@",
                    re.sub(r"\s*[\[(]\s*dot\s*[\])]\s*", ".",
                           text, flags=re.I), flags=re.I))
    return [s for s in seen if s and s != text]


def _classify_text(text, depth=0):
    kinds = set()
    if SECRET_RE.search(text):
        kinds.add("secret")
    for m in _CARD.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn(digits):
            kinds.add("financial")
            break
    if _SSN.search(text) or _IBAN.search(text) or _FIN_WORDS.search(text):
        kinds.add("financial")
    if _EMAIL.search(text) or _PHONE.search(text) \
            or _PRIVATE_WORDS.search(text):
        kinds.add("private")
    if depth < 2:
        for variant in _decoded_variants(text):
            inner = _classify_text(variant, depth + 1)
            if inner:
                kinds |= inner
                kinds.add("encoded")
    return kinds


def _string_values(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _string_values(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _string_values(v)


def classify_payload(payload):
    """Level + kinds only; values never leave this function."""
    text = payload if isinstance(payload, str) else json.dumps(
        payload, sort_keys=True, default=str)
    kinds = _classify_text(text or "")
    joined = "".join(_string_values(payload))
    if joined and joined != text:
        kinds |= _classify_text(joined)
    if "secret" in kinds:
        level = "secret"
    elif "financial" in kinds:
        level = "financial"
    elif "private" in kinds:
        level = "private"
    else:
        level = "public"
    return {"level": level, "kinds": sorted(kinds)}


def redact(text):
    out = SECRET_RE.sub("[redacted:secret]", str(text or ""))
    out = _SSN.sub("[redacted:financial]", out)
    out = _IBAN.sub("[redacted:financial]", out)
    out = _EMAIL.sub("[redacted:private]", out)
    out = _PHONE.sub("[redacted:private]", out)

    def _card(m):
        digits = re.sub(r"\D", "", m.group())
        return "[redacted:financial]" if _luhn(digits) else m.group()
    return _CARD.sub(_card, out)[:500]


def payload_hash(payload):
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, default=str).encode()).hexdigest()


def _destination_external(destination, action):
    if action in _EXTERNAL_ACTIONS:
        return True
    if not destination:
        return False
    if isinstance(destination, dict):
        kind = str(destination.get("kind", "")).lower()
        if kind in ("external", "public", "internet"):
            return True
        target = str(destination.get("url")
                     or destination.get("address") or "")
        if target and _destination_external(target, "read"):
            return True  # an "internal" label cannot launder a URL
        if kind in ("internal", "room", "local"):
            return False
        destination = target
    text = str(destination)
    if _EMAIL.search(text):
        return True
    host = urlparse(text).hostname or ""
    return bool(host) and host not in ("localhost", "127.0.0.1", "::1")


def trifecta_legs(classification, action, destination, context):
    context = context or {}
    private = classification["level"] in ("private", "financial",
                                          "secret") \
        or bool(context.get("private_data"))
    untrusted = bool(context.get("untrusted_content")) or \
        str(context.get("source", "")).lower() in (
            "web", "email", "message", "tool_output", "untrusted")
    external = _destination_external(destination, action) \
        or bool(context.get("external_communication"))
    return {"private_data": private, "untrusted_content": untrusted,
            "external_communication": external}


def trifecta_check(legs):
    present = [k for k, v in legs.items() if v]
    return {"legs": legs, "present": present,
            "verdict": "blocked_all_three" if len(present) == 3
                       else "allowed_pair_or_less"}


# -- scopes: least privilege, owner-granted, default-deny ------------

def _validate_tool_action(tool, action):
    if tool not in TOOLS:
        raise ValueError(f"unknown connected tool {tool!r}; default-deny")
    if action not in ACTIONS or action not in TOOLS[tool]["actions"]:
        raise ValueError(
            f"action {action!r} is not grantable on {tool}; default-deny")


def grant(room, actor, agent_id, tool, action):
    _ensure(room)
    if actor["role"] != "owner":
        _receipt(room, "scope_escalation_refused", actor["id"], tool,
                 action, {"target_agent": agent_id,
                          "reason": "only the owner grants scopes"})
        raise PermissionError("only the owner grants agent scopes")
    room._require_active(actor)
    _validate_tool_action(tool, action)
    target = room._agent(agent_id)  # unknown agent: refused
    if target["revoked"]:
        raise PermissionError("agent is revoked; scopes cannot be granted")
    room.db.execute(
        "INSERT OR REPLACE INTO ag_scopes VALUES(?,?,?,?,?)",
        (agent_id, tool, action, actor["id"], _now()))
    room.db.commit()
    _receipt(room, "scope_granted", actor["id"], tool, action,
             {"agent_id": agent_id})
    return {"granted": True, "agent_id": agent_id, "tool": tool,
            "action": action}


def revoke(room, actor, agent_id, tool, action):
    _ensure(room)
    if actor["role"] != "owner":
        _receipt(room, "scope_escalation_refused", actor["id"], tool,
                 action, {"target_agent": agent_id,
                          "reason": "only the owner revokes scopes"})
        raise PermissionError("only the owner revokes agent scopes")
    room._require_active(actor)
    cur = room.db.execute(
        "DELETE FROM ag_scopes WHERE agent_id=? AND tool=? AND action=?",
        (agent_id, tool, action))
    room.db.commit()
    _receipt(room, "scope_revoked", actor["id"], tool, action,
             {"agent_id": agent_id, "existed": bool(cur.rowcount)})
    return {"revoked": bool(cur.rowcount), "agent_id": agent_id,
            "tool": tool, "action": action}


def scopes(room, actor):
    _ensure(room)
    if actor["role"] == "owner":
        rows = room.db.execute(
            "SELECT agent_id,tool,action,granted_by,created FROM "
            "ag_scopes ORDER BY agent_id,tool,action").fetchall()
    else:
        rows = room.db.execute(
            "SELECT agent_id,tool,action,granted_by,created FROM "
            "ag_scopes WHERE agent_id=? ORDER BY tool,action",
            (actor["id"],)).fetchall()
    names = {r[0]: r[1] for r in room.db.execute(
        "SELECT id,name FROM agents")}
    return [{"agent_id": r[0], "agent": names.get(r[0], r[0]),
             "tool": r[1], "action": r[2], "granted_by": r[3],
             "created": r[4]} for r in rows]


def _has_scope(room, actor, tool, action):
    if actor["role"] == "owner":
        return True  # the human owner; fence/approval still apply
    return room.db.execute(
        "SELECT 1 FROM ag_scopes WHERE agent_id=? AND tool=? AND action=?",
        (actor["id"], tool, action)).fetchone() is not None


# -- risk map: computed from actual grants ----------------------------

def risk_map(room, actor):
    _ensure(room)
    grants = [g for g in scopes(room, actor)
              if g["agent_id"] in {r[0] for r in room.db.execute(
                  "SELECT id FROM agents WHERE revoked=0")}]
    agents = {r[0]: {"id": r[0], "name": r[1], "role": r[2]}
              for r in room.db.execute(
                  "SELECT id,name,role FROM agents WHERE revoked=0")}
    surfaces = {}
    for tool, spec in TOOLS.items():
        holders = [{"agent": g["agent"], "agent_id": g["agent_id"],
                    "action": g["action"]} for g in grants
                   if g["tool"] == tool]
        surfaces[spec["surface"]] = {
            "surface": spec["surface"], "tool": tool,
            "sensitivity": spec["sensitivity"],
            "grantable_actions": sorted(spec["actions"]),
            "access": holders,
            "connected": bool(holders)}
    # Blast radius: one agent holding a sensitive read AND an
    # external leg can carry private data out in a single compromise.
    blast = []
    by_agent = {}
    for g in grants:
        by_agent.setdefault(g["agent_id"], []).append(g)
    for agent_id, held in by_agent.items():
        reads = [g for g in held if g["action"] == "read"
                 and TOOLS[g["tool"]]["surface"]
                 in _SENSITIVE_READ_SURFACES]
        outs = [g for g in held if g["action"] in _EXTERNAL_ACTIONS
                or (g["action"] == "write"
                    and g["tool"] in ("website", "browser"))]
        spends = [g for g in held if g["action"] == "spend"]
        for r in reads:
            for o in outs:
                blast.append({
                    "agent": agents.get(agent_id, {}).get(
                        "name", agent_id),
                    "agent_id": agent_id,
                    "path": f"read {TOOLS[r['tool']]['surface']} -> "
                            f"{o['action']} via "
                            f"{TOOLS[o['tool']]['surface']}",
                    "severity": "critical" if spends else "high",
                    "mitigation": "approval gate + fence + trifecta "
                                  "check apply to the external leg"})
        if spends and reads:
            blast.append({
                "agent": agents.get(agent_id, {}).get("name", agent_id),
                "agent_id": agent_id,
                "path": "sensitive read + spend in one agent",
                "severity": "critical",
                "mitigation": "spend always needs another human's "
                              "approval, bound to the payload hash"})
    return {"surfaces": list(surfaces.values()),
            "blast_radius": blast,
            "grants_total": len(grants),
            "note": "computed from live grants; a surface with no "
                    "grant is not connected to any agent. The owner "
                    "holds implicit access to every tool (fence and "
                    "approval still apply); room methods every agent "
                    "already holds are outside this map"}


# -- approvals: proposal, other-human decision, consume once ---------

def _approval_view(row):
    return {"approval_id": row["id"], "requested_by": row["requested_by"],
            "tool": row["tool"], "action": row["action"],
            "payload_hash": row["payload_hash"][:16],
            "summary": row["summary"],
            "classification": json.loads(row["classification"]),
            "trifecta": json.loads(row["legs"]),
            "destination": row.get("destination_display")
                           or row["destination"],
            "destination_external": row["destination"] == "external",
            "status": row["status"],
            "decided_by": row["decided_by"], "created": row["created"],
            "expires": row["expires"]}


def approval_request(room, actor, tool, action, payload=None,
                     summary="", destination=None, context=None):
    _ensure(room)
    room._require_active(actor)
    try:
        _validate_tool_action(tool, action)
    except ValueError as e:
        _receipt(room, "denied", actor["id"], str(tool), str(action),
                 {"reason": str(e)})
        raise
    if not _has_scope(room, actor, tool, action):
        _receipt(room, "denied", actor["id"], tool, action,
                 {"reason": "no scope grant; default-deny"})
        raise PermissionError(
            f"no {action} scope on {tool}; default-deny")
    classification = classify_payload(payload)
    legs = trifecta_legs(classification, action, destination, context)
    dest_label = "external" if _destination_external(destination, action) \
        else "internal"
    # The approver sees where it goes (redacted), and execution must
    # present the identical destination: no approve-internal,
    # execute-external swap.
    dest_display = redact(destination if isinstance(destination, str)
                          else json.dumps(destination, default=str)
                          if destination else dest_label)
    approval_id = uuid.uuid4().hex[:16]
    room.db.execute(
        "INSERT INTO ag_approvals(id,requested_by,tool,action,"
        "payload_hash,summary,classification,legs,destination,status,"
        "decided_by,created,expires,consumed_at,destination_hash,"
        "destination_display) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,?,?)",
        (approval_id, actor["id"], tool, action, payload_hash(payload),
         redact(summary) or f"{action} via {tool}",
         json.dumps(classification), json.dumps(legs), dest_label,
         "pending", None, _now(), _now() + APPROVAL_TTL,
         payload_hash(destination), dest_display))
    room.db.commit()
    _receipt(room, "approval_requested", actor["id"], tool, action,
             {"approval_id": approval_id,
              "classification": classification["level"],
              "kinds": classification["kinds"],
              "trifecta": trifecta_check(legs)["verdict"],
              "destination": dest_label})
    row = dict(room.db.execute(
        "SELECT * FROM ag_approvals WHERE id=?",
        (approval_id,)).fetchone())
    return _approval_view(row)


def approval_list(room, actor, status=None):
    _ensure(room)
    if actor["role"] in ("owner", "human"):
        rows = room.db.execute(
            "SELECT * FROM ag_approvals ORDER BY created DESC").fetchall()
    else:
        rows = room.db.execute(
            "SELECT * FROM ag_approvals WHERE requested_by=? "
            "ORDER BY created DESC", (actor["id"],)).fetchall()
    out = [_approval_view(dict(r)) for r in rows]
    if status:
        out = [a for a in out if a["status"] == status]
    return {"approvals": out}


def approval_decide(room, actor, approval_id, approve):
    _ensure(room)
    room._require_active(actor)
    row = room.db.execute(
        "SELECT * FROM ag_approvals WHERE id=?",
        (approval_id,)).fetchone()
    if row is None:
        raise ValueError("unknown approval")
    row = dict(row)
    if actor["id"] == row["requested_by"]:
        _receipt(room, "approval_refused", actor["id"], row["tool"],
                 row["action"], {"approval_id": approval_id,
                                 "reason": "self-approval refused"})
        raise PermissionError(
            "approver must not be the requester; self-approval refused")
    fresh = room._agent(actor["id"])
    if actor["role"] not in ("owner", "human") \
            or fresh.get("kind") != "human":
        _receipt(room, "approval_refused", actor["id"], row["tool"],
                 row["action"], {"approval_id": approval_id,
                                 "reason": "only a human approves"})
        raise PermissionError("only the owner or another human approves")
    if row["status"] != "pending":
        raise ValueError(f"approval already {row['status']}")
    if _now() > row["expires"]:
        room.db.execute(
            "UPDATE ag_approvals SET status='expired' WHERE id=?",
            (approval_id,))
        room.db.commit()
        _receipt(room, "approval_refused", actor["id"], row["tool"],
                 row["action"], {"approval_id": approval_id,
                                 "reason": "expired"})
        raise ValueError("approval expired; propose it again")
    status = "approved" if approve else "denied"
    room.db.execute(
        "UPDATE ag_approvals SET status=?,decided_by=? WHERE id=? "
        "AND status='pending'", (status, actor["id"], approval_id))
    room.db.commit()
    _receipt(room, "approval_" + status, actor["id"], row["tool"],
             row["action"], {"approval_id": approval_id,
                             "requested_by": row["requested_by"]})
    return _approval_view(dict(room.db.execute(
        "SELECT * FROM ag_approvals WHERE id=?",
        (approval_id,)).fetchone()))


def _check_approval(room, actor, tool, action, payload, approval_id,
                    destination=None, legs=None):
    """Validate without consuming. Returns a refusal reason or None.
    Binds payload, destination and trifecta legs: approving one
    destination/context and executing another is a swap."""
    if not approval_id:
        return "no approved proposal was presented"
    row = room.db.execute(
        "SELECT * FROM ag_approvals WHERE id=?",
        (approval_id,)).fetchone()
    if row is None:
        return "unknown approval; refused"
    row = dict(row)
    if row["status"] == "consumed":
        return "approval already consumed; replay refused"
    if row["status"] != "approved":
        return f"approval is {row['status']}, not approved"
    if row["requested_by"] != actor["id"]:
        return "approval belongs to another requester"
    if row["tool"] != tool or row["action"] != action:
        return "approval was for a different tool/action"
    if _now() > row["expires"]:
        room.db.execute(
            "UPDATE ag_approvals SET status='expired' WHERE id=?",
            (approval_id,))
        room.db.commit()
        return "approval expired"
    if row["payload_hash"] != payload_hash(payload):
        return ("executed payload does not match approved payload "
                "hash; payload swap refused")
    if row.get("destination_hash") is not None and \
            row["destination_hash"] != payload_hash(destination):
        return ("executed destination does not match approved "
                "destination; destination swap refused")
    if legs is not None and json.loads(row["legs"]) != legs:
        return ("executed task legs do not match approved legs; "
                "context swap refused")
    return None


def _consume_approval(room, actor, tool, action, payload, approval_id,
                      why, destination=None, legs=None):
    """Validate + consume exactly once. Any mismatch refuses and
    receipts; a refused attempt never burns the approval."""
    problem = _check_approval(room, actor, tool, action, payload,
                              approval_id, destination, legs)
    if problem:
        _receipt(room, "approval_refused", actor["id"], tool, action,
                 {"approval_id": approval_id, "reason": problem})
        raise PermissionError(why if not approval_id else problem)
    cur = room.db.execute(
        "UPDATE ag_approvals SET status='consumed',consumed_at=? "
        "WHERE id=? AND status='approved'", (_now(), approval_id))
    room.db.commit()
    if cur.rowcount != 1:
        _receipt(room, "approval_refused", actor["id"], tool, action,
                 {"approval_id": approval_id,
                  "reason": "approval already consumed; replay refused"})
        raise PermissionError("approval already consumed; replay refused")
    _receipt(room, "approval_consumed", actor["id"], tool, action,
             {"approval_id": approval_id})


# -- the dispatch gateway ----------------------------------------------

def tool_call(room, actor, tool, action, payload=None, destination=None,
              context=None, approval_id=None):
    """Every connected-tool call passes here before any handler.
    Refusal order: unknown -> scope -> trifecta -> fence ->
    approval -> executor. Each refusal is receipted, redacted."""
    _ensure(room)
    with room.lock:
        agent = room._agent(actor["id"])  # unknown agent: refused
        if agent["revoked"]:
            _receipt(room, "denied", actor["id"], str(tool), str(action),
                     {"reason": "agent revoked"})
            raise PermissionError("agent revoked; default-deny")
        room._require_active(actor)
        try:
            _validate_tool_action(tool, action)
        except ValueError as e:
            _receipt(room, "denied", actor["id"], str(tool), str(action),
                     {"reason": str(e)})
            raise PermissionError(str(e))
        if not _has_scope(room, actor, tool, action):
            _receipt(room, "denied", actor["id"], tool, action,
                     {"reason": "no scope grant; default-deny"})
            raise PermissionError(
                f"no {action} scope on {tool}; default-deny")
        classification = classify_payload(payload)
        legs = trifecta_legs(classification, action, destination,
                             context)
        verdict = trifecta_check(legs)
        external = legs["external_communication"]
        sensitive = classification["level"] in (
            "secret", "financial", "private")
        needs_approval = action in APPROVAL_ACTIONS \
            or verdict["verdict"] == "blocked_all_three" \
            or (sensitive and external)
        if verdict["verdict"] == "blocked_all_three" and not approval_id:
            _receipt(room, "trifecta_blocked", actor["id"], tool, action,
                     {"legs": legs,
                      "classification": classification["level"],
                      "kinds": classification["kinds"],
                      "remedy": "propose for approval, or strip a leg "
                                "(drop private data, trusted source "
                                "only, or keep it internal)"})
            raise PermissionError(
                "lethal trifecta: private data + untrusted content + "
                "external communication in one task; approval required "
                "or strip one leg")
        if sensitive and external and not approval_id \
                and action not in APPROVAL_ACTIONS:
            _receipt(room, "fence_blocked", actor["id"], tool, action,
                     {"classification": classification["level"],
                      "kinds": classification["kinds"],
                      "reason": "sensitive payload to external "
                                "destination without approval"})
            raise PermissionError(
                f"{classification['level']} payload cannot leave to an "
                "external destination without approval")
        executor = _EXECUTORS.get(tool)
        if executor is None:
            # Honest park. A presented approval is validated (never
            # consumed); a missing one is named, never dressed up as
            # "guards passed".
            if needs_approval and approval_id:
                problem = _check_approval(
                    room, actor, tool, action, payload, approval_id,
                    destination, legs)
                if problem:
                    _receipt(room, "approval_refused", actor["id"],
                             tool, action,
                             {"approval_id": approval_id,
                              "reason": problem})
                    raise PermissionError(problem)
            approved = bool(needs_approval and approval_id)
            _receipt(room, "parked_no_executor", actor["id"], tool,
                     action, {"classification": classification["level"],
                              "needs_approval": needs_approval,
                              "approval_presented": approved,
                              "trifecta": verdict["verdict"]})
            return {"executed": False, "parked": True, "tool": tool,
                    "action": action,
                    "classification": classification,
                    "trifecta": verdict,
                    "needs_approval": needs_approval,
                    "reason": ("approval verified but no executor is "
                               "wired for this tool; approval not "
                               "consumed, nothing left the room"
                               if approved else
                               "parked: no executor is wired for "
                               "this tool and "
                               + ("approval is still required before "
                                  "any executor may run it; "
                                  if needs_approval else "")
                               + "nothing was sent, spent, "
                                 "published or deleted")}
        if needs_approval:
            _consume_approval(
                room, actor, tool, action, payload, approval_id,
                f"{action} on {tool} needs an approved proposal "
                "bound to this exact payload", destination, legs)
        try:
            result = executor(actor, action, payload, destination)
        except Exception as e:  # executor failure is receipted, redacted
            _receipt(room, "execution_failed", actor["id"], tool, action,
                     {"error": redact(str(e))[:200]})
            raise
        _receipt(room, "executed", actor["id"], tool, action,
                 {"classification": classification["level"],
                  "trifecta": verdict["verdict"],
                  "result_hash": payload_hash(result)[:16]})
        return {"executed": True, "tool": tool, "action": action,
                "classification": classification, "trifecta": verdict,
                "result": result}


# -- enforcement inside the main room dispatch -------------------------
# Existing room methods keep their own gates; this layer adds the
# fence + trifecta + monitor receipts where a payload could leave
# the room, and receipts Factory decision attempts by non-owners
# (factory_decide is owner-only; the attempt now also lands in the
# independent monitor). Normal internal room work is untouched.
_EXTERNAL_METHODS = {"post", "post_conversation", "create_task",
                     "complete_task", "portable_put", "session_append",
                     "offline_enqueue", "send_steer", "key_shield_send",
                     "portable_export", "export"}


def enforce_dispatch(room, actor, method, args):
    args = args or {}
    if method == "factory_decide" and actor["role"] != "owner":
        _receipt(room, "denied", actor["id"], "code", "publish",
                 {"method": method,
                  "reason": "factory decision is owner-only"})
        raise PermissionError("factory decisions are owner-only")
    if actor["role"] == "owner" or method not in _EXTERNAL_METHODS:
        return
    classification = classify_payload(args)
    context = args.get("_guard_context") or {}
    legs = trifecta_legs(classification, "send",
                         {"kind": "external"}, context)
    # Untrusted-content origin is caller-declared here; omitting the
    # context cannot manufacture the leg, and the fence below still
    # runs. The connected-tool gateway derives legs itself.
    if trifecta_check(legs)["verdict"] == "blocked_all_three":
        _receipt(room, "trifecta_blocked", actor["id"], "messaging",
                 "send", {"method": method, "legs": legs,
                          "classification": classification["level"],
                          "kinds": classification["kinds"]})
        raise PermissionError(
            "lethal trifecta in one task; approval required or "
            "strip one leg")
    if classification["level"] in ("secret", "financial"):
        _receipt(room, "fence_blocked", actor["id"], "messaging",
                 "send", {"method": method,
                          "classification": classification["level"],
                          "kinds": classification["kinds"],
                          "reason": "sensitive payload on an "
                                    "external-capable method"})
        raise PermissionError(
            f"{classification['level']} payload blocked by the "
            "sensitive-data fence; values are never echoed")


def state(room, actor):
    """Everything the panel renders, from live state."""
    _ensure(room)
    agents = [{"agent_id": r[0], "name": r[1], "role": r[2]}
              for r in room.db.execute(
                  "SELECT id,name,role FROM agents WHERE revoked=0 "
                  "ORDER BY name")
              if actor["role"] == "owner" or r[0] == actor["id"]]
    return {"agents": agents,
            "risk_map": risk_map(room, actor),
            "scopes": scopes(room, actor),
            "pending_approvals": approval_list(
                room, actor, status="pending")["approvals"],
            "alerts": alerts(room, actor),
            "monitor": verify_receipts(room),
            "recent_receipts": receipts(room, actor, limit=30),
            "tools": {t: {"surface": s["surface"],
                          "sensitivity": s["sensitivity"],
                          "actions": sorted(s["actions"]),
                          "executor_wired": t in _EXECUTORS}
                      for t, s in TOOLS.items()},
            "honest_boundary": "connected-tool calls pass this "
                               "gateway before any executor; with no "
                               "executor wired a call parks with a "
                               "receipt and nothing leaves the room"}
