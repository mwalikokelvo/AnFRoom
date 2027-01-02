"""Comment on the picture: a render/version review board.

Original code, patterns only from a public study of variant-review
workflows (no code or text copied):

1. Every render/version entry carries factor tags (opening, size,
   length; extra factor names are allowed). A note left on one or
   more versions is scoped by the intersection of their factors:
   only factor name=value pairs shared by every version the note
   applies to stay in scope. A note on versions that share nothing
   is scoped to those exact versions only, and says so.
2. A note is answered with before/after text: what the picture
   showed, and what it shows now. The answer is recorded on the
   note; answering never approves, shares, posts or deletes.
3. Approve, share, post and delete are human-only verbs. An agent
   actor attempting one gets an honest blocked receipt (recorded,
   returned, nothing performed); a human actor performs it and
   gets a performed receipt. The registered agent kind decides,
   never a label in the request body.

State persists in the room database (local). Export is plain JSON.
"""
import json

from .core import _id, _now, _scan

FACTOR_NAMES = ("opening", "size", "length")
HUMAN_ONLY_VERBS = ("approve", "share", "post", "delete")
MAX_TEXT = 2000

SCHEMA = """
CREATE TABLE IF NOT EXISTS picture_versions(
 id TEXT PRIMARY KEY, title TEXT, factors TEXT, state TEXT,
 created_by TEXT, created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS picture_notes(
 id TEXT PRIMARY KEY, version_ids TEXT, scope TEXT, body TEXT,
 author_id TEXT, before_text TEXT, after_text TEXT,
 answered_by TEXT, created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS picture_receipts(
 id TEXT PRIMARY KEY, verb TEXT, version_id TEXT, actor_id TEXT,
 actor_kind TEXT, outcome TEXT, detail TEXT, created INTEGER);
"""


def _ensure(room):
    room.db.executescript(SCHEMA)


def _clean_text(value, what, limit=MAX_TEXT):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{what} is required")
    value = value.strip()
    if len(value) > limit:
        raise ValueError(f"{what} is too long (max {limit} chars)")
    _scan(value)
    return value


def clean_factors(factors):
    """Factor tags as a {name: value} dict; opening/size/length expected."""
    if not isinstance(factors, dict) or not factors:
        raise ValueError("factors are required (opening, size, length)")
    out = {}
    for name, value in factors.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("factor name is required")
        name = name.strip().lower()
        if len(name) > 40:
            raise ValueError("factor name is too long")
        out[name] = _clean_text(value, f"factor {name}", 120)
    if not any(name in out for name in FACTOR_NAMES):
        raise ValueError(
            "at least one of opening, size, length factors is required")
    return out


def scope_intersection(factor_sets):
    """Factor name=value pairs present in every set. Pure; tested."""
    sets = [dict(f) for f in factor_sets]
    if not sets:
        return {}
    common = dict(sets[0])
    for other in sets[1:]:
        common = {k: v for k, v in common.items() if other.get(k) == v}
    return common


def _version_row(room, version_id):
    row = room.db.execute(
        "SELECT * FROM picture_versions WHERE id=?",
        (version_id,)).fetchone()
    if row is None:
        raise ValueError("unknown picture version")
    return row


def _version_dict(row):
    return {"id": row["id"], "title": row["title"],
            "factors": json.loads(row["factors"]),
            "state": row["state"], "created_by": row["created_by"],
            "created": row["created"], "updated": row["updated"]}


def _note_dict(room, row):
    scope = json.loads(row["scope"])
    version_ids = json.loads(row["version_ids"])
    if scope:
        applies = [v["id"] for v in _versions(room)
                   if v["state"] != "deleted" and all(
                       v["factors"].get(k) == val
                       for k, val in scope.items())]
    else:
        applies = list(version_ids)
    return {"id": row["id"], "version_ids": version_ids,
            "scope": scope,
            "scope_label": (", ".join(f"{k}={v}" for k, v in
                                      sorted(scope.items()))
                            if scope else
                            "exact versions only (no shared factor)"),
            "applies_to": applies, "body": row["body"],
            "author_id": row["author_id"],
            "before": row["before_text"], "after": row["after_text"],
            "answered_by": row["answered_by"],
            "answered": bool(row["after_text"]),
            "created": row["created"], "updated": row["updated"]}


def _versions(room, include_deleted=False):
    rows = room.db.execute(
        "SELECT * FROM picture_versions ORDER BY created, id").fetchall()
    out = [_version_dict(r) for r in rows]
    if not include_deleted:
        out = [v for v in out if v["state"] != "deleted"]
    return out


def add_version(room, actor, title, factors):
    _ensure(room)
    title = _clean_text(title, "version title", 200)
    factors = clean_factors(factors)
    vid = _id()
    with room.lock:
        room.db.execute(
            "INSERT INTO picture_versions VALUES(?,?,?,?,?,?,?)",
            (vid, title, json.dumps(factors, sort_keys=True), "open",
             actor["id"], _now(), _now()))
        room.db.commit()
    return _version_dict(_version_row(room, vid))


def add_note(room, actor, version_ids, body):
    """Leave a note on versions; scope = factor intersection."""
    _ensure(room)
    body = _clean_text(body, "note")
    if not isinstance(version_ids, (list, tuple)) or not version_ids:
        raise ValueError("note needs at least one version")
    ids = list(dict.fromkeys(str(v) for v in version_ids))
    versions = [_version_dict(_version_row(room, v)) for v in ids]
    if any(v["state"] == "deleted" for v in versions):
        raise ValueError("cannot note on a deleted version")
    scope = scope_intersection([v["factors"] for v in versions])
    nid = _id()
    with room.lock:
        room.db.execute(
            "INSERT INTO picture_notes VALUES(?,?,?,?,?,?,?,?,?,?)",
            (nid, json.dumps(ids), json.dumps(scope, sort_keys=True),
             body, actor["id"], "", "", "", _now(), _now()))
        room.db.commit()
    row = room.db.execute(
        "SELECT * FROM picture_notes WHERE id=?", (nid,)).fetchone()
    return _note_dict(room, row)


def answer_note(room, actor, note_id, before, after):
    """Answer a note with before/after text. Records only."""
    _ensure(room)
    before = _clean_text(before, "before text")
    after = _clean_text(after, "after text")
    with room.lock:
        cur = room.db.execute(
            "UPDATE picture_notes SET before_text=?, after_text=?,"
            " answered_by=?, updated=? WHERE id=?",
            (before, after, actor["id"], _now(), note_id))
        if cur.rowcount != 1:
            room.db.rollback()
            raise ValueError("unknown picture note")
        room.db.commit()
    row = room.db.execute(
        "SELECT * FROM picture_notes WHERE id=?", (note_id,)).fetchone()
    return _note_dict(room, row)


def gate_action(room, actor, verb, version_id):
    """Approve/share/post/delete: human-only, honest receipt either way.

    An agent actor is blocked and nothing changes; the blocked
    attempt is recorded so the board shows it. A human performs
    the verb: state becomes approved/shared/posted/deleted.
    """
    _ensure(room)
    if verb not in HUMAN_ONLY_VERBS:
        raise ValueError(
            "verb must be one of " + ", ".join(HUMAN_ONLY_VERBS))
    version = _version_dict(_version_row(room, version_id))
    fresh = room._agent(actor["id"])
    kind = fresh.get("kind") or "ai"
    rid = _id()
    if kind != "human":
        detail = (f"{verb} is human-only; agent attempt blocked, "
                  "nothing was performed")
        with room.lock:
            room.db.execute(
                "INSERT INTO picture_receipts VALUES(?,?,?,?,?,?,?,?)",
                (rid, verb, version_id, actor["id"], kind, "blocked",
                 detail, _now()))
            room.db.commit()
        return {"receipt_id": rid, "verb": verb,
                "version_id": version_id, "outcome": "blocked",
                "performed": False, "actor_kind": kind,
                "detail": detail, "version": version}
    state = {"approve": "approved", "share": "shared",
             "post": "posted", "delete": "deleted"}[verb]
    detail = f"{verb} performed by a human; version is now {state}"
    with room.lock:
        room.db.execute(
            "UPDATE picture_versions SET state=?, updated=? WHERE id=?",
            (state, _now(), version_id))
        room.db.execute(
            "INSERT INTO picture_receipts VALUES(?,?,?,?,?,?,?,?)",
            (rid, verb, version_id, actor["id"], kind, "performed",
             detail, _now()))
        room.db.commit()
    return {"receipt_id": rid, "verb": verb, "version_id": version_id,
            "outcome": "performed", "performed": True,
            "actor_kind": kind, "detail": detail,
            "version": _version_dict(_version_row(room, version_id))}


def snapshot(room, actor):
    _ensure(room)
    notes = [_note_dict(room, r) for r in room.db.execute(
        "SELECT * FROM picture_notes ORDER BY created, id").fetchall()]
    receipts = [dict(r) for r in room.db.execute(
        "SELECT * FROM picture_receipts ORDER BY created, id").fetchall()]
    return {"versions": _versions(room), "notes": notes,
            "receipts": receipts,
            "human_only_verbs": list(HUMAN_ONLY_VERBS),
            "factor_names": list(FACTOR_NAMES)}


def export_json(room, actor):
    """The whole review as JSON text (versions, notes, receipts)."""
    data = snapshot(room, actor)
    data = {"kind": "picture-review", "signature": "AnF", **data}
    return {"json": json.dumps(data, indent=2, sort_keys=True),
            "versions": len(data["versions"]),
            "notes": len(data["notes"]),
            "receipts": len(data["receipts"])}
