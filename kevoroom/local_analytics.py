"""Consent-first LOCAL analytics (Dec 27 2026). Original, patterns only.

What this is: an on-device event log, ordered funnel math, local
feature-flag evaluation with deterministic percentage rollout, a
local error log, and a local survey-response record -- computed and
stored only in this room's own SQLite database.

What this is NOT, labelled plainly:
- No third-party tracker, SDK, pixel or beacon. Nothing here makes a
  network request of any kind; this module imports no networking
  code at all, and a test enforces that.
- No screen/session recording and no playback of what a person did
  on screen. That is deliberately NOT built: recording a private
  room to watch it back is the opposite of this app's promise, and
  masking is a whack-a-mole game that still leaks URLs, attributes
  and timing. Event names the owner chose to record are enough.
- No autocapture. Nothing is recorded because a page loaded, a
  button was clicked, or a flag was evaluated. Only an explicit
  capture call, after explicit opt-in, records anything.
- No identity stitching, no person profiles, no IP address, no user
  agent, no fingerprint. A subject is the authenticated actor's own
  id; a client can never supply someone else's id to track them.

Consent contract (the whole point):
- Default OFF. Before opt-in, capture / error / survey calls are
  dropped and store nothing -- not even an audit row.
- Opt-in is per actor, explicit, and revocable at any time.
- Revoke deletes that actor's events, errors and survey responses
  in the same call, then records only the bare fact "consent: off"
  so the choice itself is remembered.
- Flag evaluation is pure local computation: it stores nothing and
  sends nothing, with or without consent, so checking a flag can
  never become a tracking signal.
- Export returns only the caller's own rows. Delete wipes only the
  caller's own rows. Flag definitions are owner-managed; nobody
  else's data is readable here, owner included -- aggregates are
  counts, never another actor's raw rows.
"""
import hashlib, json, math, re

from .core import _id, _now, _scan

MAX_EVENTS_PER_SUBJECT = 10000
MAX_PROPS = 12
_EVENT_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_FLAG_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
# Property keys that would turn a count into surveillance. Refused
# outright rather than stored-and-hoped-masked.
_BANNED_PROP_KEYS = {
    "email", "name", "phone", "address", "ip", "ip_address",
    "user_agent", "url", "href", "query", "referrer", "password",
    "token", "secret", "cookie", "device_id", "distinct_id",
    "latitude", "longitude", "location",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS la_consent(subject_id TEXT PRIMARY KEY,
 granted INTEGER DEFAULT 0, updated INTEGER);
CREATE TABLE IF NOT EXISTS la_events(id TEXT PRIMARY KEY,
 subject_id TEXT, seq INTEGER, name TEXT, props TEXT DEFAULT '{}',
 created INTEGER);
CREATE INDEX IF NOT EXISTS idx_la_events_subject
 ON la_events(subject_id, seq);
CREATE TABLE IF NOT EXISTS la_errors(id TEXT PRIMARY KEY,
 subject_id TEXT, fingerprint TEXT, kind TEXT, message TEXT,
 created INTEGER);
CREATE TABLE IF NOT EXISTS la_flags(key TEXT PRIMARY KEY,
 rollout INTEGER DEFAULT 0, enabled INTEGER DEFAULT 1,
 variants TEXT DEFAULT '[]', created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS la_surveys(id TEXT PRIMARY KEY,
 subject_id TEXT, question TEXT, answer TEXT, created INTEGER);
"""

REPLAY_NOT_BUILT = (
    "Screen/session recording is NOT built here, on purpose: this is "
    "a private room, masking still leaks URLs/attributes/timing, and "
    "chosen event names answer the funnel question without watching "
    "anyone. Nothing is recorded on page load or click either.")


def _ensure(room):
    room.db.executescript(SCHEMA)


def _subject(room, actor):
    """The authenticated actor is the only subject anyone can be."""
    agent = room._agent(actor["id"])
    if agent["revoked"]:
        raise PermissionError("agent revoked")
    return agent["id"]


def _require_write_allowed(room, actor):
    check = getattr(room, "_require_active", None)
    if check is not None:
        check(room._agent(actor["id"]))


def _consented(room, subject_id):
    row = room.db.execute(
        "SELECT granted FROM la_consent WHERE subject_id=?",
        (subject_id,)).fetchone()
    return bool(row and row[0])


def consent_state(room, actor):
    _ensure(room)
    sid = _subject(room, actor)
    row = room.db.execute(
        "SELECT granted, updated FROM la_consent WHERE subject_id=?",
        (sid,)).fetchone()
    return {"consent": bool(row and row[0]),
            "default": "off",
            "updated": row[1] if row else None,
            "label": ("ON - local events recorded on this device only"
                      if row and row[0] else
                      "OFF - nothing is recorded"),
            "network": "none: no request is made by this feature",
            "recording": REPLAY_NOT_BUILT}


def consent_set(room, actor, granted):
    """Opt in, or revoke-and-wipe. Revoke deletes in the same call."""
    _ensure(room)
    sid = _subject(room, actor)
    _require_write_allowed(room, actor)
    if not isinstance(granted, bool):
        raise ValueError("granted must be true or false")
    deleted = {"events": 0, "errors": 0, "surveys": 0}
    if not granted:
        for table, key in (("la_events", "events"),
                           ("la_errors", "errors"),
                           ("la_surveys", "surveys")):
            cur = room.db.execute(
                f"DELETE FROM {table} WHERE subject_id=?", (sid,))
            deleted[key] = cur.rowcount
    room.db.execute(
        "INSERT INTO la_consent VALUES(?,?,?) "
        "ON CONFLICT(subject_id) DO UPDATE SET granted=?, updated=?",
        (sid, 1 if granted else 0, _now(), 1 if granted else 0, _now()))
    room.db.commit()
    out = consent_state(room, actor)
    out["deleted_on_revoke"] = deleted
    return out


def _clean_props(props):
    if props is None:
        return {}
    if not isinstance(props, dict) or len(props) > MAX_PROPS:
        raise ValueError(f"props must be an object of at most {MAX_PROPS} keys")
    clean = {}
    for key, value in props.items():
        key = str(key).strip().lower()
        if not _EVENT_RE.match(key):
            raise ValueError(f"bad prop key {key!r}")
        if key in _BANNED_PROP_KEYS:
            raise ValueError(f"prop {key!r} is never recorded here")
        if isinstance(value, bool) or value is None:
            clean[key] = value
        elif isinstance(value, (int, float)):
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("prop values must be finite numbers")
            clean[key] = value
        elif isinstance(value, str) and len(value) <= 120:
            _scan(value)
            clean[key] = value
        else:
            raise ValueError("prop values must be short scalars")
    return clean


def capture(room, actor, name, props=None):
    """Record one chosen event, only after opt-in. Else dropped."""
    _ensure(room)
    sid = _subject(room, actor)
    if not _consented(room, sid):
        return {"recorded": False, "reason": "consent-off",
                "label": "OFF - nothing is recorded"}
    _require_write_allowed(room, actor)
    name = str(name or "").strip().lower()
    if not _EVENT_RE.match(name):
        raise ValueError("event name must be lowercase snake_case, max 64")
    clean = _clean_props(props)
    seq = room.db.execute(
        "SELECT COALESCE(MAX(seq),0)+1 FROM la_events WHERE subject_id=?",
        (sid,)).fetchone()[0]
    eid = _id()
    room.db.execute("INSERT INTO la_events VALUES(?,?,?,?,?,?)",
                    (eid, sid, seq, name, json.dumps(clean), _now()))
    # Bounded local log: prune oldest beyond the cap, never grow forever.
    room.db.execute(
        "DELETE FROM la_events WHERE subject_id=? AND seq <= "
        "(SELECT COALESCE(MAX(seq),0) FROM la_events WHERE subject_id=?) - ?",
        (sid, sid, MAX_EVENTS_PER_SUBJECT))
    room.db.commit()
    return {"recorded": True, "id": eid, "name": name, "seq": seq}


def error_capture(room, actor, kind, message):
    """Local error log, same consent gate. Grouped by fingerprint."""
    _ensure(room)
    sid = _subject(room, actor)
    if not _consented(room, sid):
        return {"recorded": False, "reason": "consent-off"}
    _require_write_allowed(room, actor)
    kind = str(kind or "").strip()[:80]
    message = str(message or "").strip()[:300]
    if not kind or not message:
        raise ValueError("kind and message are required")
    _scan(kind, message)
    # Digits/ids vary per occurrence; normalise so repeats group.
    norm = re.sub(r"[0-9a-f]{8,}|\d+", "#", message.lower())
    fingerprint = hashlib.sha256(
        f"{kind.lower()}|{norm}".encode()).hexdigest()[:16]
    eid = _id()
    room.db.execute("INSERT INTO la_errors VALUES(?,?,?,?,?,?)",
                    (eid, sid, fingerprint, kind, message, _now()))
    room.db.execute(
        "DELETE FROM la_errors WHERE subject_id=? AND rowid NOT IN "
        "(SELECT rowid FROM la_errors WHERE subject_id=? "
        "ORDER BY rowid DESC LIMIT ?)", (sid, sid, MAX_EVENTS_PER_SUBJECT))
    room.db.commit()
    return {"recorded": True, "id": eid, "fingerprint": fingerprint}


def survey_respond(room, actor, question, answer):
    """One local survey answer, same consent gate, nothing sent."""
    _ensure(room)
    sid = _subject(room, actor)
    if not _consented(room, sid):
        return {"recorded": False, "reason": "consent-off"}
    _require_write_allowed(room, actor)
    question = str(question or "").strip()[:200]
    answer = str(answer or "").strip()[:500]
    if not question or not answer:
        raise ValueError("question and answer are required")
    _scan(question, answer)
    rid = _id()
    room.db.execute("INSERT INTO la_surveys VALUES(?,?,?,?,?)",
                    (rid, sid, question, answer, _now()))
    room.db.execute(
        "DELETE FROM la_surveys WHERE subject_id=? AND rowid NOT IN "
        "(SELECT rowid FROM la_surveys WHERE subject_id=? "
        "ORDER BY rowid DESC LIMIT ?)", (sid, sid, MAX_EVENTS_PER_SUBJECT))
    room.db.commit()
    return {"recorded": True, "id": rid}


def funnel(room, actor, steps):
    """Ordered funnel over LOCAL events of consenting subjects.

    A subject counts at step N only if they recorded steps 1..N in
    order (by per-subject sequence). Counts only: the caller never
    receives another subject's rows, and a subject who revoked has
    no rows left to count. The caller must themselves have opted in
    to run it -- no reading analytics you refuse to contribute to
    is not the rule; the rule is simpler: aggregates exist only
    inside the consenting set, so the reader is in that set too.
    """
    _ensure(room)
    sid = _subject(room, actor)
    if not _consented(room, sid):
        return {"consent": False, "steps": [],
                "label": "OFF - opt in to see local funnel counts"}
    if (not isinstance(steps, list) or not 2 <= len(steps) <= 8
            or not all(isinstance(s, str) and _EVENT_RE.match(s.strip().lower())
                       for s in steps)):
        raise ValueError("steps must be 2-8 lowercase snake_case event names")
    steps = [s.strip().lower() for s in steps]
    if len(set(steps)) != len(steps):
        raise ValueError("funnel steps must be distinct")
    rows = room.db.execute(
        "SELECT subject_id, name FROM la_events ORDER BY subject_id, seq"
    ).fetchall()
    reached = [set() for _ in steps]
    progress = {}
    for subject_id, name in rows:
        idx = progress.get(subject_id, 0)
        if idx < len(steps) and name == steps[idx]:
            reached[idx].add(subject_id)
            progress[subject_id] = idx + 1
    out = []
    first = len(reached[0]) if reached else 0
    for i, step in enumerate(steps):
        count = len(reached[i])
        prev = len(reached[i - 1]) if i else count
        out.append({
            "step": step, "subjects": count,
            "from_first_pct": round(100.0 * count / first, 2) if first else 0.0,
            "from_prev_pct": round(100.0 * count / prev, 2) if prev else 0.0,
        })
    return {"consent": True, "steps": out,
            "source": "local events only, consenting subjects only",
            "network": "none"}


def _bucket(flag_key, subject_id):
    """Deterministic 0..9999 bucket. Stable across calls/restarts."""
    digest = hashlib.sha256(f"{flag_key}|{subject_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % 10000


def flag_set(room, actor, key, rollout=0, enabled=True, variants=None):
    """Owner defines a flag. Rollout is whole percent 0..100."""
    room._require_owner(actor)
    _ensure(room)
    key = str(key or "").strip().lower()
    if not _FLAG_RE.match(key):
        raise ValueError("flag key must be lowercase, max 64")
    if isinstance(rollout, bool) or not isinstance(rollout, int) \
            or not 0 <= rollout <= 100:
        raise ValueError("rollout must be an integer percent 0..100")
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false")
    clean_variants = []
    if variants is not None:
        if not isinstance(variants, list) or len(variants) > 4:
            raise ValueError("variants must be a list of at most 4")
        total = 0
        for v in variants:
            if not isinstance(v, dict):
                raise ValueError("each variant is {name, weight}")
            name = str(v.get("name", "")).strip().lower()
            weight = v.get("weight")
            if not _FLAG_RE.match(name) or isinstance(weight, bool) \
                    or not isinstance(weight, int) or not 0 <= weight <= 100:
                raise ValueError("variant needs a name and integer weight 0..100")
            total += weight
            clean_variants.append({"name": name, "weight": weight})
        if clean_variants and total != 100:
            raise ValueError("variant weights must sum to 100")
        if len({v["name"] for v in clean_variants}) != len(clean_variants):
            raise ValueError("variant names must be distinct")
    now = _now()
    room.db.execute(
        "INSERT INTO la_flags VALUES(?,?,?,?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET rollout=?, enabled=?, "
        "variants=?, updated=?",
        (key, rollout, 1 if enabled else 0, json.dumps(clean_variants),
         now, now, rollout, 1 if enabled else 0,
         json.dumps(clean_variants), now))
    room.db.commit()
    return {"key": key, "rollout": rollout, "enabled": enabled,
            "variants": clean_variants}


def flag_evaluate(room, actor, key):
    """Pure local evaluation. Stores nothing, sends nothing, ever.

    Works the same with consent off: checking a flag must never
    become a tracking signal, so this path writes no row at all.
    """
    _ensure(room)
    sid = _subject(room, actor)
    key = str(key or "").strip().lower()
    row = room.db.execute(
        "SELECT rollout, enabled, variants FROM la_flags WHERE key=?",
        (key,)).fetchone()
    if not row:
        return {"key": key, "enabled": False, "reason": "unknown-flag",
                "variant": None, "recorded": False}
    rollout, enabled, variants = row[0], bool(row[1]), json.loads(row[2])
    bucket = _bucket(key, sid)
    on = enabled and bucket < rollout * 100
    variant = None
    if on and variants:
        # Second, independent bucket so variant split does not
        # correlate with the rollout edge.
        vbucket = _bucket(key + ":variant", sid) % 100
        edge = 0
        for v in variants:
            edge += v["weight"]
            if vbucket < edge:
                variant = v["name"]
                break
    return {"key": key, "enabled": on, "variant": variant,
            "rollout": rollout, "recorded": False,
            "source": "evaluated locally, nothing stored or sent"}


def flag_list(room, actor):
    room._require_owner(actor)
    _ensure(room)
    return {"flags": [
        {"key": r[0], "rollout": r[1], "enabled": bool(r[2]),
         "variants": json.loads(r[3])}
        for r in room.db.execute(
            "SELECT key, rollout, enabled, variants FROM la_flags "
            "ORDER BY key")]}


def flag_delete(room, actor, key):
    room._require_owner(actor)
    _ensure(room)
    cur = room.db.execute("DELETE FROM la_flags WHERE key=?",
                          (str(key or "").strip().lower(),))
    room.db.commit()
    return {"deleted": cur.rowcount}


def snapshot(room, actor):
    """Caller's own counts + error groups. Never another's rows."""
    _ensure(room)
    sid = _subject(room, actor)
    state = consent_state(room, actor)
    if not state["consent"]:
        return {"consent": False, "label": state["label"],
                "events": 0, "errors": 0, "surveys": 0,
                "recording": REPLAY_NOT_BUILT, "network": "none"}
    by_name = {r[0]: r[1] for r in room.db.execute(
        "SELECT name, COUNT(*) FROM la_events WHERE subject_id=? "
        "GROUP BY name ORDER BY name", (sid,))}
    error_groups = [
        {"fingerprint": r[0], "kind": r[1], "count": r[2]}
        for r in room.db.execute(
            "SELECT fingerprint, MIN(kind), COUNT(*) FROM la_errors "
            "WHERE subject_id=? GROUP BY fingerprint ORDER BY COUNT(*) DESC",
            (sid,))]
    return {"consent": True, "label": state["label"],
            "events_by_name": by_name,
            "events": sum(by_name.values()),
            "error_groups": error_groups,
            "errors": sum(g["count"] for g in error_groups),
            "surveys": room.db.execute(
                "SELECT COUNT(*) FROM la_surveys WHERE subject_id=?",
                (sid,)).fetchone()[0],
            "recording": REPLAY_NOT_BUILT, "network": "none"}


def export(room, actor):
    """Caller's own rows only, as JSON-ready data with a receipt hash."""
    _ensure(room)
    sid = _subject(room, actor)
    data = {
        "consent": _consented(room, sid),
        "events": [{"name": r[0], "props": json.loads(r[1]),
                    "seq": r[2], "created": r[3]}
                   for r in room.db.execute(
                       "SELECT name, props, seq, created FROM la_events "
                       "WHERE subject_id=? ORDER BY seq", (sid,))],
        "errors": [{"kind": r[0], "message": r[1],
                    "fingerprint": r[2], "created": r[3]}
                   for r in room.db.execute(
                       "SELECT kind, message, fingerprint, created "
                       "FROM la_errors WHERE subject_id=? ORDER BY created",
                       (sid,))],
        "surveys": [{"question": r[0], "answer": r[1], "created": r[2]}
                    for r in room.db.execute(
                        "SELECT question, answer, created FROM la_surveys "
                        "WHERE subject_id=? ORDER BY created", (sid,))],
    }
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    data["sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    data["source"] = "this device only; export goes nowhere by itself"
    return data


def delete(room, actor):
    """Wipe caller's own rows without changing the consent choice."""
    _ensure(room)
    sid = _subject(room, actor)
    deleted = {}
    for table, key in (("la_events", "events"), ("la_errors", "errors"),
                       ("la_surveys", "surveys")):
        cur = room.db.execute(
            f"DELETE FROM {table} WHERE subject_id=?", (sid,))
        deleted[key] = cur.rowcount
    room.db.commit()
    return {"deleted": deleted, "consent_unchanged": _consented(room, sid)}
