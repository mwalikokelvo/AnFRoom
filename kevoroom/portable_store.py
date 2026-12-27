"""Functioning portable-context store: records actually stored,
exported and imported through dispatch, with receipts.

The schema core (portable_records.py) alone was library-only: no
caller, so a user could not export or import anything. This module
is the reachable journey: put a record, export a bundle file,
import it into another room/install, list what is held. Every
operation returns a receipt (counts, per-record content hashes,
bundle SHA-256) so "it worked" is checkable, not claimed.

Rules: private records are visible only to their author agent or a
human owner; import never widens visibility; a signed record whose
signature does not verify is refused whole-bundle; same id with
different content is a conflict refused whole-bundle (never silent
overwrite); same id same content is an idempotent skip, named in
the receipt.
"""
import hashlib
import json

from . import portable_records as pr
from .core import _now, _scan

SCHEMA = """
CREATE TABLE IF NOT EXISTS portable_records_store(
 id TEXT, room_id TEXT, kind TEXT, visibility TEXT,
 author_agent TEXT, principal_id TEXT, content_hash TEXT,
 record_json TEXT, stored_by TEXT, stored_at INTEGER,
 PRIMARY KEY(room_id, id));
"""


def _ensure(room):
    room.db.executescript(SCHEMA)


def _context(room, actor, room_id, write=False):
    rm = room._room(room_id)
    room._require_not_public(rm, "portable records")
    if rm["e2ee"]:
        raise PermissionError(
            "portable records are not supported in E2EE rooms: "
            "plaintext records would break the room's promise")
    room._require_active(actor, rm)
    room._require_member(actor, rm, write=write)
    return rm


def _visible(actor, row):
    if row["visibility"] in ("shared", "public"):
        return True
    if row["author_agent"] == actor["id"]:
        return True
    return actor.get("kind") == "human" and actor.get("role") == "owner"


def _receipt(action, records, skipped=()):
    kinds = {}
    for r in records:
        kind = r["schema"].rsplit("/", 1)[0].rsplit(".", 1)[-1]
        kinds[kind] = kinds.get(kind, 0) + 1
    return {
        "action": action,
        "count": len(records),
        "kinds": kinds,
        "hashes": {r["id"]: pr.content_hash(r) for r in records},
        "skipped": list(skipped),
    }


def _store(room, actor, rm, record):
    room.db.execute(
        "INSERT INTO portable_records_store VALUES (?,?,?,?,?,?,?,?,?,?)",
        (record["id"], rm["id"],
         record["schema"].rsplit("/", 1)[0].rsplit(".", 1)[-1],
         record["visibility"], record["author"]["agent_id"],
         record["author"]["principal_id"], pr.content_hash(record),
         json.dumps(record, sort_keys=True, ensure_ascii=False),
         actor["id"], _now()))
    room.db.commit()


def put(room, actor, room_id, kind, body, visibility="private",
        principal_id=None):
    """Create and store one record authored by the calling agent."""
    _ensure(room)
    rm = _context(room, actor, room_id, write=True)
    record = pr.make_record(kind, body, actor["id"],
                            principal_id or actor["id"],
                            visibility=visibility)
    _store(room, actor, rm, record)
    return {"record": record, "receipt": _receipt("put", [record])}


def import_bundle(room, actor, room_id, text):
    """Import a bundle string. Whole-bundle refusal on any bad
    signature or id conflict; identical re-imports skip by name."""
    _ensure(room)
    rm = _context(room, actor, room_id, write=True)
    records = pr.import_bundle(text)
    for r in records:
        _scan(json.dumps(r["body"], ensure_ascii=False))
        if "signature" in r["author"]:
            try:
                ok = pr.verify(r)
            except RuntimeError as e:
                raise ValueError(
                    f"record {r['id']}: signed but cannot verify "
                    f"here ({e}); bundle refused whole") from e
            if not ok:
                raise ValueError(
                    f"record {r['id']}: signature does not verify; "
                    "bundle refused whole, nothing imported")
    # Import never widens: public lands shared-to-this-room only.
    downgraded = [r["id"] for r in records
                  if r["visibility"] == "public"]
    records = [dict(r, visibility="shared")
               if r["visibility"] == "public" else r
               for r in records]
    existing = {row[0]: row[1] for row in room.db.execute(
        "SELECT id, content_hash FROM portable_records_store "
        "WHERE room_id=?", (rm["id"],))}
    fresh, skipped = [], []
    for r in records:
        h = pr.content_hash(r)
        if r["id"] in existing:
            if existing[r["id"]] == h:
                skipped.append(r["id"])
                continue
            raise ValueError(
                f"record {r['id']}: already stored with different "
                "content; bundle refused whole, nothing overwritten")
        fresh.append(r)
    for r in fresh:
        _store(room, actor, rm, r)
    receipt = _receipt("import", fresh, skipped)
    receipt["bundle_sha256"] = hashlib.sha256(
        text.encode("utf-8")).hexdigest()
    receipt["downgraded_public_to_shared"] = downgraded
    return {"receipt": receipt}


def _rows(room, actor, rm):
    rows = [dict(r) for r in room.db.execute(
        "SELECT * FROM portable_records_store WHERE room_id=? "
        "ORDER BY stored_at, id", (rm["id"],))]
    return [r for r in rows if _visible(actor, r)]


def list_records(room, actor, room_id):
    _ensure(room)
    rm = _context(room, actor, room_id)
    rows = _rows(room, actor, rm)
    return {"records": [
        {"id": r["id"], "kind": r["kind"],
         "visibility": r["visibility"],
         "author_agent": r["author_agent"],
         "content_hash": r["content_hash"]} for r in rows],
        "receipt": _receipt("list", [json.loads(r["record_json"])
                                     for r in rows])}


def export_bundle(room, actor, room_id):
    """Export every record the caller may see as a portable bundle
    string, with a receipt whose bundle hash matches the text."""
    _ensure(room)
    rm = _context(room, actor, room_id)
    records = [json.loads(r["record_json"])
               for r in _rows(room, actor, rm)]
    text = pr.export_bundle(records)
    receipt = _receipt("export", records)
    receipt["bundle_sha256"] = hashlib.sha256(
        text.encode("utf-8")).hexdigest()
    receipt["bytes"] = len(text.encode("utf-8"))
    return {"bundle": text, "receipt": receipt}
