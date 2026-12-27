"""Partner orchestration plan: role team, dispatch, resume.

Original design. This module only *plans* a mission and records its
event log; it never runs an agent, a shell, or a subscription CLI.
Execution stays with the partner that claims a task, and every result
routes back to the thread that asked.

Rules enforced here, by construction:
- reviewer model differs from coder model;
- merger task carries a full-suite + green-and-reviewed gate;
- every task gets its own worktree slug (no shared checkout);
- quota fallback never moves private work to a public/training tier;
- secret-shaped fields are refused: approvals are buttons, and a
  secret value is never seen, stored, or echoed by dispatch;
- learned rules are injected into the next mission with a receipt
  (count + hash) so injection is provable without a second copy;
- routines are paced against a quota window, not just scheduled;
- a dead mission resumes from its event log: the next task whose
  dependencies completed, or a blocked/needs-you state on failure.
"""
from __future__ import annotations

import hashlib
import json
import re

ROLES = ("orchestrator", "coder", "reviewer", "merger", "researcher", "ops")
TIERS = ("private", "public")
_SECRET_KEY = re.compile(r"(secret|token|password|passwd|api[_-]?key|credential)", re.I)
_SECRET_VALUE = re.compile(
    r"(ghp_|gho_|github_pat_|sk[-_][A-Za-z0-9_-]{16,}|Bearer\s+\S{12,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|(?:password|passwd|api[_-]?key|secret|token)\s*(?:[:=]|is)\s*\S{8,}"
    r"|https?://[^/\s:@]+:[^/\s:@]+@)", re.I)
_DEPS = {
    "orchestrator": (),
    "researcher": ("orchestrator",),
    "coder": ("orchestrator", "researcher"),
    "reviewer": ("coder",),
    "merger": ("reviewer",),
    "ops": ("merger",),
}


def _reject_secrets(value, path="input"):
    if isinstance(value, str):
        if _SECRET_VALUE.search(value):
            raise ValueError(f"secret-shaped value refused at {path}: "
                             "approvals are buttons, secrets are never seen")
    elif isinstance(value, dict):
        for key, item in value.items():
            if _SECRET_KEY.search(str(key)):
                raise ValueError(f"secret field refused at {path}.{key}: "
                                 "approvals are buttons, secrets are never seen")
            _reject_secrets(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            _reject_secrets(item, f"{path}[{i}]")


def _validate_team(team):
    if not isinstance(team, list) or not team:
        raise ValueError("team must be a non-empty list of role assignments")
    seen = {}
    for entry in team:
        if not isinstance(entry, dict):
            raise ValueError("each team assignment must be an object")
        role = entry.get("role")
        if role not in ROLES:
            raise ValueError(f"unknown role: {role!r}")
        if role in seen:
            raise ValueError(f"duplicate role: {role}")
        for field in ("agent", "model"):
            if not isinstance(entry.get(field), str) \
                    or not entry[field].strip() or len(entry[field]) > 80:
                raise ValueError(f"{role} assignment needs a {field}")
        tier = entry.get("tier", "private")
        if tier not in TIERS:
            raise ValueError(f"{role} tier must be one of {TIERS}")
        fallback = entry.get("fallback") or []
        if not isinstance(fallback, list):
            raise ValueError(f"{role} fallback must be a list")
        for fb in fallback:
            if not isinstance(fb, dict):
                raise ValueError(f"{role} fallback entries must be objects")
            if not isinstance(fb.get("model"), str) \
                    or not fb["model"].strip():
                raise ValueError(f"{role} fallback needs a model")
            fb_tier = fb.get("tier", tier)
            if fb_tier not in TIERS:
                raise ValueError(f"{role} fallback tier must be one of {TIERS}")
            if tier == "private" and fb_tier != "private":
                raise ValueError(
                    f"{role}: private work never falls back to a {fb_tier} tier")
        seen[role] = entry
    for required in ("coder", "reviewer"):
        if required not in seen:
            raise ValueError(f"team needs a {required}")
    if seen["reviewer"]["model"] == seen["coder"]["model"]:
        raise ValueError("reviewer must be a different model than coder")
    return seen


def _pace_routine(routine):
    if routine is None:
        return None
    if not isinstance(routine, dict):
        raise ValueError("routine must be an object")
    vals = [routine.get(k) for k in
            ("interval_minutes", "window_minutes", "quota_per_window")]
    if any(isinstance(v, bool) or not isinstance(v, int) for v in vals):
        raise ValueError("routine interval/window/quota must be integers")
    interval, window, quota = vals
    if interval < 5:
        raise ValueError("routine interval_minutes must be at least 5 (paced, not spammed)")
    if window < interval or quota <= 0:
        raise ValueError("routine needs window_minutes >= interval and quota_per_window > 0")
    runs = window // interval
    if quota < runs:
        raise ValueError(
            "quota_per_window is smaller than the runs it must pace; "
            "widen the interval or raise the quota (never quota 0 per run)")
    return {
        "interval_minutes": interval,
        "window_minutes": window,
        "quota_per_window": quota,
        "max_runs_per_window": runs,
        "quota_per_run": quota // runs,
        "on_quota_exhausted": "pause_until_next_window",
    }


def _deps_for(role, by_role):
    """Declared deps present in the team; ops never floats free: it
    waits for the latest landing role the team actually has."""
    deps = [d for d in _DEPS[role] if d in by_role]
    if role == "ops" and not deps:
        deps = [d for d in ("reviewer", "coder") if d in by_role][:1]
    return deps


def plan_mission(job, asking_thread, team, learned_rules=None, routine=None,
                 *, scope=None):
    """Return a JSON-serializable mission plan. Raises ValueError on
    any rule above; nothing is executed and no secret is accepted."""
    job = str(job or "").strip()
    asking_thread = str(asking_thread or "").strip()
    if not job or not asking_thread:
        raise ValueError("job and asking_thread are required")
    if len(job) > 500 or len(asking_thread) > 200:
        raise ValueError("job (max 500) or asking_thread (max 200) too long")
    _reject_secrets({"job": job, "asking_thread": asking_thread,
                     "team": team, "routine": routine})
    by_role = _validate_team(team)
    if learned_rules is not None and not isinstance(learned_rules, list):
        raise ValueError("learned_rules must be a list")
    rules = [str(r).strip() for r in (learned_rules or []) if str(r).strip()]
    if len(rules) > 50 or any(len(r) > 500 for r in rules):
        raise ValueError("learned_rules: max 50 rules, 500 chars each")
    _reject_secrets({"learned_rules": rules})
    paced = _pace_routine(routine)
    identity = {"job": job, "thread": asking_thread, "team": team,
                "rules": rules, "routine": paced}
    if scope is not None:
        identity["scope"] = scope
    digest = hashlib.sha256(json.dumps(
        identity, sort_keys=True, default=str).encode()).hexdigest()[:12]
    mission_id = f"mission-{digest}"
    memory_block = "\n".join(f"- {r}" for r in rules)
    tasks = []
    for role in ROLES:
        if role not in by_role:
            continue
        entry = by_role[role]
        task = {
            "task_id": f"{mission_id}:{role}",
            "role": role,
            "agent": entry["agent"],
            "model": entry["model"],
            "tier": entry.get("tier", "private"),
            "fallback_chain": [
                {"model": fb["model"], "tier": fb.get("tier", entry.get("tier", "private"))}
                for fb in entry.get("fallback") or []],
            "worktree": f"wt/{mission_id}/{role}",
            "depends_on": [f"{mission_id}:{d}" for d in _deps_for(role, by_role)],
            "memory_block": memory_block,
            "result_to_thread": asking_thread,
        }
        if role == "reviewer":
            task["gate"] = {"different_model_than_coder": by_role["coder"]["model"]}
        if role == "merger":
            task["gate"] = {"full_suite_required": True,
                            "merge_only_green_and_reviewed": True,
                            "one_at_a_time": True}
        tasks.append(task)
    return {
        "mission_id": mission_id,
        "job": job,
        "asking_thread": asking_thread,
        "result_routing": {"return_to_thread": asking_thread},
        "tasks": tasks,
        "memory_receipt": {
            "rule_count": len(rules),
            "rules_sha256": hashlib.sha256(memory_block.encode()).hexdigest(),
            "injected_into": [t["task_id"] for t in tasks],
        },
        "approval": {"actions": ["approve", "reject"], "secret_fields_seen": False},
        "routine": paced,
        "events": [{"seq": 1, "type": "mission_planned", "task_id": None}],
    }


_EVENT_TYPES = ("task_completed", "task_failed", "mission_paused",
                "mission_resumed")


def _state(mission):
    """Validate the event log whole; return (completed, failed, paused)."""
    if not isinstance(mission, dict) or not isinstance(
            mission.get("tasks"), list) or not isinstance(
            mission.get("events"), list):
        raise ValueError("mission must carry tasks and an event log")
    task_ids = [t.get("task_id") if isinstance(t, dict) else None
                for t in mission["tasks"]]
    if not task_ids or any(not t for t in task_ids) \
            or len(set(task_ids)) != len(task_ids):
        raise ValueError("mission tasks need unique task_ids")
    events = mission["events"]
    if [e.get("seq") if isinstance(e, dict) else None for e in events] \
            != list(range(1, len(events) + 1)):
        raise ValueError("event log seq must be contiguous from 1")
    completed, failed, paused = set(), set(), False
    for event in events:
        kind, task_id = event.get("type"), event.get("task_id")
        if kind == "mission_planned":
            if event["seq"] != 1:
                raise ValueError("mission_planned must be the first event")
        elif kind in ("task_completed", "task_failed"):
            if task_id not in task_ids:
                raise ValueError(f"event names unknown task: {task_id!r}")
            if task_id in completed or task_id in failed:
                raise ValueError(f"task already terminal: {task_id}")
            (completed if kind == "task_completed" else failed).add(task_id)
        elif kind == "mission_paused":
            if paused:
                raise ValueError("mission is already paused")
            paused = True
        elif kind == "mission_resumed":
            if not paused:
                raise ValueError("mission is not paused")
            paused = False
        else:
            raise ValueError(f"unknown event type in log: {kind!r}")
    return completed, failed, paused


def record_event(mission, event_type, task_id=None):
    """Append one event, enforcing dependency order; returns the mission.

    A task completes/fails only when its dependencies completed: the
    log can never claim a reviewer finished before the coder ran.
    """
    if event_type not in _EVENT_TYPES:
        raise ValueError(f"unknown event type: {event_type!r}")
    completed, failed, paused = _state(mission)
    tasks = {t["task_id"]: t for t in mission["tasks"]}
    if event_type in ("task_completed", "task_failed"):
        if task_id not in tasks:
            raise ValueError(f"unknown task_id: {task_id!r}")
        if task_id in completed or task_id in failed:
            raise ValueError(f"task already terminal: {task_id}")
        unmet = [d for d in tasks[task_id].get("depends_on") or []
                 if d not in completed]
        if unmet:
            raise ValueError(
                f"dependencies not completed for {task_id}: {unmet}")
        if failed:
            raise ValueError("mission is blocked by a failed task; "
                             "the user decides before more work records")
    elif event_type in ("mission_paused", "mission_resumed") \
            and task_id is not None:
        raise ValueError(f"{event_type} takes no task_id")
    elif event_type == "mission_paused" and paused:
        raise ValueError("mission is already paused")
    elif event_type == "mission_resumed" and not paused:
        raise ValueError("mission is not paused")
    mission = {**mission, "events": list(mission["events"])}
    mission["events"].append(
        {"seq": len(mission["events"]) + 1, "type": event_type,
         "task_id": task_id})
    return mission


def resume_mission(mission):
    """Reconstruct state from the event log alone (dead-mission resume)."""
    completed, failed, paused = _state(mission)
    pending = [t for t in mission["tasks"]
               if t["task_id"] not in completed
               and t["task_id"] not in failed]
    nxt = next((t for t in pending
                if all(d in completed
                       for d in t.get("depends_on") or [])), None)
    if failed:
        status = "blocked"
    elif not pending:
        status = "done"
    elif paused:
        status = "paused"
    elif nxt is not None:
        status = "running"
    else:
        status = "blocked"  # pending work, no reachable task: say so
    return {
        "mission_id": mission.get("mission_id"),
        "status": status,
        "completed": sorted(completed),
        "failed": sorted(failed),
        "next_task": nxt["task_id"] if nxt and status in
                     ("running", "paused") else None,
        "needs_you": status == "blocked",
        "result_to_thread": mission.get("asking_thread"),
    }
