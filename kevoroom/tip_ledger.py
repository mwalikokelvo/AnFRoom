"""Tip + free-entitlement ledger (Dec 27 2026, RevenueCat study lane).

Original local records only. Studied pattern: products -> entitlement
-> offering/paywall. Deliberately inverted here: there is no product,
no offering, and no paywall. Every registered feature is free for
everyone, tipping changes no access, and the code refuses to create
a locked/paid entitlement at all. Tips are voluntary records entered
by the owner (manual or CSV, e.g. copied from the external tip jar);
this module never takes a payment and never claims to.
"""
import csv, datetime, hashlib, io, json, re, sqlite3

from .core import _id, _now, _scan

KOFI_URL = "https://ko-fi.com/alwaysnforever1"
HONEST = ("Tips are voluntary and unlock nothing. Every feature is "
          "free for everyone, tip or no tip. The tip jar opens "
          "externally; no payment happens in this app, and a tip "
          "record here is the owner's own bookkeeping, not a "
          "payment receipt from any processor.")
SEED_FEATURES = [
    ("rooms", "Rooms and messages"), ("tasks_reviews", "Tasks and reviews"),
    ("automation", "Automation and routines"),
    ("open_twins", "Open-twins desks"), ("marketplace", "Marketplace"),
    ("public_rooms", "Public rooms"), ("export", "Export and receipts"),
    ("tip_ledger", "Tip ledger itself"),
]
SOURCES = {"manual", "kofi", "other"}
MAX_CENTS = 100_000_000  # $1M sanity cap; a typo is not a tip
SCHEMA = """
CREATE TABLE IF NOT EXISTS tip_records(id TEXT PRIMARY KEY, supporter TEXT,
 amount_cents INTEGER, currency TEXT, source TEXT, external_ref TEXT DEFAULT '',
 note TEXT DEFAULT '', thanks_opt_in INTEGER DEFAULT 0, occurred TEXT,
 fingerprint TEXT UNIQUE, created INTEGER);
CREATE TABLE IF NOT EXISTS tip_features(id TEXT PRIMARY KEY, name TEXT UNIQUE,
 label TEXT, access TEXT DEFAULT 'free', created INTEGER);
"""
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _ensure(room):
    room.db.executescript(SCHEMA)
    for name, label in SEED_FEATURES:
        room.db.execute(
            "INSERT OR IGNORE INTO tip_features VALUES(?,?,?,'free',?)",
            (_id(), name, label, _now()))
    room.db.commit()


def _text(v, field, limit, required=False):
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise ValueError(f"{field} must be text")
    v = v.strip()
    if required and not v:
        raise ValueError(f"{field} is required")
    if len(v) > limit:
        raise ValueError(f"{field} too long (max {limit})")
    if _CTRL.search(v):
        raise ValueError(f"{field} contains control characters")
    _scan(v)
    if v[:2] in ("'=", "'-", "'@", "'\t") or v[:2] == "'+":
        v = v[1:]  # undo our own export formula-guard on re-import
    return v


def _amount(v):
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError("amount_cents must be an integer number of cents")
    if not 1 <= v <= MAX_CENTS:
        raise ValueError(f"amount_cents must be 1..{MAX_CENTS}")
    return v


def _date(v):
    v = _text(v, "occurred", 10, required=True)
    try:
        d = datetime.date.fromisoformat(v)
    except ValueError:
        raise ValueError("occurred must be a real YYYY-MM-DD date")
    if not 2000 <= d.year <= 2100 or d.isoformat() != v:
        raise ValueError("occurred must be a real YYYY-MM-DD date")
    return v


def _currency(v):
    v = _text(v or "USD", "currency", 3).upper()
    if not re.fullmatch(r"[A-Z]{3}", v):
        raise ValueError("currency must be a 3-letter code")
    return v


def _bool(v, field):
    if not isinstance(v, bool):
        raise ValueError(f"{field} must be true or false")
    return v


def _clean_tip(supporter, amount_cents, currency, source, external_ref,
               note, thanks_opt_in, occurred):
    supporter = _text(supporter, "supporter", 80) or "Anonymous"
    source = _text(source or "manual", "source", 20).lower()
    if source not in SOURCES:
        raise ValueError(f"source must be one of {sorted(SOURCES)}")
    return {
        "supporter": supporter, "amount_cents": _amount(amount_cents),
        "currency": _currency(currency), "source": source,
        "external_ref": _text(external_ref, "external_ref", 120),
        "note": _text(note, "note", 300),
        "thanks_opt_in": _bool(thanks_opt_in, "thanks_opt_in"),
        "occurred": _date(occurred),
    }


def _fingerprint(t):
    # A processor reference identifies a tip; without one, the full
    # record does. Either way the same tip cannot be counted twice.
    if t["external_ref"]:
        key = f"ref|{t['source']}|{t['external_ref']}"
    else:
        key = "|".join(str(t[k]).lower() for k in
                       ("supporter", "amount_cents", "currency", "source",
                        "occurred", "note"))
    return hashlib.sha256(key.encode()).hexdigest()


def _insert(room, t):
    """(id, deduped). Same ref with different money is a conflict."""
    fp = _fingerprint(t)
    row = room.db.execute(
        "SELECT * FROM tip_records WHERE fingerprint=?", (fp,)).fetchone()
    if row:
        if (row["amount_cents"] != t["amount_cents"]
                or row["currency"] != t["currency"]):
            raise ValueError(
                "external_ref already recorded with a different amount; "
                "refusing to overwrite or double-count")
        return row["id"], True
    tid = _id()
    room.db.execute(
        "INSERT INTO tip_records VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (tid, t["supporter"], t["amount_cents"], t["currency"], t["source"],
         t["external_ref"], t["note"], int(t["thanks_opt_in"]),
         t["occurred"], fp, _now()))
    return tid, False


def tip_add(room, actor, amount_cents, supporter="", currency="USD",
            source="manual", external_ref="", note="",
            thanks_opt_in=False, occurred=""):
    room._require_owner(actor); _ensure(room)
    t = _clean_tip(supporter, amount_cents, currency, source,
                   external_ref, note, thanks_opt_in,
                   occurred or datetime.date.today().isoformat())
    tid, deduped = _insert(room, t)
    room.db.commit()
    room._audit(actor["id"], "tip_add",
                f"{t['amount_cents']} {t['currency']} deduped={deduped}")
    return {"id": tid, "deduped": deduped, "unlocks": "nothing",
            "manual": HONEST}


_CSV_COLS = {"occurred", "supporter", "amount_cents", "currency",
             "source", "external_ref", "note", "thanks_opt_in"}
_TRUE = {"true", "1", "yes"}; _FALSE = {"false", "0", "no", ""}


def import_csv(room, actor, text):
    """All-or-nothing: one junk row refuses the whole import."""
    room._require_owner(actor); _ensure(room)
    if not isinstance(text, str) or not text.strip():
        raise ValueError("csv text is required")
    if len(text) > 200_000:
        raise ValueError("csv too large (max 200000 chars)")
    _scan(text)
    try:
        reader = csv.DictReader(io.StringIO(text), strict=True)
        # fieldnames keeps duplicates; row dicts would collapse them
        # and a duplicated column could smuggle a second value past.
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    except csv.Error as exc:
        raise ValueError(f"csv refused: {exc}")
    if not rows:
        raise ValueError("csv has no data rows")
    if len(rows) > 500:
        raise ValueError("csv has too many rows (max 500)")
    if len(fieldnames) != len(set(fieldnames)):
        raise ValueError("csv header has duplicate columns")
    header = set(fieldnames)
    if None in header or not {"occurred", "amount_cents"} <= header \
            or not header <= _CSV_COLS:
        raise ValueError(
            "csv header must include occurred,amount_cents and only "
            f"columns from {sorted(_CSV_COLS)}")
    clean = []
    for i, r in enumerate(rows, start=2):
        if None in r or any(v is None for v in r.values()):  # extra/missing fields
            raise ValueError(f"csv row {i}: wrong number of fields")
        raw_amount = (r.get("amount_cents") or "").strip()
        if not re.fullmatch(r"[0-9]+", raw_amount):
            raise ValueError(
                f"csv row {i}: amount_cents must be whole cents, "
                "no decimals, signs, or currency symbols")
        raw_opt = (r.get("thanks_opt_in") or "").strip().lower()
        if raw_opt not in _TRUE | _FALSE:
            raise ValueError(f"csv row {i}: thanks_opt_in must be true/false")
        try:
            clean.append(_clean_tip(
                r.get("supporter"), int(raw_amount), r.get("currency"),
                r.get("source"), r.get("external_ref"), r.get("note"),
                raw_opt in _TRUE, r.get("occurred")))
        except ValueError as exc:
            raise ValueError(f"csv row {i}: {exc}")
    added = deduped = 0
    try:
        for t in clean:
            _, was_dup = _insert(room, t)
            deduped += was_dup; added += not was_dup
    except Exception:
        room.db.rollback(); raise
    room.db.commit()
    room._audit(actor["id"], "tip_import_csv",
                f"added={added} deduped={deduped}")
    return {"added": added, "deduped": deduped, "unlocks": "nothing",
            "manual": HONEST}


def features(room, actor):
    room._require_owner(actor); _ensure(room)
    rows = [dict(r) for r in room.db.execute(
        "SELECT name,label,access FROM tip_features ORDER BY name")]
    locked = [r for r in rows if r["access"] != "free"]
    return {"features": rows, "free_count": len(rows) - len(locked),
            "locked_count": len(locked),
            "tip_changes_access": False, "manual": HONEST}


def entitlement_create(room, actor, name, label="", access="free",
                       requires_tip=False, price_cents=0):
    """Register a feature. Locked/paid shapes are refused, always."""
    room._require_owner(actor); _ensure(room)
    name = _text(name, "name", 60, required=True).lower()
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise ValueError("name must be lowercase letters, digits, _")
    label = _text(label, "label", 120) or name
    if access != "free" or requires_tip is not False \
            or price_cents not in (0, None) \
            or isinstance(price_cents, bool):
        raise ValueError(
            "refused: nothing is locked here. Every feature is free "
            "for everyone and tips unlock nothing, so a paid/locked "
            "entitlement cannot be created.")
    try:
        room.db.execute("INSERT INTO tip_features VALUES(?,?,?,'free',?)",
                        (_id(), name, label, _now()))
    except sqlite3.IntegrityError:
        room.db.rollback(); raise ValueError("feature already registered")
    room.db.commit(); room._audit(actor["id"], "tip_feature_add", name)
    return {"name": name, "access": "free", "requires_tip": False}


def check_access(room, actor, feature, has_tipped=False):
    room._require_owner(actor); _ensure(room)
    _bool(has_tipped, "has_tipped")
    row = room.db.execute(
        "SELECT access FROM tip_features WHERE name=?",
        (_text(feature, "feature", 60, required=True).lower(),)).fetchone()
    if not row:
        raise ValueError("unknown feature; register it (free) first")
    return {"feature": feature, "allowed": row["access"] == "free",
            "access": row["access"], "has_tipped": has_tipped,
            "tip_changes_access": False}


def thanks(room, actor):
    """Opt-in supporters only; amounts stay private."""
    room._require_owner(actor); _ensure(room)
    rows = [dict(r) for r in room.db.execute(
        "SELECT supporter, COUNT(*) AS tips FROM tip_records "
        "WHERE thanks_opt_in=1 AND supporter != 'Anonymous' "
        "GROUP BY supporter ORDER BY supporter")]
    return {"supporters": rows, "manual": HONEST}


def snapshot(room, actor):
    room._require_owner(actor); _ensure(room)
    tips = [dict(r) for r in room.db.execute(
        "SELECT id,supporter,amount_cents,currency,source,external_ref,"
        "note,thanks_opt_in,occurred,created FROM tip_records "
        "ORDER BY occurred, created")]
    totals = {}
    for t in tips:
        totals[t["currency"]] = totals.get(t["currency"], 0) \
            + t["amount_cents"]
    return {"tips": tips, "totals_cents": totals,
            "thanks": thanks(room, actor)["supporters"],
            "entitlements": features(room, actor),
            "tip_jar": {"url": KOFI_URL, "external": True,
                        "in_app_payment": False,
                        "label": "Voluntary tip jar (opens externally; "
                                 "unlocks nothing)"},
            "manual": HONEST}


def export_csv(room, actor):
    snap = snapshot(room, actor)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["occurred", "supporter", "amount_cents", "currency",
                "source", "external_ref", "note", "thanks_opt_in"])
    for t in snap["tips"]:
        row = []
        for k in ("occurred", "supporter", "amount_cents", "currency",
                  "source", "external_ref", "note"):
            v = str(t[k])
            if v[:1] in ("=", "+", "-", "@", "\t", "\r"):
                v = "'" + v  # spreadsheet formula-injection guard
            row.append(v)
        row.append("true" if t["thanks_opt_in"] else "false")
        w.writerow(row)
    return {"csv": out.getvalue(), "rows": len(snap["tips"]),
            "manual": HONEST}


def receipt(room, actor):
    snap = snapshot(room, actor)
    canon = json.dumps(snap, sort_keys=True, default=str)
    return {"sha256": hashlib.sha256(canon.encode()).hexdigest(),
            "tips": len(snap["tips"]), "totals_cents": snap["totals_cents"],
            "locked_count": snap["entitlements"]["locked_count"],
            "tip_changes_access": False}
