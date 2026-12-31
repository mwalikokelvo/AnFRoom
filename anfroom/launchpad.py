"""Launchpad tracker: no pickup without an executable done-check,
no close without proof that passes it (idea-rescue, Dissector lane).

Original rules:
1. A card cannot exist without a done-check the server can actually
   run. Checks are declarative assertions over the proof text --
   never shell, never a partner-supplied command -- so "executable"
   cannot become remote code execution for whoever posts a card.
2. Pickup is atomic and named: exactly one taker, recorded. A second
   pickup is refused naming the taker.
3. Close is earned, not claimed: submitting proof runs the check.
   Pass closes the card with a receipt (proof hash, checker kind,
   who, when). Fail leaves it open and logs the attempt, so a
   partner cannot quietly retry until nobody is looking.
4. Only the taker (or a human) submits proof or releases the card.
   Releasing returns it to the pool with the history intact.
"""
import hashlib
import json
import re

from .core import _id, _now, _scan
from .human_gate import _context
from .prompting import validate_gate

KINDS = ("contains", "not_contains", "sha256", "min_words",
         "json_has_key", "matches")
SCHEMA = """
CREATE TABLE IF NOT EXISTS launchpad_cards(
 id TEXT PRIMARY KEY, room_id TEXT, title TEXT, check_kind TEXT,
 check_expect TEXT, state TEXT DEFAULT 'open', taker_id TEXT,
 proof_sha256 TEXT, attempts INTEGER DEFAULT 0,
 created INTEGER, updated INTEGER, closed INTEGER, gate TEXT);
CREATE INDEX IF NOT EXISTS idx_launchpad_room_state
 ON launchpad_cards(room_id, state, created);
"""


def _ensure(room):
    room.db.executescript(SCHEMA)
    cols = [r[1] for r in room.db.execute(
        "PRAGMA table_info(launchpad_cards)")]
    if "gate" not in cols:  # cards predating the gate stay intake-only
        room.db.execute(
            "ALTER TABLE launchpad_cards ADD COLUMN gate TEXT")


def validate_check(kind, expect):
    """A done-check must be runnable before anyone picks the card up."""
    kind = str(kind or "").strip()
    expect = str(expect if expect is not None else "").strip()
    if kind not in KINDS:
        raise ValueError(f"done-check kind must be one of {KINDS}")
    if not expect or len(expect) > 500:
        raise ValueError("done-check expectation required (max 500 chars)")
    if kind == "sha256" and not re.fullmatch(r"[0-9a-f]{64}", expect):
        raise ValueError("sha256 done-check needs a 64-char hex digest")
    if kind == "min_words" and not (expect.isdigit()
                                    and 1 <= int(expect) <= 100000):
        raise ValueError("min_words done-check needs a count 1..100000")
    if kind == "matches":
        if len(expect) > 200:
            raise ValueError("matches pattern max 200 chars")
        try:
            re.compile(expect)
        except re.error as e:
            raise ValueError(f"matches pattern does not compile: {e}")
        # Nested quantifiers are the classic ReDoS shape; refuse them
        # rather than run an unbounded pattern over partner proof.
        if re.search(r"\)\s*[*+{]", expect) or "(?P" in expect:
            raise ValueError("matches pattern too risky to run; "
                             "use contains/sha256 instead")
    _scan(expect)
    return kind, expect


def run_check(kind, expect, proof):
    """Execute the done-check over proof text. Returns (passed, why)."""
    proof = str(proof or "")
    if kind == "contains":
        return expect in proof, f"proof {'contains' if expect in proof else 'lacks'} {expect!r}"
    if kind == "not_contains":
        return expect not in proof, f"proof {'still contains' if expect in proof else 'is free of'} {expect!r}"
    if kind == "sha256":
        got = hashlib.sha256(proof.encode()).hexdigest()
        return got == expect, f"proof sha256 {got[:12]}… vs expected {expect[:12]}…"
    if kind == "min_words":
        n = len(proof.split())
        return n >= int(expect), f"proof has {n} words, needs {expect}"
    if kind == "json_has_key":
        try:
            data = json.loads(proof)
        except ValueError:
            return False, "proof is not JSON"
        ok = isinstance(data, dict) and expect in data
        return ok, f"JSON proof {'has' if ok else 'lacks'} key {expect!r}"
    if kind == "matches":
        if len(proof) > 20000:
            raise ValueError(
                "matches proof max 20000 chars; refusing to check "
                "a truncated proof")
        ok = re.search(expect, proof) is not None
        return ok, f"proof {'matches' if ok else 'does not match'} /{expect}/"
    raise ValueError(f"unknown done-check kind {kind!r}")


def _row(room, card_id):
    r = room.db.execute("SELECT * FROM launchpad_cards WHERE id=?",
                        (card_id,)).fetchone()
    if not r:
        raise ValueError("unknown launchpad card")
    return dict(r)


def _public(room, row):
    taker = None
    if row["taker_id"]:
        a = room.db.execute("SELECT name FROM agents WHERE id=?",
                            (row["taker_id"],)).fetchone()
        taker = a[0] if a else row["taker_id"]
    return {**row, "taker_name": taker,
            "done_check": {"kind": row["check_kind"],
                           "expect": row["check_expect"]}}


def create(room, actor, room_id, title, check_kind, check_expect,
           gate=None):
    with room.lock:
        _ensure(room)
        rm, _, _ = _context(room, actor, room_id, write=True)
        title = str(title or "").strip()
        if not title or len(title) > 200:
            raise ValueError("title required (max 200 chars)")
        _scan(title)
        kind, expect = validate_check(check_kind, check_expect)
        # Prompt Pyramid forever gate: ungated cards are intake only
        # and cannot be created as pickable work.
        gate = validate_gate(gate, title)
        cid = _id()
        room.db.execute(
            "INSERT INTO launchpad_cards(id,room_id,title,check_kind,"
            "check_expect,created,updated,gate) VALUES(?,?,?,?,?,?,?,?)",
            (cid, rm["id"], title, kind, expect, _now(), _now(),
             json.dumps(gate)))
        room.db.commit()
        room._audit(actor["id"], "launchpad_create", title)
        return _public(room, _row(room, cid))


def list_cards(room, actor, room_id, state=None):
    with room.lock:
        _ensure(room)
        rm, _, _ = _context(room, actor, room_id)
        if state is not None and state not in ("open", "taken", "closed"):
            raise ValueError("state: open, taken or closed")
        rows = room.db.execute(
            "SELECT * FROM launchpad_cards WHERE room_id=? AND "
            "(? IS NULL OR state=?) ORDER BY created",
            (rm["id"], state, state))
        return [_public(room, dict(r)) for r in rows]


def _authorized(room, actor, card_id):
    ref = room.db.execute(
        "SELECT room_id FROM launchpad_cards WHERE id=?",
        (card_id,)).fetchone()
    if not ref:
        raise ValueError("unknown launchpad card")
    _, fresh, human = _context(room, actor, ref["room_id"], write=True)
    return _row(room, card_id), fresh, human


def pickup(room, actor, card_id):
    """Atomic claim. The done-check was validated at creation, so a
    card without a runnable check can never reach pickup."""
    with room.lock:
        _ensure(room)
        row, fresh, _ = _authorized(room, actor, card_id)
        validate_check(row["check_kind"], row["check_expect"])
        if not row.get("gate"):
            raise ValueError(
                "prompt gate required before pickup: this card is "
                "intake-only until a gate is attached")
        validate_gate(json.loads(row["gate"]), row["title"])
        cur = room.db.execute(
            "UPDATE launchpad_cards SET state='taken',taker_id=?,"
            "updated=? WHERE id=? AND state='open'",
            (fresh["id"], _now(), card_id))
        room.db.commit()
        if cur.rowcount != 1:
            now = _row(room, card_id)
            who = _public(room, now)["taker_name"] or "nobody"
            raise ValueError(f"card is {now['state']} (taker: {who}); "
                             "pickup refused")
        room._audit(actor["id"], "launchpad_pickup", row["title"])
        return _public(room, _row(room, card_id))


def release(room, actor, card_id):
    with room.lock:
        _ensure(room)
        row, fresh, human = _authorized(room, actor, card_id)
        if row["state"] != "taken":
            raise ValueError(f"card is {row['state']}; only taken "
                             "cards release")
        if fresh["id"] != row["taker_id"] and not human:
            raise PermissionError("only the taker or a human releases")
        room.db.execute(
            "UPDATE launchpad_cards SET state='open',taker_id=NULL,"
            "updated=? WHERE id=? AND state='taken'",
            (_now(), card_id))
        room.db.commit()
        room._audit(actor["id"], "launchpad_release", row["title"])
        return _public(room, _row(room, card_id))


def submit_proof(room, actor, card_id, proof):
    """Run the done-check. Pass closes with a receipt; fail stays
    open/taken and the attempt is counted, never hidden."""
    with room.lock:
        _ensure(room)
        row, fresh, human = _authorized(room, actor, card_id)
        if row["state"] == "closed":
            raise ValueError("card already closed; proof is history")
        if row["state"] == "open":
            raise ValueError("pick the card up first; proof needs a "
                             "named taker")
        if fresh["id"] != row["taker_id"] and not human:
            raise PermissionError("only the taker or a human submits "
                                  "proof for this card")
        proof = str(proof or "")
        if not proof.strip() or len(proof) > 100000:
            raise ValueError("proof required (max 100000 chars)")
        _scan(proof)
        passed, why = run_check(row["check_kind"],
                                row["check_expect"], proof)
        digest = hashlib.sha256(proof.encode()).hexdigest()
        if passed:
            room.db.execute(
                "UPDATE launchpad_cards SET state='closed',"
                "proof_sha256=?,attempts=attempts+1,updated=?,"
                "closed=? WHERE id=? AND state='taken'",
                (digest, _now(), _now(), card_id))
        else:
            room.db.execute(
                "UPDATE launchpad_cards SET attempts=attempts+1,"
                "updated=? WHERE id=? AND state='taken'",
                (_now(), card_id))
        room.db.commit()
        room._audit(actor["id"],
                    "launchpad_close" if passed else "launchpad_proof_fail",
                    f"{row['title']}: {why}")
        out = _public(room, _row(room, card_id))
        out["check"] = {"passed": passed, "why": why,
                        "proof_sha256": digest}
        taker = _public(room, _row(room, card_id))["taker_name"]
        out["receipt"] = (
            f"closed by {fresh['name']} (taker: {taker})"
            f" · check {row['check_kind']} passed · proof {digest[:12]}…"
            if passed else
            f"not closed: {why} (attempt {out['attempts']})")
        return out
