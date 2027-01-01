"""Partner runs: the reachable journey for orchestration, the
approve-every-edit gate, and session-tree receipts.

Those three slices (#118/#122/#123) landed as libraries with no
caller: a user could not plan a mission, approve an edit, or keep a
session receipt anywhere in the room. This module is the wiring,
room-scoped and persisted beside the room database, with receipts:

- Missions: ``mission_create`` plans with ``orchestration.plan_mission``
  and dispatches one real room task per role (Proposed until a Prompt
  Pyramid gate is supplied/attached -- never silently buildable).
  ``mission_event`` records completion/failure/pause/resume under
  dependency order; ``mission_get`` resumes from the event log.
  Honest boundary: this room runs no agent, shell, or subscription
  CLI. Partners claim the room tasks and build in their own
  worktrees; the mission coordinates and proves, it does not execute.
- Edit gate: a partner requests, the owner (never the requester)
  approves or denies, and the partner consumes the approval exactly
  once, bound to agent + tool + summary hash, before expiry. Reads
  flow without a request. Honest boundary: an adapter that never
  calls ``edit_gate_consume`` is not gated by this room; the gate
  binds adapters that check in, it cannot reach into a partner
  process that does not.
- Sessions: session trees persist per room; append/branch, compact,
  steer/follow-up queue, and receipt all work through dispatch.
  ``session_run_faux`` is a scripted dry run, labelled as such: no
  live provider is connected here, real partner replies are appended
  as nodes and receipted the same way.

Mission and session events also record into a local-only replay
recording (#119), so run replay replays real partner-run events,
not only manual snapshots. Private/invite rooms only, never E2EE
(plaintext records would break that promise), never public.
"""
import hashlib
import json
import uuid
from functools import wraps

from . import edit_gate, orchestration, replay
from .core import _now, _scan
from .session_tree import FauxProvider, InputQueue, SessionTree, run_session

EDIT_APPROVAL_TTL = 900  # seconds; an approval is for now, not forever

_SCHEMA = """
CREATE TABLE IF NOT EXISTS partner_missions(
 id TEXT PRIMARY KEY, room_id TEXT, created_by TEXT, mission_json TEXT,
 recording_id TEXT, created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS edit_gate_requests(
 id TEXT PRIMARY KEY, room_id TEXT, requested_by TEXT, tool TEXT,
 summary TEXT, summary_hash TEXT, status TEXT, decided_by TEXT,
 created INTEGER, expires INTEGER, consumed_at INTEGER);
CREATE TABLE IF NOT EXISTS partner_sessions(
 id TEXT PRIMARY KEY, room_id TEXT, created_by TEXT, title TEXT,
 tree_json TEXT, queue_json TEXT, head_id TEXT, recording_id TEXT,
 created INTEGER, updated INTEGER);
"""


def _locked(fn):
    @wraps(fn)
    def run(room, *args, **kwargs):
        with room.lock:
            return fn(room, *args, **kwargs)
    return run


def _ensure(room):
    room.db.executescript(_SCHEMA)


def _context(room, actor, room_id, write=False):
    rm = room._room(room_id)
    room._require_not_public(rm, "partner runs")
    if rm["e2ee"]:
        raise PermissionError(
            "partner runs are not supported in E2EE rooms: plaintext "
            "mission/session records would break the room's promise")
    room._require_active(actor, rm)
    room._require_member(actor, rm, write=write)
    return rm


def _row(room, table, row_id):
    row = room.db.execute(
        f"SELECT * FROM {table} WHERE id=?", (row_id,)).fetchone()
    if row is None:
        raise ValueError(f"unknown {table[:-1].replace('_', ' ')}")
    return dict(row)


def _visible(room, actor, row, write=False):
    _context(room, actor, row["room_id"], write=write)
    if actor["role"] != "owner" and row["created_by"] != actor["id"]:
        raise PermissionError("belongs to another partner")
    return row


def _record(room, actor, recording_id, path, state, label):
    if recording_id:
        replay.record_event(room, actor, recording_id, path, state,
                            label=label)


def _creator_actor(room, creator_id):
    """Record into a mission recording as its creator: the assigned
    partner reporting an outcome is not the recording's creator, and
    replay access is creator-or-owner by design."""
    row = room.db.execute(
        "SELECT id, name, role FROM agents WHERE id=?",
        (creator_id,)).fetchone()
    return dict(row) if row else None


# -- missions (#118) ---------------------------------------------------

def _mission_room_tasks(room, row, mission):
    """Read only the real task attached to this mission's own room."""
    return {
        t["task_id"]: room.db.execute(
            "SELECT * FROM tasks WHERE id=? AND room_id=?",
            (mission.get("room_tasks", {}).get(t["role"], {}).get("task_id"),
             row["room_id"])).fetchone()
        for t in mission["tasks"]
    }


def _has_gate(task):
    if task is None or not task["prompt_gate"]:
        return False
    from .prompting import validate_gate
    try:
        validate_gate(json.loads(task["prompt_gate"]), task["title"])
    except (TypeError, ValueError):
        return False
    return True


def _outcome_matches(task, event_type):
    if not _has_gate(task):
        return False
    if event_type == "task_completed":
        # A submitted task is only In review. The real task's independent
        # verification (not a mission button) makes the outcome terminal.
        return (task["status"] in ("Done", "Verified") and
                bool(task["evidence"] and task["owner_id"] and
                     task["verifier_id"]) and
                task["verifier_id"] != task["owner_id"])
    return task["status"] in ("Blocked", "Rejected")


def _unconfirmed_outcomes(mission, live):
    outcomes = {e["task_id"]: e["type"] for e in mission["events"]
                if e["type"] in ("task_completed", "task_failed")}
    tasks = {t["task_id"]: t for t in mission["tasks"]}
    unconfirmed = {tid for tid, kind in outcomes.items()
                   if not _outcome_matches(live.get(tid), kind)}
    while True:
        linked = {tid for tid in outcomes
                  if any(d in unconfirmed for d in tasks[tid]["depends_on"])}
        if linked <= unconfirmed:
            return unconfirmed
        unconfirmed.update(linked)


def _mission_state(mission, live):
    state = orchestration.resume_mission(mission)
    # Reportable failure only; never a runnable task.
    state["failed_task"] = None
    unconfirmed = _unconfirmed_outcomes(mission, live)
    if unconfirmed:
        # Keep the historical log intact, but never treat an old
        # unconfirmed receipt as proof or suggest the next dependency.
        state.update(status="blocked", next_task=None, needs_you=True,
                     completed=[t for t in state["completed"] if t not in unconfirmed],
                     failed=[t for t in state["failed"] if t not in unconfirmed],
                     unconfirmed_outcomes=sorted(unconfirmed))
    elif state["next_task"]:
        next_live = live.get(state["next_task"])
        if _outcome_matches(next_live, "task_failed"):
            state["failed_task"] = state["next_task"]
        if (not _has_gate(next_live) or
                next_live["status"] in ("Proposed", "Blocked", "Needs User", "Rejected")):
            state.update(status="paused" if state["status"] == "paused" else "blocked",
                         next_task=None, needs_you=True)
    return state


def _mission_view(room, row):
    mission = json.loads(row["mission_json"])
    live = _mission_room_tasks(room, row, mission)
    tasks = []
    for t in mission["tasks"]:
        room_task = mission.get("room_tasks", {}).get(t["role"], {})
        actual = live[t["task_id"]]
        tasks.append({**t, "room_task_id": room_task.get("task_id"),
                      "room_task_status": actual["status"] if actual else "missing",
                      "room_task_gate": "passed" if _has_gate(actual) else "missing"})
    return {"mission_id": mission["mission_id"], "job": mission["job"],
            "asking_thread": mission["asking_thread"],
            "result_routing": mission["result_routing"],
            "tasks": tasks, "events": mission["events"],
            "memory_receipt": mission["memory_receipt"],
            "routine": mission["routine"],
            "state": _mission_state(mission, live),
            "recording_id": row["recording_id"],
            "executes": "nothing: partners claim the room tasks and "
                        "build in their own worktrees; this room runs "
                        "no agent or shell"}


@_locked
def mission_create(room, actor, room_id, job, asking_thread, team,
                   learned_rules=None, routine=None, gate=None):
    _ensure(room)
    rm = _context(room, actor, room_id, write=True)
    legacy = orchestration.plan_mission(
        job, asking_thread, team, learned_rules=learned_rules,
        routine=routine)
    mission = orchestration.plan_mission(
        job, asking_thread, team, learned_rules=learned_rules,
        routine=routine, scope=[rm["id"], actor["id"]])
    _scan(mission["job"], json.dumps(team))
    for t in mission["tasks"]:
        agent = room.db.execute(
            "SELECT id, revoked FROM agents WHERE name=?",
            (t["agent"],)).fetchone()
        if agent is None:
            raise ValueError(
                f"{t['role']} agent {t['agent']!r} is not a registered "
                "partner; dispatch never invents a team member")
        if agent["revoked"]:
            raise PermissionError(f"{t['role']} agent is revoked")
    titles = {t["role"]: f"[{t['role']}] {mission['job']}"[:300]
              for t in mission["tasks"]}
    from .prompting import validate_gate, validate_prompt_text
    for title in titles.values():
        validate_prompt_text(title, "task title")
    if gate is not None:
        for title in titles.values():
            validate_gate(gate, title)  # fail before anything is written
    # Keep legitimate pre-scope repeats in their original room/creator,
    # but do not return an existing mission from another context.
    existing = room.db.execute(
        "SELECT * FROM partner_missions WHERE id IN (?,?) "
        "AND room_id=? AND created_by=?",
        (mission["mission_id"], legacy["mission_id"], rm["id"], actor["id"])).fetchone()
    if existing:
        view = _mission_view(room, dict(existing))
        view["receipt"] = {"action": "mission_create",
                           "duplicate": "identical mission already "
                                        "dispatched; not duplicated",
                           "room_tasks_created": 0}
        return view
    if room.db.execute("SELECT 1 FROM partner_missions WHERE id=?",
                       (mission["mission_id"],)).fetchone():
        raise ValueError("mission identity already in use; nothing dispatched")
    recording_id = replay.start_recording(
        room, actor, f"Mission: {mission['job']}"[:120])["recording_id"]
    created_tasks = []
    try:
        room_tasks = {}
        for t in mission["tasks"]:
            out = room.create_task(
                actor, rm["id"], titles[t["role"]],
                status="Queued" if gate is not None else "Proposed",
                gate=gate)
            created_tasks.append(out["task_id"])
            room_tasks[t["role"]] = {"task_id": out["task_id"],
                                     "status": out["status"]}
            _record(room, actor, recording_id,
                    f"task/{out['task_id']}",
                    "queued" if out["status"] == "Queued" else "waiting",
                    f"{t['role']} dispatched to {t['agent']}")
        mission["room_tasks"] = room_tasks
        room.db.execute(
            "INSERT INTO partner_missions VALUES (?,?,?,?,?,?,?)",
            (mission["mission_id"], rm["id"], actor["id"],
             json.dumps(mission, sort_keys=True), recording_id,
             _now(), _now()))
        room.db.commit()
    except Exception:
        for task_id in created_tasks:
            room.db.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        room.db.execute(
            "DELETE FROM replay_events WHERE recording_id=?",
            (recording_id,))
        room.db.execute(
            "DELETE FROM replay_recordings WHERE id=?", (recording_id,))
        room.db.commit()
        raise
    row = _row(room, "partner_missions", mission["mission_id"])
    view = _mission_view(room, row)
    view["receipt"] = {
        "action": "mission_create",
        "room_tasks_created": len(created_tasks),
        "gate": "passed" if gate is not None else
                "missing: tasks are Proposed intake until a Prompt "
                "Pyramid gate is attached",
        "recording_id": recording_id}
    return view


def _mission_visible(actor, row):
    if actor["role"] == "owner" or row["created_by"] == actor["id"]:
        return True
    mission = json.loads(row["mission_json"])
    return actor["name"] in {t["agent"] for t in mission["tasks"]}


@_locked
def mission_list(room, actor, room_id):
    _ensure(room)
    rm = _context(room, actor, room_id)
    rows = [dict(r) for r in room.db.execute(
        "SELECT * FROM partner_missions WHERE room_id=? "
        "ORDER BY created DESC LIMIT 50", (rm["id"],))]
    return {"missions": [_mission_view(room, r) for r in rows
                         if _mission_visible(actor, r)]}


@_locked
def mission_get(room, actor, mission_id):
    _ensure(room)
    row = _row(room, "partner_missions", mission_id)
    _context(room, actor, row["room_id"])
    if not _mission_visible(actor, row):
        raise PermissionError("belongs to another partner")
    return _mission_view(room, row)


@_locked
def mission_event(room, actor, mission_id, event_type, task_id=None,
                  role=None):
    _ensure(room)
    row = _row(room, "partner_missions", mission_id)
    _context(room, actor, row["room_id"], write=True)
    mission = json.loads(row["mission_json"])
    if role and not task_id:
        task_id = f"{mission_id}:{role}"
    task = next((t for t in mission["tasks"]
                 if t["task_id"] == task_id), None)
    if event_type in ("task_completed", "task_failed"):
        if task is None:
            raise ValueError(f"unknown task_id: {task_id!r}")
        if actor["role"] != "owner" and row["created_by"] != actor["id"] \
                and actor["name"] != task["agent"]:
            raise PermissionError(
                "only the assigned partner, the mission creator, or "
                "the owner records this task's outcome")
        live = _mission_room_tasks(room, row, mission)
        if _unconfirmed_outcomes(mission, live):
            raise ValueError("a prior outcome lacks current room task proof; "
                             "no next task can be reported")
        if not _outcome_matches(live.get(task_id), event_type):
            raise ValueError("room task must have a passed prompt gate and "
                             "matching durable outcome before recording")
    elif actor["role"] != "owner" and row["created_by"] != actor["id"]:
        raise PermissionError(
            "only the mission creator or the owner pauses/resumes")
    mission = orchestration.record_event(mission, event_type, task_id)
    if task is not None:
        room_task_id = mission.get("room_tasks", {}).get(
            task["role"], {}).get("task_id")
        if room_task_id:
            # A refused/sealed replay must not leave a new mission event
            # committed behind an error. The real outcome already exists.
            _record(room, _creator_actor(room, row["created_by"])
                    or actor, row["recording_id"],
                    f"task/{room_task_id}",
                    "done" if event_type == "task_completed" else "failed",
                    f"{task['role']} {event_type.split('_')[1]}")
    room.db.execute(
        "UPDATE partner_missions SET mission_json=?, updated=? WHERE id=?",
        (json.dumps(mission, sort_keys=True), _now(), mission_id))
    room.db.commit()
    return _mission_view(room, _row(room, "partner_missions", mission_id))


# -- approve-every-edit gate (#122) -------------------------------------

def _legacy_summary_hash(agent_id, tool, summary):
    return hashlib.sha256(
        f"{agent_id}\n{tool}\n{summary}".encode()).hexdigest()


def _summary_hash(room_id, agent_id, tool, summary):
    return hashlib.sha256(json.dumps([room_id, agent_id, tool, summary],
                                     separators=(",", ":")).encode()).hexdigest()


def _edit_view(row):
    return {"request_id": row["id"], "tool": row["tool"],
            "room_id": row["room_id"],
            "summary": row["summary"], "status": row["status"],
            "requested_by": row["requested_by"],
            "decided_by": row["decided_by"], "expires": row["expires"],
            "consumed_at": row["consumed_at"]}


@_locked
def edit_gate_request(room, actor, room_id, tool, summary):
    _ensure(room)
    rm = _context(room, actor, room_id, write=True)
    tool = edit_gate._norm_tool(tool)
    summary = str(summary or "").strip()
    if not tool or not summary or len(summary) > 500:
        raise ValueError("tool and a summary (max 500 chars) are required")
    _scan(summary)
    decision = edit_gate.decide(tool)
    if decision["decision"] == "allow":
        return {**decision, "request_id": None,
                "receipt": "read-only: no approval needed, none stored"}
    if actor["role"] == "owner":
        return {"decision": "allow", "request_id": None,
                "reason": "owner authority: the gate approves partner "
                          "edits, the owner is the approver"}
    digest = _summary_hash(rm["id"], actor["id"], tool, summary)
    legacy_digest = _legacy_summary_hash(actor["id"], tool, summary)
    existing = room.db.execute(
        "SELECT * FROM edit_gate_requests WHERE room_id=? AND requested_by=? AND "
        "summary_hash IN (?,?) AND status IN ('pending','approved') AND "
        "expires>? ORDER BY created DESC", (rm["id"], actor["id"], digest,
                                            legacy_digest, _now())).fetchone()
    if existing:
        return {"decision": "ask", **_edit_view(dict(existing)),
                "receipt": "identical request already open; not duplicated"}
    request_id = uuid.uuid4().hex[:16]
    room.db.execute(
        "INSERT INTO edit_gate_requests VALUES (?,?,?,?,?,?,?,?,?,?,NULL)",
        (request_id, rm["id"], actor["id"], tool, summary, digest,
         "pending", None, _now(), _now() + EDIT_APPROVAL_TTL))
    room.db.commit()
    return {"decision": "ask",
            **_edit_view(_row(room, "edit_gate_requests", request_id)),
            "receipt": "pending owner approval; consume after approval, "
                       "exactly once, before expiry"}


@_locked
def edit_gate_list(room, actor, room_id):
    _ensure(room)
    rm = _context(room, actor, room_id)
    where, params = ("room_id=?", (rm["id"],)) \
        if actor["role"] == "owner" else \
        ("room_id=? AND requested_by=?", (rm["id"], actor["id"]))
    return {"requests": [_edit_view(dict(r)) for r in room.db.execute(
        f"SELECT * FROM edit_gate_requests WHERE {where} "
        "ORDER BY created DESC LIMIT 50", params)]}


@_locked
def edit_gate_decide(room, actor, request_id, approve):
    _ensure(room)
    row = _row(room, "edit_gate_requests", request_id)
    _context(room, actor, row["room_id"], write=True)
    if not isinstance(approve, bool):
        raise ValueError("approve must be true or false")
    if actor["role"] != "owner":
        raise PermissionError("only the owner approves partner edits")
    if row["requested_by"] == actor["id"]:
        raise PermissionError("the requester never approves their own edit")
    if row["status"] != "pending":
        raise ValueError(f"request is {row['status']}, not pending")
    if row["expires"] <= _now():
        room.db.execute(
            "UPDATE edit_gate_requests SET status='expired' WHERE id=?",
            (request_id,))
        room.db.commit()
        raise ValueError("request expired before a decision; ask again")
    status = "approved" if approve else "denied"
    room.db.execute(
        "UPDATE edit_gate_requests SET status=?, decided_by=? WHERE id=? "
        "AND status='pending'", (status, actor["id"], request_id))
    room.db.commit()
    return _edit_view(_row(room, "edit_gate_requests", request_id))


@_locked
def edit_gate_consume(room, actor, request_id, tool, summary):
    """The enforcement point: one approval, one edit, exact match."""
    _ensure(room)
    row = _row(room, "edit_gate_requests", request_id)
    _context(room, actor, row["room_id"], write=True)
    if row["requested_by"] != actor["id"]:
        raise PermissionError("approval belongs to another partner")
    if row["status"] == "consumed":
        raise PermissionError("approval already consumed; ask again")
    if row["status"] != "approved":
        raise PermissionError(
            f"edit is not approved (status: {row['status']})")
    if row["expires"] <= _now():
        room.db.execute(
            "UPDATE edit_gate_requests SET status='expired' WHERE id=?",
            (request_id,))
        room.db.commit()
        raise PermissionError("approval expired; ask again")
    tool, summary = edit_gate._norm_tool(tool), str(summary or "").strip()
    digest = _summary_hash(row["room_id"], actor["id"], tool, summary)
    legacy_digest = _legacy_summary_hash(actor["id"], tool, summary)
    if row["summary_hash"] not in (digest, legacy_digest):
        raise PermissionError(
            "tool/summary does not match the approved edit; "
            "approval covers exactly what was shown")
    cur = room.db.execute(
        "UPDATE edit_gate_requests SET status='consumed', consumed_at=? "
        "WHERE id=? AND status='approved'", (_now(), request_id))
    room.db.commit()
    if cur.rowcount != 1:
        raise PermissionError("approval already consumed; ask again")
    return {"decision": "allow", "request_id": request_id,
            "room_id": row["room_id"], "tool": row["tool"],
            "receipt": "owner approval consumed exactly once for the "
                       "exact tool + summary shown"}


# -- session tree receipts (#123) ----------------------------------------

def _session_view(room, row):
    tree = SessionTree.from_dict(json.loads(row["tree_json"]))
    queue = json.loads(row["queue_json"])
    return {"session_id": row["id"], "title": row["title"],
            "head": row["head_id"], "heads": tree.heads(),
            "nodes": tree.to_dict()["nodes"],
            "context": tree.context_for(row["head_id"]),
            "queue": queue,
            "receipt": tree.receipt(row["head_id"]),
            "recording_id": row["recording_id"],
            "provider_note": "no live provider is connected here; "
                             "scripted runs are labelled dry runs, "
                             "real replies append as nodes"}


def _save_session(room, row, tree, queue, head_id):
    room.db.execute(
        "UPDATE partner_sessions SET tree_json=?, queue_json=?, "
        "head_id=?, updated=? WHERE id=?",
        (json.dumps(tree.to_dict(), sort_keys=True),
         json.dumps(queue, sort_keys=True), head_id, _now(), row["id"]))
    room.db.commit()
    return _session_view(room, _row(room, "partner_sessions", row["id"]))


def _load_session(room, actor, session_id, write=False):
    row = _visible(room, actor, _row(room, "partner_sessions", session_id),
                   write=write)
    tree = SessionTree.from_dict(json.loads(row["tree_json"]))
    queue = json.loads(row["queue_json"])
    return row, tree, queue


@_locked
def session_create(room, actor, room_id, title, first_message):
    _ensure(room)
    rm = _context(room, actor, room_id, write=True)
    title = str(title or "").strip()
    if not title or len(title) > 120:
        raise ValueError("title required (max 120 chars)")
    _scan(title, first_message if isinstance(first_message, str)
          else "")
    tree = SessionTree()
    root = tree.append(None, "message", first_message, role="user")
    session_id = uuid.uuid4().hex[:16]
    recording_id = replay.start_recording(
        room, actor, f"Session: {title}"[:120])["recording_id"]
    room.db.execute(
        "INSERT INTO partner_sessions VALUES (?,?,?,?,?,?,?,?,?,?)",
        (session_id, rm["id"], actor["id"], title,
         json.dumps(tree.to_dict(), sort_keys=True),
         json.dumps({"steers": [], "follow_ups": []}), root.id,
         recording_id, _now(), _now()))
    room.db.commit()
    _record(room, actor, recording_id, f"agent/{actor['id'][:8]}",
            "working", "session started")
    return _session_view(room, _row(room, "partner_sessions", session_id))


@_locked
def session_list(room, actor, room_id):
    _ensure(room)
    rm = _context(room, actor, room_id)
    where, params = ("room_id=?", (rm["id"],)) if actor["role"] == "owner" \
        else ("room_id=? AND created_by=?", (rm["id"], actor["id"]))
    return {"sessions": [_session_view(room, dict(r))
                         for r in room.db.execute(
                             f"SELECT * FROM partner_sessions WHERE {where} "
                             "ORDER BY created DESC LIMIT 50", params)]}


@_locked
def session_get(room, actor, session_id):
    _ensure(room)
    row, _, _ = _load_session(room, actor, session_id)
    return _session_view(room, row)


@_locked
def session_append(room, actor, session_id, parent_id, text,
                   role="user", provider=None, kind="message"):
    _ensure(room)
    row, tree, queue = _load_session(room, actor, session_id, write=True)
    _scan(text if isinstance(text, str) else "")
    node = tree.append(parent_id, kind, text, role=role,
                       provider=provider)
    view = _save_session(room, row, tree, queue, node.id)
    _record(room, actor, row["recording_id"], f"agent/{actor['id'][:8]}",
            "working", f"session node {node.id} appended")
    view["appended"] = node.id
    return view


@_locked
def session_compact(room, actor, session_id, summary, keep_last=0,
                    head_id=None):
    _ensure(room)
    row, tree, queue = _load_session(room, actor, session_id, write=True)
    _scan(summary if isinstance(summary, str) else "")
    head = tree.compact(head_id or row["head_id"], summary,
                        keep_last=keep_last)
    return _save_session(room, row, tree, queue, head.id)


@_locked
def session_queue(room, actor, session_id, mode, text):
    _ensure(room)
    row, tree, queue = _load_session(room, actor, session_id, write=True)
    _scan(text if isinstance(text, str) else "")
    q = InputQueue.restore(queue["steers"], queue["follow_ups"])
    if mode == "steer":
        q.steer(text)
    elif mode == "follow_up":
        q.follow_up(text)
    else:
        raise ValueError("mode must be 'steer' or 'follow_up'")
    return _save_session(room, row, tree, q.pending(), row["head_id"])


@_locked
def session_run_faux(room, actor, session_id, replies, head_id=None,
                     max_turns=8):
    """Scripted dry run through the real queue/tree/receipt path.

    Labelled dry run in the result: replies are the caller's script,
    never a live provider and never invented on exhaustion -- a short
    script stops the run and the partial tree still persists.
    """
    _ensure(room)
    row, tree, queue = _load_session(room, actor, session_id, write=True)
    if not isinstance(replies, list) or not replies or any(
            not isinstance(r, str) for r in replies):
        raise ValueError("replies must be a non-empty list of strings")
    for reply in replies:
        _scan(reply)
    q = InputQueue.restore(queue["steers"], queue["follow_ups"])
    start_head = head_id or row["head_id"]
    try:
        result = run_session(tree, start_head, FauxProvider(replies),
                             q, max_turns=max_turns)
        view = _save_session(room, row, tree, q.pending(),
                             result["head"])
        view.update(status="done", dry_run=True,
                    events=result["events"])
        return view
    except RuntimeError as e:
        nodes = tree.to_dict()["nodes"]
        head = nodes[-1]["id"] if nodes else start_head
        view = _save_session(room, row, tree, q.pending(), head)
        view.update(status="stopped", dry_run=True, error=str(e),
                    events=[])
        return view


@_locked
def session_receipt(room, actor, session_id, head_id=None):
    _ensure(room)
    row, tree, _ = _load_session(room, actor, session_id)
    return {"session_id": session_id,
            "receipt": tree.receipt(head_id or row["head_id"]),
            "note": "SHA-256 over the exact path; tamper-evident "
                    "against this stored receipt, not a signature"}
