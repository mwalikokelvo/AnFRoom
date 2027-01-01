"""Harness workbench: dispatch, parallel runs, context, tools, cost, review.

Original equivalents of the generic agent-harness workflow (the loop
around a model): one task dispatched to several harness styles at once
from the same prompt and start commit, each with its own branch, tool
allowlist, context pack and token/cost budget; tool calls ledgered
against that budget; a review loop that cannot pass its own author;
and a board that says what runs in parallel, what is blocked and what
happens next. Winner selection stays in harness_runs.compare.
No network, no execution: plans and ledgers from caller-supplied facts.
"""

import hashlib
import math
import re

# The three harness styles seen in the Dec 26 study, as original
# profiles: what the harness makes the model do before/while/after code.
PROFILES = {
    "ask-first": {
        "label": "Ask-first harness",
        "before_code": "Read the brief and design files first; list every "
                       "place the brief disagrees with itself and ask "
                       "before writing code.",
        "during": "Stay inside the asked scope; stop and ask at each "
                  "permission boundary instead of working around it.",
        "after": "Report disagreements found and questions asked, then "
                 "prove with tests, typecheck and build.",
        "tools": ["read", "search", "ask", "edit", "test"],
    },
    "decide-and-prove": {
        "label": "Decide-and-prove harness",
        "before_code": "Read the brief, extract shared pieces first, and "
                       "decide small ambiguities without asking.",
        "during": "Extract and reuse before duplicating; prove shared "
                  "output is unchanged before adding new output.",
        "after": "Show the proof: tests, typecheck, build, and an "
                 "unchanged-output check for anything refactored.",
        "tools": ["read", "search", "edit", "test", "build"],
    },
    "decide-and-learn": {
        "label": "Decide-and-learn harness",
        "before_code": "Read the brief and the environment; fix the "
                       "environment (runtime version, missing tool) "
                       "yourself and note each decision.",
        "during": "Decide, write the decision down, and turn any repeated "
                  "step into a reusable skill or note.",
        "after": "List decisions made, environment changes, and the "
                 "skill/note left behind, then prove with tests.",
        "tools": ["read", "search", "edit", "test", "shell", "note"],
    },
}
RISKY_TOOLS = ("shell", "network", "send", "spend", "merge", "release")
_SECRET_HINTS = (".env", "secret", "credential", "token", "password",
                 "id_rsa", ".pem", ".key", "api_key", "apikey")


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:40] or "task"


def _pos(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a number > 0")
    return value


def plan_dispatch(task, start_commit, profiles=None, parallel_limit=3,
                  token_budget=200000, cost_budget=None, risk="normal"):
    """One task -> parallel harness lanes, fair by construction.

    Every lane shares task_id, prompt_hash and start_commit (the
    fairness fields harness_runs.compare demands), gets its own branch
    and an equal slice of the token budget, and runs in waves of at
    most parallel_limit so lanes never fight over one machine.
    """
    task = str(task or "").strip()
    if not task:
        raise ValueError("task is required")
    if not str(start_commit or "").strip():
        raise ValueError("start_commit is required — lanes must start equal")
    if profiles is not None and not isinstance(profiles, (list, tuple)):
        raise ValueError("profiles must be a list of harness profile names")
    profiles = list(profiles or PROFILES)
    unknown = [p for p in profiles if p not in PROFILES]
    if unknown:
        raise ValueError(f"unknown harness profile(s): {unknown}; "
                         f"pick from {sorted(PROFILES)}")
    if len(set(profiles)) != len(profiles):
        raise ValueError("each harness profile runs once per dispatch")
    parallel_limit = int(_pos(parallel_limit, "parallel_limit"))
    token_budget = int(_pos(token_budget, "token_budget"))
    if cost_budget is not None:
        _pos(cost_budget, "cost_budget")
    if risk not in ("normal", "high"):
        raise ValueError("risk must be 'normal' or 'high'")
    prompt_hash = hashlib.sha256(task.encode()).hexdigest()[:16]
    task_id = _slug(task)
    per_lane = token_budget // len(profiles)
    lanes = []
    for i, name in enumerate(profiles):
        p = PROFILES[name]
        tools = [t for t in p["tools"] if risk != "high" or t != "shell"]
        lanes.append({
            "lane": name, "label": p["label"], "wave": i // parallel_limit + 1,
            "branch": f"harness/{task_id}-{name}",
            "task_id": task_id, "prompt_hash": prompt_hash,
            "start_commit": str(start_commit),
            "instruction_pack": [p["before_code"], p["during"], p["after"],
                                 "Same task, prompt and start commit as "
                                 "every other lane; your branch only."],
            "tools_allowed": tools,
            "tools_never": list(RISKY_TOOLS),
            "token_budget": per_lane,
            "cost_budget": (round(cost_budget / len(profiles), 4)
                            if cost_budget is not None else None),
            "stop_when": ["budget spent", "blocked twice on the same "
                          "thing", "scope would leave the asked area"],
            "report_back": ["asked_before_code", "scope_violations",
                            "disagreements_reported", "minutes", "cost",
                            "tokens_in", "tokens_out", "tool_calls",
                            "verified{tests_pass,tests_total,build,"
                            "typecheck}"],
        })
    waves = max(l["wave"] for l in lanes)
    return {"task_id": task_id, "prompt_hash": prompt_hash,
            "start_commit": str(start_commit), "lanes": lanes,
            "waves": waves, "parallel_limit": parallel_limit,
            "token_budget_total": per_lane * len(profiles),
            "note": "Lanes in one wave run in parallel; later waves start "
                    "when a slot frees. Compare with harness_compare — "
                    "unverified lanes cannot win."}


def _priority(it, path):
    v = it.get("priority", 1)
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or not math.isfinite(v):
        raise ValueError(f"{path}: priority must be a finite number")
    return float(v)


def context_pack(items, token_budget):
    """Pick what a lane reads first, inside a token budget.

    Pinned items (brief, rules) go first, then best priority-per-token.
    Secret-looking paths are refused outright, never packed. Dropped
    items are named with a one-line compaction stub so the lane knows
    what exists without paying to read it.
    """
    token_budget = int(_pos(token_budget, "token_budget"))
    if items is not None and not isinstance(items, list):
        raise ValueError("items must be a list")
    refused, candidates = [], []
    for it in items or []:
        if not isinstance(it, dict):
            raise ValueError("every context item must be an object")
        path = str(it.get("path", "")).strip()
        if not path:
            raise ValueError("every context item needs a path")
        tokens = it.get("tokens", 0)
        if isinstance(tokens, bool) or not isinstance(tokens, (int, float)) \
                or not math.isfinite(tokens) or tokens < 0:
            raise ValueError(f"{path}: tokens must be a number >= 0")
        if any(h in path.lower() for h in _SECRET_HINTS) \
                or it.get("kind") == "secret":
            refused.append(path)
            continue
        candidates.append({"path": path, "kind": str(it.get("kind", "file")),
                           "tokens": int(tokens),
                           "priority": _priority(it, path),
                           "pinned": bool(it.get("pinned"))})
    candidates.sort(key=lambda c: (not c["pinned"],
                                   -(c["priority"] / max(c["tokens"], 1))))
    packed, dropped, used = [], [], 0
    for c in candidates:
        if used + c["tokens"] <= token_budget:
            packed.append(c); used += c["tokens"]
        else:
            dropped.append({**c, "stub": f"{c['path']} ({c['kind']}, "
                            f"~{c['tokens']} tokens) — not read; ask or "
                            "search if the brief points here"})
    return {"packed": packed, "dropped": dropped, "refused_secrets": refused,
            "tokens_used": used, "token_budget": token_budget,
            "headroom": token_budget - used,
            "memory_note": "Memory/context notes ride in the pack like "
                           "files: pinned rules first, history as stubs "
                           "until needed. Nothing secret is ever packed."}


def record_tool_calls(lane_plan, calls):
    """Ledger a lane's tool calls against its allowlist and budgets.

    A call outside the allowlist is a scope violation, not a shrug;
    spending past budget is flagged at the call that crossed it.
    """
    if not isinstance(lane_plan, dict):
        raise ValueError("lane_plan must be an object from plan_dispatch")
    if calls is not None and not isinstance(calls, list):
        raise ValueError("calls must be a list")
    allowed = set(lane_plan.get("tools_allowed") or [])
    if not allowed:
        raise ValueError("lane_plan needs tools_allowed (from plan_dispatch)")
    token_budget = lane_plan.get("token_budget")
    cost_budget = lane_plan.get("cost_budget")
    totals = {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost": 0.0,
              "permission_stops": 0}
    by_tool, violations, crossed = {}, [], None
    for i, call in enumerate(calls or []):
        if not isinstance(call, dict):
            raise ValueError(f"call {i}: must be an object")
        tool = str(call.get("tool", "")).strip()
        if not tool:
            raise ValueError(f"call {i}: tool is required")
        for key in ("tokens_in", "tokens_out", "cost"):
            v = call.get(key, 0)
            if isinstance(v, bool) or not isinstance(v, (int, float)) \
                    or not math.isfinite(v) or v < 0:
                raise ValueError(f"call {i} ({tool}): {key} must be >= 0")
        totals["calls"] += 1
        totals["tokens_in"] += int(call.get("tokens_in", 0))
        totals["tokens_out"] += int(call.get("tokens_out", 0))
        totals["cost"] = round(totals["cost"] + float(call.get("cost", 0)), 6)
        if call.get("permission_stop"):
            totals["permission_stops"] += 1
        by_tool[tool] = by_tool.get(tool, 0) + 1
        if tool not in allowed:
            violations.append(f"call {i}: {tool} not in allowlist "
                              f"{sorted(allowed)}")
        spent = totals["tokens_in"] + totals["tokens_out"]
        if crossed is None and token_budget is not None \
                and spent > token_budget:
            crossed = f"token budget crossed at call {i} ({tool}): " \
                      f"{spent} > {token_budget}"
        if crossed is None and cost_budget is not None \
                and totals["cost"] > cost_budget:
            crossed = f"cost budget crossed at call {i} ({tool}): " \
                      f"{totals['cost']} > {cost_budget}"
    return {"lane": lane_plan.get("lane"), **totals, "by_tool": by_tool,
            "scope_violations": violations, "budget_crossed": crossed,
            "within_budget": crossed is None and not violations}


def usage_summary(runs):
    """Token/cost truth across finished lanes, per tool and overall.

    Cost per verified run is the number that matters; unverified runs
    still cost money and are counted, named, and never averaged away.
    """
    if not isinstance(runs, list) or not runs:
        raise ValueError("need at least one run")
    rows, tot = [], {"tokens_in": 0, "tokens_out": 0, "cost": 0.0,
                     "tool_calls": 0, "minutes": 0.0}
    verified_cost, verified_n = 0.0, 0
    for r in runs:
        if not isinstance(r, dict):
            raise ValueError("every run must be an object")
        tool = str(r.get("tool", "")).strip()
        if not tool:
            raise ValueError("every run needs a tool name")
        row = {"tool": tool}
        for key in ("tokens_in", "tokens_out", "tool_calls"):
            v = r.get(key, 0)
            if isinstance(v, bool) or not isinstance(v, (int, float)) \
                    or not math.isfinite(v) or v < 0:
                raise ValueError(f"{tool}: {key} must be a number >= 0")
            row[key] = int(v); tot[key] += int(v)
        for key in ("cost", "minutes"):
            v = r.get(key, 0)
            if isinstance(v, bool) or not isinstance(v, (int, float)) \
                    or not math.isfinite(v) or v < 0:
                raise ValueError(f"{tool}: {key} must be a number >= 0")
            row[key] = float(v); tot[key] = round(tot[key] + float(v), 6)
        v = r.get("verified") or {}
        row["verified"] = bool(v.get("tests_total")
                               and v.get("tests_pass") == v.get("tests_total")
                               and v.get("build") is True
                               and v.get("typecheck") is True)
        row["tokens_total"] = row["tokens_in"] + row["tokens_out"]
        row["cost_per_1k_tokens"] = (round(row["cost"] / row["tokens_total"]
                                           * 1000, 6)
                                     if row["tokens_total"] else None)
        if row["verified"]:
            verified_cost += row["cost"]; verified_n += 1
        rows.append(row)
    return {"runs": rows, "totals": {**tot, "tokens_total":
                                     tot["tokens_in"] + tot["tokens_out"]},
            "verified_runs": verified_n,
            "cost_per_verified_run": (round(verified_cost / verified_n, 6)
                                      if verified_n else None),
            "unverified": [r["tool"] for r in rows if not r["verified"]],
            "note": "Unverified runs cost the same and win nothing; "
                    "cost_per_verified_run is the honest unit price."}


def review_loop(author, reviewer, rounds, max_rounds=3):
    """Hostile review loop: findings -> fix -> re-verify, or escalate.

    The author never reviews their own lane. The loop passes only when
    a round has no open findings; the same finding twice, or running
    out of rounds with findings open, escalates instead of looping.
    """
    author, reviewer = str(author or "").strip(), str(reviewer or "").strip()
    if not author or not reviewer:
        raise ValueError("author and reviewer are required")
    if author == reviewer:
        raise ValueError("author cannot review their own work — "
                         "independent review required")
    max_rounds = int(_pos(max_rounds, "max_rounds"))
    if rounds is not None and not isinstance(rounds, list):
        raise ValueError("rounds must be a list")
    if not rounds:
        return {"verdict": "continue", "rounds_used": 0,
                "next": f"{reviewer} reviews {author}'s lane (round 1 of "
                        f"{max_rounds}); findings must name file and proof"}
    seen = {}
    for n, rnd in enumerate(rounds, 1):
        if not isinstance(rnd, dict):
            raise ValueError(f"round {n}: must be an object")
        findings = rnd.get("findings") or []
        open_now = []
        for f in findings:
            if not isinstance(f, dict):
                raise ValueError(f"round {n}: findings must be objects")
            title = str(f.get("title", "")).strip()
            if not title:
                raise ValueError(f"round {n}: every finding needs a title")
            if f.get("severity", "major") not in ("blocker", "major", "minor"):
                raise ValueError(f"round {n}: bad severity for {title!r}")
            if not f.get("fixed") or not f.get("verified_fixed"):
                open_now.append(title)
            seen[title] = seen.get(title, 0) + (0 if f.get("verified_fixed") else 1)
        repeated = [t for t, c in seen.items() if c >= 2]
        if repeated:
            return {"verdict": "escalate", "rounds_used": n,
                    "open": open_now, "repeated": repeated,
                    "next": "same finding survived a fix round — stop "
                            "looping, escalate with the finding and proof"}
        if not open_now:
            return {"verdict": "pass", "rounds_used": n, "open": [],
                    "next": "green + independently reviewed: merge one "
                            "at a time, then verify on the canonical repo"}
        if n >= max_rounds:
            return {"verdict": "escalate", "rounds_used": n,
                    "open": open_now,
                    "next": f"{max_rounds} rounds used with findings open "
                            "— escalate, do not merge"}
    return {"verdict": "continue", "rounds_used": len(rounds),
            "open": open_now,
            "next": f"{author} fixes, {reviewer} re-verifies each finding "
                    f"(round {len(rounds) + 1} of {max_rounds})"}


def run_board(lanes):
    """Parallel-run board: what is running, blocked, done, and next."""
    if not isinstance(lanes, list) or not lanes:
        raise ValueError("need at least one lane")
    states = ("queued", "running", "blocked", "review", "done", "failed")
    by_state = {s: [] for s in states}
    for lane in lanes:
        if not isinstance(lane, dict):
            raise ValueError("every lane must be an object")
        name = str(lane.get("lane") or lane.get("tool") or "").strip()
        state = lane.get("state", "queued")
        if not name:
            raise ValueError("every lane needs a name")
        if state not in states:
            raise ValueError(f"{name}: state must be one of {states}")
        by_state[state].append(name)
    if by_state["blocked"] or by_state["failed"]:
        nxt = ("unblock/fix first: " +
               ", ".join(by_state["blocked"] + by_state["failed"]) +
               " — other lanes keep running, none waits on it")
    elif by_state["review"]:
        nxt = "review " + ", ".join(by_state["review"]) + \
              " independently; merge green one at a time"
    elif by_state["running"]:
        nxt = "let running lanes finish; compare only verified runs"
    elif by_state["queued"]:
        nxt = "start queued lanes up to the parallel limit"
    else:
        nxt = "all lanes done — compare runs and pick the winner by need"
    return {"by_state": by_state,
            "counts": {s: len(v) for s, v in by_state.items()},
            "next": nxt}


def dispatch_tasks(room, actor, room_id, task, start_commit, **kw):
    """Plan + actually dispatch: one board task per harness lane.

    Tasks start Proposed (the Prompt Pyramid gate still decides when a
    lane is buildable/Queued); partners claim from the board as usual.
    The plan rides along so each lane's branch/tools/budget are named.
    """
    plan = plan_dispatch(task, start_commit, **kw)
    created = []
    for lane in plan["lanes"]:
        title = f"[harness:{lane['lane']}] {task}"[:300]
        created.append({"lane": lane["lane"], "branch": lane["branch"],
                        "task": room.create_task(actor, room_id, title,
                                                 status="Proposed")})
    return {**plan, "dispatched_to_room": room_id, "tasks": created,
            "note": "One Proposed board task per lane; attach the Prompt "
                    "Pyramid gate to queue a lane, partners claim and "
                    "run it on its branch. Live partner runs UNVERIFIED "
                    "until a lane reports back verified."}
