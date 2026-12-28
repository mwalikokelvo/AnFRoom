"""Factory drift gates: human opinion injected along the process.

Owner direction (Dec 28 2026): full automation leaves no room, time
or space for human opinion during the process; off a little becomes
off a lot, then restart. Gate every stage -- slow down to go faster.
Opinion injection along the process makes a better product.

Rules enforced in code, not claimed in prose:
- Per factory stage (plan/build/review/fix/proof/land) intended vs
  actual is measured: numeric drift score 0-100 and band
  on-track (<20) / drifting (20-49) / off-course (>=50), computed
  from declared intent items vs actual artifact items plus finding
  severities. Declaring no intent for a stage is refused -- an empty
  intent cannot game the meter to zero.
- A gate that opens puts ONE opinion request in the needs-you queue.
  All waiting requests across jobs are batched as one numbered
  decision list (no partial drip). Only the drifted stage's forward
  step waits: other stages and other jobs keep moving (safe parallel
  work), proven by drift_advance refusing only the waiting stage.
- Early-correction vs restart cost math is shown in every receipt:
  stage index, drift, estimated rework units now vs at the end.
  Units are a labelled estimate (10 units/stage scaled by drift),
  never presented as measured time.
- Gate presets: every_stage / drift_threshold / danger_only / off.
  Off needs owner permission: an agent may only tighten gates,
  never loosen or disable them (self-improve rule). Danger flags
  pause for the owner under every preset, off included -- labelled
  in the panel, never silent.
- Opinion injection receipts: owner opinion recorded, course change
  actually applied (correct_course = stage redo from that stage,
  update_intent = intent replaced, accept_drift = actual becomes
  intent with the accepted score kept), receipt in the job export.
- factory.py stays sole writer of factory_jobs; this module writes
  only its own drift_* tables and factory reads its summary.
  The factory still never merges; land here means the job may face
  verify/Gate/owner, not that anything shipped.

Honest scope: drift is computed from declared intent/actual item
lists and recorded findings -- it measures what was declared, it
does not inspect code or call any external AI. Device UNVERIFIED.
"""
import json, math

from .core import _id, _now, _scan

STAGES = ("plan", "build", "review", "fix", "proof", "land")
PRESETS = ("every_stage", "drift_threshold", "danger_only", "off")
_STRICTNESS = {"off": 0, "danger_only": 1, "drift_threshold": 2,
               "every_stage": 3}
DEFAULT_PRESET = "drift_threshold"
# Gate opens once the band leaves on-track (band_for: drifting
# starts at 20); 30 let a check missing 1 of 3 intended items
# (score 23, drifting) pass without an opinion slot.
DEFAULT_THRESHOLD = 20
DANGER_FLAGS = {"destructive", "irreversible", "security_weakening",
                "data_loss_risk", "spending", "release", "public",
                "secrets", "access"}
OPINION_ACTIONS = ("correct_course", "update_intent", "accept_drift")
UNITS_PER_STAGE = 10

SCHEMA = """
CREATE TABLE IF NOT EXISTS drift_state(
 id INTEGER PRIMARY KEY CHECK(id=1), preset TEXT, threshold INTEGER,
 updated INTEGER, updated_by TEXT);
CREATE TABLE IF NOT EXISTS drift_jobs(
 task_id TEXT PRIMARY KEY, intent TEXT, current_stage TEXT,
 synthetic INTEGER DEFAULT 0, created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS drift_checks(
 id TEXT PRIMARY KEY, task_id TEXT, stage TEXT, intended TEXT,
 actual TEXT, findings TEXT, drift_score INTEGER, band TEXT,
 danger TEXT, gate_open INTEGER, state TEXT, cost TEXT,
 created INTEGER, decided INTEGER);
CREATE TABLE IF NOT EXISTS drift_opinions(
 id TEXT PRIMARY KEY, check_id TEXT, task_id TEXT, stage TEXT,
 action TEXT, opinion TEXT, applied TEXT, receipt TEXT,
 decided_by TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS drift_ledger(
 seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, event TEXT,
 actor_id TEXT, detail TEXT, created INTEGER);
CREATE TRIGGER IF NOT EXISTS drift_ledger_no_update
 BEFORE UPDATE ON drift_ledger
 BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END;
CREATE TRIGGER IF NOT EXISTS drift_ledger_no_delete
 BEFORE DELETE ON drift_ledger
 BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END;
"""


def _ensure(room):
    room.db.executescript(SCHEMA)
    room.db.execute(
        "INSERT OR IGNORE INTO drift_state(id,preset,threshold,"
        "updated,updated_by) VALUES(1,?,?,?,?)",
        (DEFAULT_PRESET, DEFAULT_THRESHOLD, _now(), "buildup-default"))
    room.db.commit()


def _ledger(room, task_id, event, actor_id, detail):
    room.db.execute(
        "INSERT INTO drift_ledger(task_id,event,actor_id,detail,"
        "created) VALUES(?,?,?,?,?)",
        (task_id, event, actor_id,
         json.dumps(detail, sort_keys=True)[:2000], _now()))
    room.db.commit()


def _preset(room):
    _ensure(room)
    r = room.db.execute("SELECT preset,threshold FROM drift_state "
                        "WHERE id=1").fetchone()
    return r[0], r[1]


def band_for(score):
    if score < 20:
        return "on-track"
    if score < 50:
        return "drifting"
    return "off-course"


def cost_math(stage, drift_score):
    """Early correction vs restart-at-end, labelled estimate."""
    idx = STAGES.index(stage)
    frac = drift_score / 100.0
    now = math.ceil(UNITS_PER_STAGE * (idx + 1) * frac)
    at_end = math.ceil(UNITS_PER_STAGE * len(STAGES) * frac)
    return {"stage": stage, "stage_index": idx,
            "stages_total": len(STAGES), "drift_score": drift_score,
            "rework_units_now": now,
            "rework_units_at_end": at_end,
            "restart_units": UNITS_PER_STAGE * len(STAGES),
            "units_saved_by_correcting_now": at_end - now,
            "formula": "estimate: 10 units/stage x stages touched "
                       "x drift/100; correcting at stage i touches "
                       "i+1 stages, at the end all 6. Estimate, "
                       "not measured time."}


def _items(value, what, lo=0, hi=24):
    if value is None:
        value = []
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{what} must be a list of short strings")
    out = []
    for item in value:
        if not isinstance(item, str) or not item.strip() \
                or len(item.strip()) > 300:
            raise ValueError(f"{what}: each item 1-300 chars")
        out.append(item.strip())
    if not lo <= len(out) <= hi:
        raise ValueError(f"{what}: {lo}-{hi} items")
    if len(set(out)) != len(out):
        raise ValueError(f"{what}: duplicates refused")
    _scan(json.dumps(out))
    return out


def _findings(value):
    if value is None:
        value = []
    if not isinstance(value, (list, tuple)) or len(value) > 20:
        raise ValueError("findings must be a list of at most 20")
    out = []
    for f in value:
        if isinstance(f, str):
            f = {"severity": 3, "title": f}
        if not isinstance(f, dict) or set(f) - {"severity", "title"}:
            raise ValueError("finding is text or {severity,title}")
        sev = f.get("severity")
        title = str(f.get("title") or "").strip()
        if not isinstance(sev, int) or isinstance(sev, bool) \
                or not 1 <= sev <= 5 or not title or len(title) > 500:
            raise ValueError("finding severity 1-5 and title 1-500")
        _scan(title)
        out.append({"severity": sev, "title": title})
    return sorted(out, key=lambda x: -x["severity"])


def _factory_job(room, task_id):
    if not room.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND "
            "name='factory_jobs'").fetchone():
        return None
    r = room.db.execute("SELECT task_id,builder_id,state FROM "
                        "factory_jobs WHERE task_id=?",
                        (task_id,)).fetchone()
    return dict(r) if r else None


def _drift_job(room, task_id):
    _ensure(room)
    r = room.db.execute("SELECT * FROM drift_jobs WHERE task_id=?",
                        (task_id,)).fetchone()
    if not r:
        raise ValueError("no drift intent declared for this task; "
                         "drift_declare first")
    d = dict(r)
    d["intent"] = json.loads(d["intent"])
    return d


def _require_builder_or_owner(room, actor, task_id):
    job = _factory_job(room, task_id)
    if job is None:
        raise ValueError("no factory job for this task; drift gates "
                         "attach to factory jobs")
    agent = room._agent(actor["id"])
    if agent["role"] != "owner" and actor["id"] != job["builder_id"]:
        raise PermissionError("only the builder or the owner drives "
                              "this job's drift gates")
    return job


def set_preset(room, actor, preset, threshold=None):
    """Owner sets any preset. An agent may only tighten, never
    loosen or disable -- off needs owner permission."""
    _ensure(room)
    preset = str(preset or "").strip().lower()
    if preset not in PRESETS:
        raise ValueError(f"preset is one of {list(PRESETS)}")
    cur, cur_threshold = _preset(room)
    if threshold is None:
        threshold = cur_threshold
    if not isinstance(threshold, int) or isinstance(threshold, bool) \
            or not 1 <= threshold <= 100:
        raise ValueError("threshold is an integer 1-100")
    agent = room._agent(actor["id"])
    if agent["role"] != "owner":
        loosens = _STRICTNESS[preset] < _STRICTNESS[cur] or \
            (preset == cur == "drift_threshold"
             and threshold > cur_threshold)
        if loosens or preset == "off":
            _ledger(room, None, "preset_loosen_refused", actor["id"],
                    {"from": cur, "to": preset,
                     "reason": "gates cannot be loosened or disabled "
                               "without owner permission"})
            raise PermissionError(
                "drift gates cannot be loosened or turned off "
                "without owner permission; the request was "
                "ledgered and nothing changed")
    room.db.execute(
        "UPDATE drift_state SET preset=?,threshold=?,updated=?,"
        "updated_by=? WHERE id=1",
        (preset, threshold, _now(), actor["id"]))
    room.db.commit()
    _ledger(room, None, "preset_set", actor["id"],
            {"from": cur, "to": preset, "threshold": threshold})
    if agent["role"] != "owner":
        # Tightening receipt only: status() is owner-only (jobs +
        # needs-you), and returning it made an allowed tighten
        # raise PermissionError after the preset already changed.
        return {"preset": preset, "threshold": threshold,
                "presets": list(PRESETS), "stages": list(STAGES),
                "label": "preset tightened; owner status unchanged"}
    return status(room, actor)


def declare(room, actor, task_id, intent, _synthetic=False):
    """Declare intended items per stage. Every named stage needs at
    least one intended item; unknown stages refused."""
    _ensure(room)
    if not _synthetic:
        _require_builder_or_owner(room, actor, task_id)
    if not isinstance(intent, dict) or not intent:
        raise ValueError("intent: {stage: [intended items]}")
    if _waiting(room, task_id):
        raise PermissionError(
            "a drift gate is waiting for owner opinion on this "
            "job; intent cannot be rewritten around it")
    clean = {}
    for stage, items in intent.items():
        stage = str(stage).strip().lower()
        if stage not in STAGES:
            raise ValueError(f"unknown stage {stage}; "
                             f"stages: {list(STAGES)}")
        clean[stage] = _items(items, f"intent[{stage}]", lo=1)
    first = min(clean, key=STAGES.index)
    room.db.execute(
        "INSERT INTO drift_jobs(task_id,intent,current_stage,"
        "synthetic,created,updated) VALUES(?,?,?,?,?,?) "
        "ON CONFLICT(task_id) DO UPDATE SET intent=excluded.intent,"
        "updated=excluded.updated",
        (task_id, json.dumps(clean), first, 1 if _synthetic else 0,
         _now(), _now()))
    room.db.commit()
    _ledger(room, task_id, "intent_declared", actor["id"],
            {"stages": sorted(clean, key=STAGES.index),
             "synthetic": bool(_synthetic)})
    return summary(room, task_id)


def _gate_opens(preset, threshold, score, danger):
    if danger:
        return True, "danger pauses for the owner under every preset"
    if preset == "every_stage":
        return True, "preset every_stage: opinion slot at each stage"
    if preset == "drift_threshold":
        return (score >= threshold,
                f"preset drift_threshold: score {score} vs "
                f"threshold {threshold}")
    if preset == "danger_only":
        return False, "preset danger_only: no danger flagged"
    return False, "preset off (owner permission): drift gate off, " \
                  "danger would still pause"


def check(room, actor, task_id, stage, actual, findings=None,
          danger_flags=None, _synthetic=False):
    """Measure intended vs actual at one stage; open the opinion
    gate when the preset says so. Only this stage then waits."""
    _ensure(room)
    if not _synthetic:
        _require_builder_or_owner(room, actor, task_id)
    stage = str(stage or "").strip().lower()
    if stage not in STAGES:
        raise ValueError(f"stage is one of {list(STAGES)}")
    job = _drift_job(room, task_id)
    intended = job["intent"].get(stage)
    if not intended:
        raise ValueError(f"no intent declared for stage {stage}; "
                         "declare it before checking (empty intent "
                         "cannot read as on-track)")
    actual = _items(actual, "actual")
    findings = _findings(findings)
    danger = sorted({str(f).strip().lower()
                     for f in (danger_flags or [])})
    unknown = set(danger) - DANGER_FLAGS
    if unknown:
        raise ValueError(f"unknown danger flags {sorted(unknown)}; "
                         f"known: {sorted(DANGER_FLAGS)}")
    missing = [i for i in intended if i not in actual]
    extra = [a for a in actual if a not in intended]
    coverage = 100.0 * (len(missing) + len(extra)) / \
        (len(intended) + len(extra))
    finding_points = min(40, sum(f["severity"] * 4 for f in findings))
    score = min(100, round(coverage * 0.7 + finding_points))
    band = band_for(score)
    preset, threshold = _preset(room)
    opens, why = _gate_opens(preset, threshold, score, danger)
    # A waiting gate cannot be rechecked away: the owner opinion
    # slot is the point. Opinion first (correct_course / "
    # update_intent), then recheck. Other stages/jobs unaffected.
    waiting = [c for c in _waiting(room, task_id)
               if c["stage"] == stage]
    if waiting:
        raise PermissionError(
            f"stage {stage} gate is waiting for owner opinion "
            f"(check {waiting[0]['id']}); opinion first, then "
            "recheck -- the gate cannot be rechecked away")
    check_id = _id()
    cost = cost_math(stage, score)
    state = "waiting_opinion" if opens else "passed"
    room.db.execute(
        "INSERT INTO drift_checks(id,task_id,stage,intended,actual,"
        "findings,drift_score,band,danger,gate_open,state,cost,"
        "created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (check_id, task_id, stage, json.dumps(intended),
         json.dumps(actual), json.dumps(findings), score, band,
         json.dumps(danger), 1 if opens else 0, state,
         json.dumps(cost), _now()))
    room.db.commit()
    _ledger(room, task_id, "stage_checked", actor["id"],
            {"check_id": check_id, "stage": stage, "score": score,
             "band": band, "gate_open": opens, "why": why})
    return {"check_id": check_id, "task_id": task_id, "stage": stage,
            "intended": intended, "actual": actual,
            "missing": missing, "extra": extra,
            "findings": findings, "drift_score": score, "band": band,
            "danger": danger, "gate_open": opens, "gate_why": why,
            "state": state, "preset": preset, "threshold": threshold,
            "cost": cost,
            "forward_step": ("waiting for owner opinion; only this "
                             "stage waits, safe parallel work "
                             "continues" if opens else
                             "clear to advance this stage")}


def _waiting(room, task_id=None):
    _ensure(room)
    q = ("SELECT * FROM drift_checks WHERE state='waiting_opinion'")
    args = []
    if task_id:
        q += " AND task_id=?"; args.append(task_id)
    out = []
    for r in room.db.execute(q + " ORDER BY created, id", args):
        d = dict(r)
        for k in ("intended", "actual", "findings", "danger", "cost"):
            d[k] = json.loads(d[k])
        out.append(d)
    return out


def needs_you(room, actor):
    """ONE batched numbered decision list across all jobs -- the
    owner answers by number, never a partial drip."""
    room._require_owner(actor)
    items = []
    for n, c in enumerate(_waiting(room), 1):
        missing = [i for i in c["intended"] if i not in c["actual"]]
        extra = [a for a in c["actual"] if a not in c["intended"]]
        items.append({
            "n": n, "check_id": c["id"], "task_id": c["task_id"],
            "stage": c["stage"], "drift_score": c["drift_score"],
            "band": c["band"], "danger": c["danger"],
            "missing": missing, "extra": extra,
            "findings": c["findings"], "cost": c["cost"],
            "question": f"Stage {c['stage']} drifted "
                        f"{c['drift_score']}/100 ({c['band']}): "
                        f"missing {missing or 'none'}, extra "
                        f"{extra or 'none'}. Correct course, update "
                        f"intent, or accept drift?",
            "options": list(OPINION_ACTIONS)})
    return {"count": len(items), "decisions": items,
            "label": "one batched numbered list; answer by number. "
                     "Safe parallel work continues while these "
                     "wait -- only each drifted stage's forward "
                     "step is held."}


def can_advance(room, task_id, stage):
    stage = str(stage or "").strip().lower()
    if stage not in STAGES:
        raise ValueError(f"stage is one of {list(STAGES)}")
    waiting = [c for c in _waiting(room, task_id)
               if c["stage"] == stage]
    return {"task_id": task_id, "stage": stage,
            "can_advance": not waiting,
            "waiting_check_ids": [c["id"] for c in waiting]}


def advance(room, actor, task_id, stage, _synthetic=False):
    """Forward step for one stage. Refused only while that stage
    waits for opinion, or before any check passed/decided it."""
    _ensure(room)
    if not _synthetic:
        _require_builder_or_owner(room, actor, task_id)
    stage = str(stage or "").strip().lower()
    gate = can_advance(room, task_id, stage)
    if not gate["can_advance"]:
        raise PermissionError(
            f"stage {stage} is waiting for owner opinion "
            f"(check {gate['waiting_check_ids'][0]}); only this "
            "stage waits -- other stages and jobs continue")
    row = room.db.execute(
        "SELECT state FROM drift_checks WHERE task_id=? AND stage=? "
        "ORDER BY created DESC, rowid DESC LIMIT 1",
        (task_id, stage)).fetchone()
    if not row or row[0] not in ("passed", "decided"):
        raise ValueError(f"stage {stage} has no passed/decided "
                         "drift check yet; check it first")
    idx = STAGES.index(stage)
    nxt = STAGES[idx + 1] if idx + 1 < len(STAGES) else stage
    room.db.execute(
        "UPDATE drift_jobs SET current_stage=?,updated=? "
        "WHERE task_id=?", (nxt, _now(), task_id))
    room.db.commit()
    _ledger(room, task_id, "stage_advanced", actor["id"],
            {"stage": stage, "next_stage": nxt})
    return {"task_id": task_id, "advanced_from": stage,
            "current_stage": nxt,
            "done": idx + 1 >= len(STAGES)}


def inject_opinion(room, actor, check_id, action, opinion,
                   new_intent=None):
    """Owner opinion, applied -- not just recorded. Receipt kept."""
    _ensure(room)
    room._require_owner(actor)
    action = str(action or "").strip().lower()
    if action not in OPINION_ACTIONS:
        raise ValueError(f"action is one of {list(OPINION_ACTIONS)}")
    opinion = str(opinion or "").strip()
    if not opinion or len(opinion) > 1000:
        raise ValueError("opinion: the owner's words, 1-1000 chars")
    _scan(opinion)
    r = room.db.execute("SELECT * FROM drift_checks WHERE id=?",
                        (check_id,)).fetchone()
    if not r:
        raise ValueError("unknown drift check")
    c = dict(r)
    if c["state"] != "waiting_opinion":
        raise ValueError(f"check is {c['state']}, not waiting for "
                         "opinion; opinion already applied or "
                         "superseded")
    job = _drift_job(room, c["task_id"])
    intent = dict(job["intent"])
    actual = json.loads(c["actual"])
    if action == "correct_course":
        applied = (f"stage {c['stage']} redo: intent unchanged, "
                   "current stage reset to the drifted stage; "
                   "recheck required before advancing")
        room.db.execute(
            "UPDATE drift_jobs SET current_stage=?,updated=? "
            "WHERE task_id=?", (c["stage"], _now(), c["task_id"]))
    elif action == "update_intent":
        items = _items(new_intent, "new_intent", lo=1)
        intent[c["stage"]] = items
        applied = f"intent for stage {c['stage']} replaced with " \
                  f"{items}; recheck required before advancing"
        room.db.execute(
            "UPDATE drift_jobs SET intent=?,current_stage=?,"
            "updated=? WHERE task_id=?",
            (json.dumps(intent), c["stage"], _now(), c["task_id"]))
    else:  # accept_drift
        if not actual:
            raise ValueError("accept_drift with empty actual would "
                             "erase intent; use update_intent with "
                             "the new intended items instead")
        intent[c["stage"]] = actual
        applied = (f"drift {c['drift_score']}/100 accepted by "
                   f"owner; actual {actual} is now the intent for "
                   f"stage {c['stage']}, accepted score kept on "
                   "the receipt")
        room.db.execute(
            "UPDATE drift_jobs SET intent=?,updated=? "
            "WHERE task_id=?",
            (json.dumps(intent), _now(), c["task_id"]))
    # correct_course/update_intent need a fresh check before the
    # stage may advance; accept_drift decides this check outright.
    new_state = "decided" if action == "accept_drift" else "decided"
    room.db.execute(
        "UPDATE drift_checks SET state=?,decided=? WHERE id=?",
        (new_state, _now(), check_id))
    if action != "accept_drift":
        # Mark decided-but-redo: advance() requires passed/decided,
        # so record a redo marker the advance check honours.
        room.db.execute(
            "UPDATE drift_checks SET state='redo' WHERE id=?",
            (check_id,))
    cost = json.loads(c["cost"])
    receipt = {"check_id": check_id, "task_id": c["task_id"],
               "stage": c["stage"], "drift_score": c["drift_score"],
               "band": c["band"], "action": action,
               "opinion": opinion, "applied": applied,
               "cost": cost, "decided_by": actor["id"],
               "recheck_required": action != "accept_drift"}
    room.db.execute(
        "INSERT INTO drift_opinions(id,check_id,task_id,stage,"
        "action,opinion,applied,receipt,decided_by,created) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (_id(), check_id, c["task_id"], c["stage"], action, opinion,
         applied, json.dumps(receipt), actor["id"], _now()))
    room.db.commit()
    _ledger(room, c["task_id"], "opinion_injected", actor["id"],
            {"check_id": check_id, "action": action,
             "stage": c["stage"]})
    return receipt


def summary(room, task_id):
    _ensure(room)
    preset, threshold = _preset(room)
    r = room.db.execute("SELECT * FROM drift_jobs WHERE task_id=?",
                        (task_id,)).fetchone()
    if not r:
        return {"declared": False, "preset": preset,
                "threshold": threshold, "stages": {},
                "waiting": [], "opinions": [],
                "label": "no drift intent declared for this job"}
    job = dict(r)
    intent = json.loads(job["intent"])
    stages = {}
    for stage in STAGES:
        row = room.db.execute(
            "SELECT * FROM drift_checks WHERE task_id=? AND stage=? "
            "ORDER BY created DESC, rowid DESC LIMIT 1",
            (task_id, stage)).fetchone()
        if row:
            d = dict(row)
            stages[stage] = {
                "drift_score": d["drift_score"], "band": d["band"],
                "state": d["state"], "check_id": d["id"],
                "cost": json.loads(d["cost"]),
                "can_advance": d["state"] in ("passed", "decided")}
        elif stage in intent:
            stages[stage] = {"drift_score": None, "band": "unchecked",
                             "state": "unchecked", "check_id": None,
                             "cost": None, "can_advance": False}
    opinions = [json.loads(x[0]) for x in room.db.execute(
        "SELECT receipt FROM drift_opinions WHERE task_id=? "
        "ORDER BY created, rowid", (task_id,))]
    return {"declared": True, "preset": preset,
            "threshold": threshold, "intent": intent,
            "current_stage": job["current_stage"],
            "synthetic": bool(job["synthetic"]), "stages": stages,
            "waiting": [c["id"] for c in _waiting(room, task_id)],
            "opinions": opinions,
            "label": "drift from declared intent vs actual; "
                     "estimate units, not measured time"}


def status(room, actor):
    _ensure(room)
    room._require_owner(actor)
    preset, threshold = _preset(room)
    jobs = [summary(room, r[0]) | {"task_id": r[0]}
            for r in room.db.execute(
                "SELECT task_id FROM drift_jobs ORDER BY updated "
                "DESC LIMIT 100")]
    return {"preset": preset, "threshold": threshold,
            "presets": list(PRESETS), "stages": list(STAGES),
            "needs_you": needs_you(room, actor), "jobs": jobs,
            "label": "gate every stage, slow down to go faster; "
                     "off needs owner permission and danger still "
                     "pauses. Drift measures declared intent vs "
                     "actual -- no code inspection, no external AI. "
                     "Device UNVERIFIED."}


def export_lines(room, task_id):
    s = summary(room, task_id)
    if not s["declared"]:
        return []
    lines = ["", "## Drift gates (opinion along the process)", "",
             f"- Preset {s['preset']} (threshold {s['threshold']}) "
             f"· current stage {s['current_stage']}"]
    for stage in STAGES:
        st = s["stages"].get(stage)
        if st:
            lines.append(
                f"- {stage}: drift {st['drift_score']} "
                f"({st['band']}) · {st['state']}")
            if st["cost"]:
                c = st["cost"]
                lines.append(
                    f"  - cost estimate: rework now "
                    f"{c['rework_units_now']} units vs at end "
                    f"{c['rework_units_at_end']} (saved "
                    f"{c['units_saved_by_correcting_now']})")
    for o in s["opinions"]:
        lines.append(
            f"- Opinion receipt [{o['check_id']}] stage "
            f"{o['stage']} drift {o['drift_score']} "
            f"({o['band']}): owner said \"{o['opinion']}\" -> "
            f"{o['action']}: {o['applied']}")
    return lines


def synthetic_proof(room, actor):
    """Seeded job drifts at stage 2 (build); gate catches it, safe
    parallel work continues, owner opinion corrects course, cost
    saved vs restart-at-end shown. Labelled synthetic throughout."""
    room._require_owner(actor)
    _ensure(room)
    preset, threshold = _preset(room)
    tid = "synthetic-drift-" + _id()[:8]
    other = "synthetic-drift-other-" + _id()[:8]
    intent = {"plan": ["spec", "criteria"],
              "build": ["parser", "tests", "docs"],
              "review": ["hostile review"],
              "fix": ["weakest fixed"], "proof": ["tests pass"],
              "land": ["pr merged"]}
    declare(room, actor, tid, intent, _synthetic=True)
    declare(room, actor, other, {"plan": ["spec"]}, _synthetic=True)
    plan = check(room, actor, tid, "plan", ["spec", "criteria"],
                 _synthetic=True)
    # every_stage preset would hold even an on-track plan; the
    # proof answers that slot too, so it works under any preset.
    if plan["gate_open"]:
        inject_opinion(room, actor, plan["check_id"],
                       "accept_drift", "plan matches intent; proceed")
    advance(room, actor, tid, "plan", _synthetic=True)
    drifted = check(
        room, actor, tid, "build", ["parser", "shiny-ui"],
        findings=[{"severity": 5,
                   "title": "tests and docs missing, UI added "
                            "instead"}],
        _synthetic=True)
    if not drifted["gate_open"]:
        raise ValueError(
            "synthetic drift did not open the gate under preset "
            f"{preset}; proof cannot claim a catch that did not "
            "happen (danger_only/off need owner preset change)")
    held = can_advance(room, tid, "build")
    # Safe parallel work: another job advances while build waits.
    check(room, actor, other, "plan", ["spec"], _synthetic=True)
    parallel = advance(room, actor, other, "plan", _synthetic=True)
    queue = needs_you(room, actor)
    receipt = inject_opinion(
        room, actor, drifted["check_id"], "correct_course",
        "tests and docs were the point; drop the UI, redo build")
    fixed = check(room, actor, tid, "build",
                  ["parser", "tests", "docs"], _synthetic=True)
    if fixed["gate_open"]:
        inject_opinion(room, actor, fixed["check_id"],
                       "accept_drift", "build back on intent")
    advanced = advance(room, actor, tid, "build", _synthetic=True)
    _ledger(room, tid, "synthetic_proof", actor["id"],
            {"drift_score": drifted["drift_score"]})
    return {"synthetic": True, "task_id": tid,
            "preset": preset, "threshold": threshold,
            "drifted_stage": "build", "stage_index": 1,
            "drift_score": drifted["drift_score"],
            "band": drifted["band"], "gate_caught": True,
            "held": held, "parallel_job_advanced": parallel,
            "needs_you_count_at_gate": queue["count"],
            "opinion_receipt": receipt,
            "recheck_score": fixed["drift_score"],
            "advanced_after_correction": advanced,
            "cost": drifted["cost"],
            "note": "synthetic seeded job, labelled; drift from "
                    "declared intent vs actual, cost units are an "
                    "estimate. Device UNVERIFIED."}
