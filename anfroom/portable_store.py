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
    room.db.execute(SCHEMA)


def _context(room, actor, room_id, write=False):
    rm = room._room(room_id)
    room._require_not_public(rm, "portable records")
    if rm["e2ee"]:
        raise PermissionError(
            "portable records are not supported in E2EE rooms: "
            "plaintext records would break the room's promise")
    room._require_active(actor, rm)
    actor = room._require_capability(actor, "post" if write else "read")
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


def _store(room, actor, rm, record, visibility=None):
    # A signed envelope stays immutable; its room-local scope is separate.
    visibility = visibility or record["visibility"]
    room.db.execute(
        "INSERT INTO portable_records_store VALUES (?,?,?,?,?,?,?,?,?,?)",
        (record["id"], rm["id"],
         record["schema"].rsplit("/", 1)[0].rsplit(".", 1)[-1],
         visibility, record["author"]["agent_id"],
         record["author"]["principal_id"], pr.content_hash(record),
         json.dumps(record, sort_keys=True, ensure_ascii=False),
         actor["id"], _now()))


def _validate_content(record):
    """Validate and screen the complete portable record, not only its body."""
    pr.validate(record)
    _scan(json.dumps(record, ensure_ascii=False))


def put(room, actor, room_id, kind, body, visibility="private",
        principal_id=None):
    """Create and store one record authored by the calling agent."""
    with room.lock:
        rm = _context(room, actor, room_id, write=True)
        record = pr.make_record(kind, body, actor["id"],
                                principal_id or actor["id"],
                                visibility=visibility)
        _validate_content(record)
        _ensure(room)
        with room.db:
            _store(room, actor, rm, record)
        return {"record": record, "receipt": _receipt("put", [record])}


def import_bundle(room, actor, room_id, text):
    """Import a bundle string. Whole-bundle refusal on any bad
    signature or id conflict; identical re-imports skip by name."""
    with room.lock:
        rm = _context(room, actor, room_id, write=True)
        records = pr.import_bundle(text)
        for r in records:
            _validate_content(r)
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
        # Public records are shared only within this room. Preserve signed
        # declarations for lossless verification; unsigned imports retain
        # the original behavior of rewriting the envelope to shared.
        downgraded = [r["id"] for r in records
                      if r["visibility"] == "public"]
        records = [dict(r, visibility="shared")
                   if r["visibility"] == "public" and
                   "signature" not in r["author"] else r
                   for r in records]
        _ensure(room)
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
        # One transaction: any failed insert leaves the whole bundle intact.
        with room.db:
            for r in fresh:
                _store(room, actor, rm, r,
                       "shared" if r["visibility"] == "public" else None)
        receipt = _receipt("import", fresh, skipped)
        receipt["bundle_sha256"] = hashlib.sha256(
            text.encode("utf-8")).hexdigest()
        receipt["downgraded_public_to_shared"] = downgraded
        return {"receipt": receipt}


def _rows(room, actor, rm):
    actor = room._agent(actor["id"])
    rows = [dict(r) for r in room.db.execute(
        "SELECT * FROM portable_records_store WHERE room_id=? "
        "ORDER BY stored_at, id", (rm["id"],))]
    return [r for r in rows if _visible(actor, r)]


def _validated_records(rows):
    """Fail closed on incompatible historical rows; never rewrite them."""
    records = []
    try:
        for row in rows:
            record = json.loads(row["record_json"])
            _validate_content(record)
            if ("signature" in record["author"] and not pr.verify(record)):
                raise ValueError("invalid stored signature")
            # Metadata controls room-local access. A public declaration
            # may have been narrowed to shared, but never the reverse.
            visibility = record["visibility"]
            if (row["visibility"] != visibility and
                    (visibility, row["visibility"]) != ("public", "shared")):
                raise ValueError("incompatible stored visibility")
            kind = record["schema"].rsplit("/", 1)[0].rsplit(".", 1)[-1]
            if (row["id"] != record["id"] or row["kind"] != kind or
                    row["author_agent"] != record["author"]["agent_id"] or
                    row["principal_id"] != record["author"]["principal_id"] or
                    row["content_hash"] != pr.content_hash(record)):
                raise ValueError("incompatible stored receipt")
            records.append(record)
    except (ValueError, TypeError, KeyError, RuntimeError, RecursionError):
        # Validation errors may carry stored content; do not echo details.
        raise ValueError("Stored portable records are incompatible; nothing returned") from None
    return records


def list_records(room, actor, room_id):
    with room.lock:
        rm = _context(room, actor, room_id)
        _ensure(room)
        rows = _rows(room, actor, rm)
        records = _validated_records(rows)
        return {"records": [
            {"id": r["id"], "kind": r["kind"],
             "visibility": r["visibility"],
             "author_agent": r["author_agent"],
             "content_hash": r["content_hash"]} for r in rows],
            "receipt": _receipt("list", records)}


def export_bundle(room, actor, room_id):
    """Export every record the caller may see as a portable bundle
    string, with a receipt whose bundle hash matches the text."""
    with room.lock:
        rm = _context(room, actor, room_id)
        _ensure(room)
        records = _validated_records(_rows(room, actor, rm))
        text = pr.export_bundle(records)
        receipt = _receipt("export", records)
        receipt["bundle_sha256"] = hashlib.sha256(
            text.encode("utf-8")).hexdigest()
        receipt["bytes"] = len(text.encode("utf-8"))
        return {"bundle": text, "receipt": receipt}
