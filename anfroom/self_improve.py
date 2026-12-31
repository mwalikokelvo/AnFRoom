"""Self-improvement loop, granted by default in the buildup.

User, Dec 28 2026: the system "has been granted the ability to
self improve by default in its buildup". So this loop is ON on a
fresh install -- no opt-in step -- visible to the owner; turning it off needs the owner's
explicit permission first -- the loop cannot opt itself out, and hard fences enforced in code:

- observe registered local check targets -> failures become cycles
- propose a fix (proposer recorded)
- fresh hostile review by a DIFFERENT actor; self-review refused,
  and the fixer cannot review their own fix either
- fix the weakest point the review named, then fresh review again
- proof: the target's rule is re-run against the proposed value
- apply locally with a rollback snapshot; rollback restores it
- append-only ledger receipt for every step (update/delete are
  refused by SQLite triggers), exportable as markdown

Fences (refused in code, refusal ledgered): no spending, no
posting/sending externally, no secret access/use, no release or
publish without the owner. Least privilege: only the loop scopes
below exist. Security trifecta: private data + untrusted content
+ external communication in one action is refused unless the
owner approved that exact action -- and even then the fenced
actions above stay refused for the loop.

Honest scope: targets are registered local values with a rule
(int range / non-empty text / no placeholder). This panel calls
no external AI and touches no network; agents drive cycles
through the API, and the synthetic proof uses two distinct
recorded loop identities (proposer vs reviewer), labelled as
such. It never merges, releases, spends, posts, or reads secrets.
"""
import json, re

from .core import _id, _now, _scan

DEFAULT_ENABLED = True  # granted in the buildup; owner may pause
ALLOWED_SCOPES = {"observe", "propose", "review", "fix_local",
                  "prove", "apply_local", "rollback"}
FENCED_ACTIONS = {"spend", "spending", "pay", "post_external",
                  "send_external", "post", "send", "secret_access",
                  "secret_use", "read_secret", "release", "publish",
                  "merge"}
TRIFECTA = {"private_data", "untrusted_content",
            "external_communication"}
DANGER_FLAGS = {
    "destructive": "it could destroy existing work",
    "irreversible": "it cannot be undone",
    "security_weakening": "it would weaken a security guard",
    "data_loss_risk": "data could be lost",
    "trifecta_risk": "private data, untrusted content and an "
                     "outside channel could combine",
}
KNOWN_FLAGS = TRIFECTA | set(DANGER_FLAGS) | {"local_only",
                                              "synthetic"}
_NAME = re.compile(r"^[a-z][a-z0-9_]{2,60}$")
_RULES = ("nonempty_text", "no_placeholder_text")

SCHEMA = """
CREATE TABLE IF NOT EXISTS self_improve_state(
 id INTEGER PRIMARY KEY CHECK(id=1),
 enabled INTEGER NOT NULL DEFAULT 1, updated INTEGER,
 updated_by TEXT);
CREATE TABLE IF NOT EXISTS self_improve_targets(
 name TEXT PRIMARY KEY, value TEXT, rule TEXT,
 created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS self_improve_cycles(
 id TEXT PRIMARY KEY, target TEXT, state TEXT,
 observed_value TEXT, failure TEXT, proposer_id TEXT,
 proposal_value TEXT, rationale TEXT, reviewer_id TEXT,
 verdict TEXT, weakest TEXT, review_evidence TEXT,
 fixer_id TEXT, fix_summary TEXT, proof TEXT,
 snapshot_value TEXT, created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS self_improve_ledger(
 seq INTEGER PRIMARY KEY AUTOINCREMENT, cycle_id TEXT,
 event TEXT, actor_id TEXT, detail TEXT, created INTEGER);
CREATE TRIGGER IF NOT EXISTS self_improve_ledger_no_update
 BEFORE UPDATE ON self_improve_ledger
 BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END;
CREATE TABLE IF NOT EXISTS self_improve_disable_requests(
 id TEXT PRIMARY KEY, requested_by TEXT, reason TEXT,
 state TEXT, created INTEGER, decided_by TEXT, decided INTEGER);
CREATE TRIGGER IF NOT EXISTS self_improve_ledger_no_delete
 BEFORE DELETE ON self_improve_ledger
 BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END;
"""


def _ensure(room):
    room.db.executescript(SCHEMA)
    # Default ON in the buildup: a fresh install gets enabled=1
    # without any opt-in; an owner's pause is never overwritten.
    room.db.execute(
        "INSERT OR IGNORE INTO self_improve_state"
        "(id,enabled,updated,updated_by) VALUES(1,?,?,?)",
        (1 if DEFAULT_ENABLED else 0, _now(), "buildup-default"))
    room.db.commit()


def _enabled(room):
    _ensure(room)
    r = room.db.execute("SELECT enabled FROM self_improve_state "
                        "WHERE id=1").fetchone()
    return bool(r[0])


def _ledger(room, cycle_id, event, actor_id, detail):
    room.db.execute(
        "INSERT INTO self_improve_ledger"
        "(cycle_id,event,actor_id,detail,created) VALUES(?,?,?,?,?)",
        (cycle_id, event, actor_id,
         json.dumps(detail, sort_keys=True)[:2000], _now()))
    room.db.commit()


def _require_on(room):
    if not _enabled(room):
        raise PermissionError(
            "self-improvement loop is paused by the owner; "
            "forward steps are stopped (rollback/status/ledger "
            "still work)")


def check_action(room, actor_id, action, flags=None,
                 owner_approved=False, cycle_id=None):
    """The fence. Every loop action passes here first."""
    _ensure(room)
    action = str(action or "").strip().lower()
    flags = {str(f).strip().lower() for f in (flags or [])}
    unknown = flags - KNOWN_FLAGS
    if unknown:
        raise ValueError(f"unknown flags {sorted(unknown)}")
    if action in FENCED_ACTIONS or action not in ALLOWED_SCOPES:
        _ledger(room, cycle_id, "fence_refused", actor_id,
                {"action": action, "flags": sorted(flags),
                 "reason": "fenced: loop never spends, posts/sends "
                           "externally, touches secrets, merges, "
                           "releases or publishes"})
        raise PermissionError(
            f"fenced action refused: {action or '(empty)'} -- the "
            "loop never spends, posts/sends externally, touches "
            "secrets, merges, releases or publishes")
    danger = sorted(flags & set(DANGER_FLAGS))
    if danger and not owner_approved:
        risks = "; ".join(DANGER_FLAGS[d] for d in danger)
        _ledger(room, cycle_id, "danger_paused", actor_id,
                {"action": action, "danger": danger,
                 "risk_plain": risks,
                 "awaiting": "owner permission"})
        raise PermissionError(
            f"paused for your permission: this action carries "
            f"danger -- {risks}. Nothing was done. Safe work "
            f"continues; approve this exact action to proceed.")
    if TRIFECTA <= flags and not owner_approved:
        _ledger(room, cycle_id, "fence_refused", actor_id,
                {"action": action, "flags": sorted(flags),
                 "reason": "security trifecta: private data + "
                           "untrusted content + external "
                           "communication needs owner approval"})
        raise PermissionError(
            "security trifecta refused: private data + untrusted "
            "content + external communication in one action "
            "needs the owner's approval for that exact action")
    return {"action": action, "allowed": True,
            "flags": sorted(flags)}


def status(room, actor):
    room._require_owner(actor)
    _ensure(room)
    row = dict(room.db.execute(
        "SELECT * FROM self_improve_state WHERE id=1").fetchone())
    cycles = [dict(r) for r in room.db.execute(
        "SELECT id,target,state,verdict,proposer_id,reviewer_id,"
        "created,updated FROM self_improve_cycles "
        "ORDER BY created DESC LIMIT 50")]
    targets = [{"name": r["name"], "rule": r["rule"],
                "value": json.loads(r["value"]),
                "check": _check(r["rule"], json.loads(r["value"]))}
               for r in room.db.execute(
                   "SELECT * FROM self_improve_targets "
                   "ORDER BY name")]
    return {
        "enabled": bool(row["enabled"]),
        "default_enabled": DEFAULT_ENABLED,
        "state_label": ("ON by default (granted in the buildup)"
                        if row["enabled"] else
                        "PAUSED by the owner (opted out)"),
        "updated_by": row["updated_by"],
        "fences": sorted(FENCED_ACTIONS),
        "allowed_scopes": sorted(ALLOWED_SCOPES),
        "trifecta": sorted(TRIFECTA),
        "targets": targets, "cycles": cycles,
        "pending_disable_requests": [dict(r) for r in room.db.execute(
            "SELECT * FROM self_improve_disable_requests "
            "WHERE state='pending' ORDER BY created")],
        "opt_out_rule": ("The loop cannot turn itself off. "
                         "Turning off needs the owner's explicit "
                         "permission; agent requests wait for the "
                         "owner and are never applied alone."),
        "ledger_entries": room.db.execute(
            "SELECT COUNT(*) FROM self_improve_ledger").fetchone()[0],
        "honest_note": ("Local loop over registered check targets. "
                        "No external AI is called, nothing leaves "
                        "the room, and it never spends, posts, "
                        "uses secrets, merges, releases or "
                        "publishes. Agents drive cycles via the "
                        "API; a different reviewer than the "
                        "proposer is enforced."),
    }


def _is_owner(room, actor):
    try:
        room._require_owner(actor)
        return True
    except PermissionError:
        return False


def request_disable(room, actor, reason=""):
    """Agent asks to turn the loop off: recorded, never applied.

    Only the owner's explicit permission disables the loop
    (user, Dec 28 2026: opt-out is done with my permission
    first). A request waits in the panel for the owner.
    """
    room._require_active(actor)
    _ensure(room)
    reason = str(reason or "").strip()[:500]
    _scan(reason)
    rid = _id()
    room.db.execute(
        "INSERT INTO self_improve_disable_requests"
        "(id,requested_by,reason,state,created) "
        "VALUES(?,?,?,'pending',?)",
        (rid, actor["id"], reason, _now()))
    room.db.commit()
    _ledger(room, None, "disable_requested", actor["id"],
            {"request_id": rid, "reason": reason,
             "applied": False, "awaiting": "owner permission"})
    return {"request_id": rid, "applied": False,
            "awaiting_owner_permission": True,
            "enabled": _enabled(room),
            "note": "recorded as a request; the loop stays ON "
                    "until the owner permits turning it off"}


def decide_disable(room, actor, request_id, approve):
    """Owner permits or refuses a disable request. Owner only."""
    room._require_owner(actor)
    _ensure(room)
    r = room.db.execute(
        "SELECT * FROM self_improve_disable_requests WHERE id=?",
        (request_id,)).fetchone()
    if not r or r["state"] != "pending":
        raise ValueError("no pending disable request with that id")
    if not isinstance(approve, bool):
        raise ValueError("approve must be true or false")
    room.db.execute(
        "UPDATE self_improve_disable_requests SET state=?,"
        "decided_by=?,decided=? WHERE id=?",
        ("approved" if approve else "refused", actor["id"],
         _now(), request_id))
    room.db.commit()
    _ledger(room, None,
            "disable_approved" if approve else "disable_refused",
            actor["id"], {"request_id": request_id})
    if approve:
        return set_enabled(room, actor, False)
    return status(room, actor)


def set_enabled(room, actor, enabled):
    """Turn off/on. Off needs the owner's explicit permission.

    The agent/system cannot opt itself out: a non-owner disable
    attempt is refused, ledgered, and recorded as a request
    awaiting the owner -- never applied. The owner acting
    directly IS the permission. Resume is owner-only too, so a
    paused loop is not silently restarted by an agent either.
    """
    _ensure(room)
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false")
    if not _is_owner(room, actor):
        room._require_active(actor)
        req = request_disable(
            room, actor,
            "self-initiated opt-out attempt" if not enabled
            else "agent resume attempt")
        _ledger(room, None, "self_opt_out_refused", actor["id"],
                {"enabled_attempted": enabled,
                 "request_id": req["request_id"]})
        raise PermissionError(
            "the loop cannot turn itself off (or back on): "
            "that needs the owner's permission first. Your "
            "request was recorded and waits for the owner; "
            "nothing changed.")
    room.db.execute(
        "UPDATE self_improve_state SET enabled=?,updated=?,"
        "updated_by=? WHERE id=1",
        (1 if enabled else 0, _now(), actor["id"]))
    room.db.commit()
    _ledger(room, None, "resumed" if enabled else "paused",
            actor["id"], {"enabled": enabled,
                          "owner_permission": True})
    room._audit(actor["id"], "self_improve_set_enabled",
                str(enabled))
    return status(room, actor)


def _parse_rule(rule):
    rule = str(rule or "").strip().lower()
    if rule in _RULES:
        return rule, None
    m = re.fullmatch(r"int_range:(-?\d+):(-?\d+)", rule)
    if m and int(m.group(1)) <= int(m.group(2)):
        return "int_range", (int(m.group(1)), int(m.group(2)))
    raise ValueError("rule is nonempty_text, no_placeholder_text, "
                     "or int_range:LO:HI")


def _check(rule, value):
    kind, bounds = _parse_rule(rule)
    if kind == "int_range":
        ok = isinstance(value, int) and not isinstance(value, bool) \
            and bounds[0] <= value <= bounds[1]
        return {"pass": ok,
                "detail": f"value {value!r} in "
                          f"[{bounds[0]},{bounds[1]}]: {ok}"}
    text = value if isinstance(value, str) else ""
    if kind == "nonempty_text":
        ok = bool(text.strip())
    else:
        ok = bool(text.strip()) and not re.search(
            r"todo|tbd|placeholder|lorem", text, re.I)
    return {"pass": ok, "detail": f"{kind}: {ok}"}


def register_target(room, actor, name, value, rule):
    """Owner registers a local value the loop may improve."""
    room._require_owner(actor)
    _ensure(room)
    name = str(name or "").strip().lower()
    if not _NAME.match(name):
        raise ValueError("target name: lowercase letters/digits/_")
    _parse_rule(rule)
    _scan(json.dumps(value))
    room.db.execute(
        "INSERT INTO self_improve_targets(name,value,rule,created,"
        "updated) VALUES(?,?,?,?,?) ON CONFLICT(name) DO UPDATE "
        "SET value=excluded.value,rule=excluded.rule,"
        "updated=excluded.updated",
        (name, json.dumps(value), str(rule).lower(), _now(), _now()))
    room.db.commit()
    _ledger(room, None, "target_registered", actor["id"],
            {"target": name, "rule": str(rule).lower(),
             "value": value})
    return {"name": name, "value": value, "rule": str(rule).lower(),
            "check": _check(rule, value)}


def _cycle(room, cycle_id):
    r = room.db.execute("SELECT * FROM self_improve_cycles "
                        "WHERE id=?", (cycle_id,)).fetchone()
    if not r:
        raise ValueError("unknown self-improvement cycle")
    return dict(r)


def _public(c):
    out = dict(c)
    for k in ("observed_value", "proposal_value", "snapshot_value",
              "proof"):
        out[k] = json.loads(out[k]) if out.get(k) else None
    return out


def _observe(room, actor_id):
    _require_on(room)
    check_action(room, actor_id, "observe", ["local_only"])
    made = []
    for t in room.db.execute("SELECT * FROM self_improve_targets "
                             "ORDER BY name"):
        value = json.loads(t["value"])
        chk = _check(t["rule"], value)
        if chk["pass"]:
            continue
        open_row = room.db.execute(
            "SELECT id FROM self_improve_cycles WHERE target=? AND "
            "state NOT IN ('applied','rolled_back','proof_failed')",
            (t["name"],)).fetchone()
        if open_row:
            continue  # one open cycle per target, no duplicates
        cid = _id()
        room.db.execute(
            "INSERT INTO self_improve_cycles(id,target,state,"
            "observed_value,failure,created,updated) "
            "VALUES(?,?,'observed',?,?,?,?)",
            (cid, t["name"], json.dumps(value),
             f"rule {t['rule']} failed: {chk['detail']}",
             _now(), _now()))
        room.db.commit()
        _ledger(room, cid, "observed", actor_id,
                {"target": t["name"], "value": value,
                 "failure": chk["detail"]})
        made.append(_public(_cycle(room, cid)))
    return {"failures": made, "enabled": True}


def observe(room, actor):
    room._require_active(actor)
    return _observe(room, actor["id"])


def _propose(room, actor_id, cycle_id, value, rationale,
             action="fix_local", flags=None, owner_approved=False):
    _require_on(room)
    check_action(room, actor_id, action, flags or ["local_only"],
                 owner_approved, cycle_id)
    c = _cycle(room, cycle_id)
    if c["state"] != "observed":
        raise ValueError(f"cycle is {c['state']}, not observed")
    rationale = str(rationale or "").strip()
    if not rationale:
        raise ValueError("proposal needs a rationale")
    _scan(rationale, json.dumps(value))
    if json.dumps(value) == c["observed_value"]:
        raise ValueError("proposal must change the observed value")
    room.db.execute(
        "UPDATE self_improve_cycles SET state='proposed',"
        "proposer_id=?,proposal_value=?,rationale=?,updated=? "
        "WHERE id=?",
        (actor_id, json.dumps(value), rationale, _now(), cycle_id))
    room.db.commit()
    _ledger(room, cycle_id, "proposed", actor_id,
            {"target": c["target"], "value": value,
             "rationale": rationale})
    return _public(_cycle(room, cycle_id))


def _owner_approval(room, actor, owner_approved, cycle_id=None):
    """An agent claiming owner approval is not owner approval."""
    if owner_approved and not _is_owner(room, actor):
        _ledger(room, cycle_id, "owner_approval_spoof_refused",
                actor["id"], {"claimed": True})
        raise PermissionError(
            "owner approval must come from the owner; an agent "
            "claiming it is refused and ledgered")
    return bool(owner_approved)


def propose(room, actor, cycle_id, value, rationale,
            action="fix_local", flags=None, owner_approved=False):
    room._require_active(actor)
    owner_approved = _owner_approval(room, actor, owner_approved,
                                     cycle_id)
    return _propose(room, actor["id"], cycle_id, value, rationale,
                    action, flags, owner_approved)


def _review(room, actor_id, cycle_id, verdict, weakest="",
            evidence=""):
    _require_on(room)
    check_action(room, actor_id, "review", ["local_only"],
                 cycle_id=cycle_id)
    c = _cycle(room, cycle_id)
    if c["state"] not in ("proposed", "fixed"):
        raise ValueError(f"cycle is {c['state']}; nothing to review")
    if actor_id == c["proposer_id"]:
        _ledger(room, cycle_id, "self_review_refused", actor_id,
                {"reason": "reviewer must differ from proposer"})
        raise PermissionError(
            "self-review refused: reviewer must differ from "
            "the proposer")
    if c["fixer_id"] and actor_id == c["fixer_id"]:
        raise PermissionError(
            "self-review refused: fixer cannot review own fix")
    verdict = str(verdict or "").strip().lower()
    if verdict not in ("approve", "changes"):
        raise ValueError("verdict is approve or changes")
    weakest, evidence = str(weakest or "").strip(), \
        str(evidence or "").strip()
    if not evidence:
        raise ValueError("hostile review needs evidence")
    if verdict == "changes" and not weakest:
        raise ValueError("changes verdict must name the weakest "
                         "point to fix")
    _scan(weakest, evidence)
    room.db.execute(
        "UPDATE self_improve_cycles SET state='reviewed',"
        "reviewer_id=?,verdict=?,weakest=?,review_evidence=?,"
        "updated=? WHERE id=?",
        (actor_id, verdict, weakest, evidence, _now(), cycle_id))
    room.db.commit()
    _ledger(room, cycle_id, "reviewed", actor_id,
            {"verdict": verdict, "weakest": weakest,
             "evidence": evidence})
    return _public(_cycle(room, cycle_id))


def review(room, actor, cycle_id, verdict, weakest="",
           evidence=""):
    room._require_active(actor)
    return _review(room, actor["id"], cycle_id, verdict, weakest,
                   evidence)


def _fix(room, actor_id, cycle_id, value, summary):
    _require_on(room)
    check_action(room, actor_id, "fix_local", ["local_only"],
                 cycle_id=cycle_id)
    c = _cycle(room, cycle_id)
    if c["state"] != "reviewed":
        raise ValueError("fix follows a review naming the weakest "
                         "point")
    summary = str(summary or "").strip()
    if not summary:
        raise ValueError("fix needs a summary of the weakest point "
                         "addressed")
    _scan(summary, json.dumps(value))
    if json.dumps(value) == c["proposal_value"]:
        raise ValueError("fix must change the proposal")
    room.db.execute(
        "UPDATE self_improve_cycles SET state='fixed',fixer_id=?,"
        "proposal_value=?,fix_summary=?,verdict=NULL,updated=? "
        "WHERE id=?",
        (actor_id, json.dumps(value), summary, _now(), cycle_id))
    room.db.commit()
    _ledger(room, cycle_id, "fixed_weakest", actor_id,
            {"value": value, "summary": summary,
             "weakest_named": c["weakest"]})
    return _public(_cycle(room, cycle_id))


def fix(room, actor, cycle_id, value, summary):
    room._require_active(actor)
    return _fix(room, actor["id"], cycle_id, value, summary)


def _prove(room, actor_id, cycle_id):
    _require_on(room)
    check_action(room, actor_id, "prove", ["local_only"],
                 cycle_id=cycle_id)
    c = _cycle(room, cycle_id)
    if c["state"] != "reviewed" or c["verdict"] != "approve":
        raise ValueError("proof needs a fresh approving review "
                         "first (changes means fix + re-review)")
    t = room.db.execute("SELECT * FROM self_improve_targets "
                        "WHERE name=?", (c["target"],)).fetchone()
    chk = _check(t["rule"], json.loads(c["proposal_value"]))
    proof = {"rule": t["rule"], **chk, "by": actor_id,
             "at": _now()}
    room.db.execute(
        "UPDATE self_improve_cycles SET state=?,proof=?,updated=? "
        "WHERE id=?",
        ("proved" if chk["pass"] else "proof_failed",
         json.dumps(proof), _now(), cycle_id))
    room.db.commit()
    _ledger(room, cycle_id,
            "proof_passed" if chk["pass"] else "proof_failed",
            actor_id, proof)
    return _public(_cycle(room, cycle_id))


def prove(room, actor, cycle_id):
    room._require_active(actor)
    return _prove(room, actor["id"], cycle_id)


def _apply(room, actor_id, cycle_id):
    _require_on(room)
    check_action(room, actor_id, "apply_local", ["local_only"],
                 cycle_id=cycle_id)
    c = _cycle(room, cycle_id)
    if c["state"] != "proved":
        raise ValueError("apply needs passing proof first")
    t = room.db.execute("SELECT * FROM self_improve_targets "
                        "WHERE name=?", (c["target"],)).fetchone()
    if t["value"] != c["observed_value"]:
        raise ValueError("target changed since observed; stale "
                         "cycle refused, observe again")
    room.db.execute(
        "UPDATE self_improve_targets SET value=?,updated=? "
        "WHERE name=?",
        (c["proposal_value"], _now(), c["target"]))
    room.db.execute(
        "UPDATE self_improve_cycles SET state='applied',"
        "snapshot_value=?,updated=? WHERE id=?",
        (c["observed_value"], _now(), cycle_id))
    room.db.commit()
    _ledger(room, cycle_id, "applied", actor_id,
            {"target": c["target"],
             "from": json.loads(c["observed_value"]),
             "to": json.loads(c["proposal_value"]),
             "rollback_snapshot": json.loads(c["observed_value"])})
    return _public(_cycle(room, cycle_id))


def apply(room, actor, cycle_id):
    room._require_active(actor)
    return _apply(room, actor["id"], cycle_id)


def _rollback(room, actor_id, cycle_id):
    # Recovery stays available while paused; it only restores.
    check_action(room, actor_id, "rollback", ["local_only"],
                 cycle_id=cycle_id)
    c = _cycle(room, cycle_id)
    if c["state"] != "applied" or c["snapshot_value"] is None:
        raise ValueError("only an applied cycle with a snapshot "
                         "rolls back")
    room.db.execute(
        "UPDATE self_improve_targets SET value=?,updated=? "
        "WHERE name=?",
        (c["snapshot_value"], _now(), c["target"]))
    room.db.execute(
        "UPDATE self_improve_cycles SET state='rolled_back',"
        "updated=? WHERE id=?", (_now(), cycle_id))
    room.db.commit()
    _ledger(room, cycle_id, "rolled_back", actor_id,
            {"target": c["target"],
             "restored": json.loads(c["snapshot_value"])})
    return _public(_cycle(room, cycle_id))


def rollback(room, actor, cycle_id):
    room._require_active(actor)
    return _rollback(room, actor["id"], cycle_id)


def attempt(room, actor, action, flags=None, owner_approved=False):
    """Ask the fence before any loop action; fenced = refused."""
    room._require_active(actor)
    owner_approved = _owner_approval(room, actor, owner_approved)
    return check_action(room, actor["id"], action, flags,
                        owner_approved)


def ledger(room, actor, limit=200):
    room._require_owner(actor)
    _ensure(room)
    return [{"seq": r["seq"], "cycle_id": r["cycle_id"],
             "event": r["event"], "actor_id": r["actor_id"],
             "detail": json.loads(r["detail"]),
             "created": r["created"]}
            for r in room.db.execute(
                "SELECT * FROM self_improve_ledger ORDER BY seq "
                "DESC LIMIT ?", (max(1, min(int(limit), 1000)),))]


def export(room, actor):
    rows = list(reversed(ledger(room, actor, 1000)))
    lines = ["# Self-improvement ledger (append-only)", "",
             f"- Default: ON in the buildup; owner may pause.",
             f"- Entries: {len(rows)}", ""]
    for r in rows:
        lines.append(f"- #{r['seq']} [{r['created']}] "
                     f"{r['event']} by {r['actor_id']} "
                     f"cycle={r['cycle_id'] or '-'}: "
                     f"{json.dumps(r['detail'], sort_keys=True)}")
    return {"markdown": "\n".join(lines) + "\n",
            "entries": len(rows)}


def synthetic_proof(room, actor):
    """Seed a real weakness and run the whole loop, twice.

    sandbox_retry_limit=0 violates int_range:1:5. Deterministic
    proposer clamps to 1; hostile reviewer names the weakest
    point (minimum clamp, no headroom); fix revises to 3; fresh
    review approves; proof passes; apply; rollback restores 0;
    second cycle applies the fix for real. Distinct recorded
    proposer/reviewer identities, labelled synthetic.
    """
    room._require_owner(actor)
    _require_on(room)
    proposer, reviewer = "loop-proposer", "loop-reviewer"
    register_target(room, actor, "sandbox_retry_limit", 0,
                    "int_range:1:5")

    def run_cycle(rollback_after):
        found = _observe(room, proposer)["failures"]
        cyc = [c for c in found
               if c["target"] == "sandbox_retry_limit"]
        if not cyc:
            raise ValueError("synthetic weakness not detected")
        cid = cyc[0]["id"]
        _propose(room, proposer, cid, 1,
                 "clamp retry limit into the allowed range")
        _review(room, reviewer, cid, "changes",
                weakest="clamping to the minimum leaves no "
                        "headroom; weakest value in range",
                evidence="range is 1..5, proposal is the floor")
        _fix(room, proposer, cid, 3,
             "weakest point fixed: mid-range value with headroom")
        _review(room, reviewer, cid, "approve",
                evidence="3 is inside 1..5 with headroom both ways")
        proved = _prove(room, reviewer, cid)
        if proved["state"] != "proved":
            raise ValueError("synthetic proof failed")
        applied = _apply(room, proposer, cid)
        if rollback_after:
            _rollback(room, reviewer, cid)
        return cid, applied

    first, _ = run_cycle(rollback_after=True)
    restored = json.loads(room.db.execute(
        "SELECT value FROM self_improve_targets WHERE "
        "name='sandbox_retry_limit'").fetchone()[0])
    second, applied = run_cycle(rollback_after=False)
    final = json.loads(room.db.execute(
        "SELECT value FROM self_improve_targets WHERE "
        "name='sandbox_retry_limit'").fetchone()[0])
    _ledger(room, second, "synthetic_proof", actor["id"],
            {"seeded": 0, "rollback_restored": restored,
             "final": final, "synthetic": True})
    return {"synthetic": True, "target": "sandbox_retry_limit",
            "seeded_value": 0, "rule": "int_range:1:5",
            "first_cycle": first, "rollback_restored": restored,
            "second_cycle": second, "final_value": final,
            "proof": applied["proof"],
            "proposer": proposer, "reviewer": reviewer,
            "note": "distinct recorded loop identities; no "
                    "external AI called"}
