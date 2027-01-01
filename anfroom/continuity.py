"""Room continuity + own-deployment five-hole audit.

Original slice from the Dec 31, 2026 video study (Room table):
shared background summary+progress so any partner resumes in the same
room with one click; manager brief/tag/report-back chain that stalls
visibly when a report is missing; invite/link homograph guard; and a
five-hole audit of THIS deployment only (room/message IDOR, login
limit, old-admin inventory, upload allowlist, reset expiry) with
close + retest receipt and a log review for prior probing. The audit
runs in-process fixtures against throwaway stores and reads this
room's own audit log; it never probes anyone else's system.
"""
import json, re, time, unicodedata, uuid
from urllib.parse import urlsplit

_SECRETISH = re.compile(
    r"(?i)\b(api[_-]?key|secret|token|password|authorization)\b\s*[:=]\s*\S+"
    r"|\b(?:sk|ghp|gho)-[A-Za-z0-9_-]{12,}\b|Bearer\s+\S+")
_FIELDS = ("done", "half_done", "failed_why", "next_steps",
           "files_first", "open_questions")


def _ensure(room):
    room.db.executescript("""
    CREATE TABLE IF NOT EXISTS room_summaries(
      room_id TEXT, task_id TEXT DEFAULT '', summary TEXT,
      progress TEXT, fields TEXT, updated_by TEXT, updated INTEGER,
      version INTEGER, PRIMARY KEY(room_id, task_id));
    CREATE TABLE IF NOT EXISTS manager_chains(
      id TEXT PRIMARY KEY, room_id TEXT, manager_id TEXT,
      worker_id TEXT, brief TEXT, prev_id TEXT DEFAULT '',
      status TEXT, created INTEGER, due INTEGER,
      reported_at INTEGER DEFAULT 0, report TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS audit_receipts(
      id TEXT PRIMARY KEY, created INTEGER, version TEXT,
      closed INTEGER, total INTEGER, receipt TEXT);
    """)
    room.db.commit()


def _text(v, name, limit=4000):
    if not isinstance(v, str) or not v.strip() or len(v) > limit:
        raise ValueError(f"{name} must be short non-empty text")
    v = v.strip()
    if _SECRETISH.search(v):
        raise ValueError(f"{name} looks secret-shaped; summaries carry no secrets")
    return v


def _lines(v, name):
    if v is None:
        return []
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, (list, tuple)) or len(v) > 50:
        raise ValueError(f"{name} must be a list of at most 50")
    return [_text(x, name, 500) for x in v]


def _member(room, actor, room_id, write=False):
    rm = room._room(room_id)
    room._require_active(actor, rm)
    room._require_member(actor, rm, write=write)
    return rm


# -- shared background summary + one-click resume ---------------------

def summary_put(room, actor, room_id, summary, progress=None,
                task_id="", **fields):
    """Write/refresh the shared summary+progress for a room (or task).

    Written continuously by whoever is working, so a partner whose
    quota dies mid-task leaves the next agent a resume point, not a
    re-briefing. Version bumps every write; resume pins the version.
    """
    with room.lock:
        _ensure(room)
        rm = _member(room, actor, room_id, write=True)
        task_id = str(task_id or "")
        if task_id:
            row = room.db.execute(
                "SELECT room_id FROM tasks WHERE id=?", (task_id,)).fetchone()
            if not row or row[0] != rm["id"]:
                raise ValueError("task does not belong to this room")
        prog = progress if isinstance(progress, dict) else {}
        try:
            prog_json = json.dumps(prog)
        except (TypeError, ValueError):
            raise ValueError("progress must be JSON-shaped")
        if len(prog_json) > 4000 or _SECRETISH.search(prog_json):
            raise ValueError("progress must be small and carry no secrets")
        clean = {f: _lines(fields.get(f), f) for f in _FIELDS}
        cur = room.db.execute(
            "SELECT version FROM room_summaries WHERE room_id=? AND task_id=?",
            (rm["id"], task_id)).fetchone()
        version = (cur[0] + 1) if cur else 1
        room.db.execute(
            "INSERT OR REPLACE INTO room_summaries VALUES(?,?,?,?,?,?,?,?)",
            (rm["id"], task_id, _text(summary, "summary"),
             json.dumps(prog), json.dumps(clean), actor["id"],
             int(time.time()), version))
        room.db.commit()
        room._audit(actor["id"], "summary_put", rm["id"])
        return {"room_id": rm["id"], "task_id": task_id, "version": version}


def summary_resume(room, actor, room_id, task_id=""):
    """One click: everything a fresh partner needs to continue here.

    Returns the exact stored state (diff of state = none) plus a
    ready resume prompt that stops at open owner questions instead
    of guessing them.
    """
    with room.lock:
        _ensure(room)
        rm = _member(room, actor, room_id)
        row = room.db.execute(
            "SELECT * FROM room_summaries WHERE room_id=? AND task_id=?",
            (rm["id"], str(task_id or ""))).fetchone()
        if not row:
            raise ValueError("no shared summary yet for this room/task")
        fields = json.loads(row["fields"])
        lines = [f"Resume in room {rm['name']}: {row['summary']}"]
        for f in _FIELDS:
            if fields.get(f):
                lines.append(f"{f}: " + "; ".join(fields[f]))
        if fields.get("open_questions"):
            lines.append("Stop at the open questions: ask, do not guess.")
        return {"room_id": rm["id"], "task_id": row["task_id"],
                "summary": row["summary"],
                "progress": json.loads(row["progress"]),
                **fields, "updated_by": row["updated_by"],
                "updated": row["updated"], "version": row["version"],
                "resume_prompt": "\n".join(lines), "one_click": True}


# -- manager brief / tag / report-back chain --------------------------

def _chain_view(row, now=None):
    now = int(time.time()) if now is None else now
    d = dict(row)
    stalled = d["status"] == "awaiting_report" and now > d["due"]
    d["stalled"] = stalled
    d["visible_status"] = "STALLED: report missing" if stalled else d["status"]
    d["stalled_seconds"] = max(0, now - d["due"]) if stalled else 0
    return d


def chain_brief(room, actor, room_id, worker_id, brief,
                report_due_seconds=3600, prev_id=""):
    """Manager issues a brief and tags a worker. The next hand-off in
    a chain is refused until the previous report is posted, so a
    missing report stalls the chain visibly instead of silently."""
    with room.lock:
        _ensure(room)
        rm = _member(room, actor, room_id, write=True)
        room._require_not_public(rm, "manager chain")
        worker = room._agent(worker_id)
        if not room._is_member(rm["id"], worker["id"]):
            raise PermissionError("tagged worker is not a room member")
        if prev_id:
            prev = room.db.execute(
                "SELECT * FROM manager_chains WHERE id=?", (prev_id,)).fetchone()
            if not prev or prev["room_id"] != rm["id"]:
                raise ValueError("unknown previous chain link")
            if prev["status"] != "reported":
                raise PermissionError(
                    "chain stalled: previous report missing; "
                    "next brief refused until it is posted")
        due_s = int(report_due_seconds)
        if not 0 < due_s <= 7 * 24 * 3600:
            raise ValueError("report_due_seconds out of range")
        cid = uuid.uuid4().hex[:16]
        now = int(time.time())
        room.db.execute(
            "INSERT INTO manager_chains VALUES(?,?,?,?,?,?,?,?,?,0,'')",
            (cid, rm["id"], actor["id"], worker["id"],
             _text(brief, "brief"), str(prev_id or ""),
             "awaiting_report", now, now + due_s))
        room.db.commit()
        room._audit(actor["id"], "chain_brief", cid)
        return _chain_view(room.db.execute(
            "SELECT * FROM manager_chains WHERE id=?", (cid,)).fetchone())


def chain_report(room, actor, chain_id, report):
    """Only the tagged worker can report back on their link."""
    with room.lock:
        _ensure(room)
        row = room.db.execute(
            "SELECT * FROM manager_chains WHERE id=?", (chain_id,)).fetchone()
        if not row:
            raise ValueError("unknown chain link")
        _member(room, actor, row["room_id"], write=True)
        if actor["id"] != row["worker_id"]:
            raise PermissionError("only the tagged worker reports back")
        if row["status"] == "reported":
            raise ValueError("report already posted for this link")
        room.db.execute(
            "UPDATE manager_chains SET status='reported', reported_at=?, "
            "report=? WHERE id=?",
            (int(time.time()), _text(report, "report"), chain_id))
        room.db.commit()
        room._audit(actor["id"], "chain_report", chain_id)
        return _chain_view(room.db.execute(
            "SELECT * FROM manager_chains WHERE id=?", (chain_id,)).fetchone())


def chain_list(room, actor, room_id):
    with room.lock:
        _ensure(room)
        rm = _member(room, actor, room_id)
        rows = room.db.execute(
            "SELECT * FROM manager_chains WHERE room_id=? ORDER BY created",
            (rm["id"],)).fetchall()
        views = [_chain_view(r) for r in rows]
        return {"chains": views,
                "stalled": [v["id"] for v in views if v["stalled"]]}


# -- invite / link homograph guard ------------------------------------

_SCRIPTS = ("CYRILLIC", "GREEK", "ARMENIAN", "HEBREW", "ARABIC",
            "GEORGIAN", "CHEROKEE", "LATIN")


def _script(ch):
    name = unicodedata.name(ch, "")
    for s in _SCRIPTS:
        if name.startswith(s):
            return s
    return None


def link_check(url):
    """Mechanical homograph check for a shared/invite link.

    Eyes cannot verify a domain; this decodes punycode, flags
    mixed-script labels (the Cyrillic-lookalike shape), userinfo
    tricks, and non-ASCII hosts, and shows the real host plainly.
    A plain domain passes with no warning.
    """
    if not isinstance(url, str) or not url.strip() or len(url) > 2048:
        raise ValueError("url required")
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("only http(s) links with a host can be checked")
    host = parts.hostname.lower()
    reasons = []
    if parts.username or parts.password:
        reasons.append("link carries userinfo before '@'; the real host "
                       f"is {host}, not what precedes it")
    labels = host.split(".")
    decoded = []
    for label in labels:
        if label.startswith("xn--"):
            try:
                decoded.append(label.encode().decode("idna"))
                reasons.append(f"punycode label {label} decodes to "
                               f"{decoded[-1]!r}")
            except (UnicodeError, ValueError):
                decoded.append(label)
                reasons.append(f"undecodable punycode label {label}")
        else:
            decoded.append(label)
    for label in decoded:
        scripts = {s for s in (_script(c) for c in label if c.isalpha()) if s}
        if len(scripts) > 1:
            reasons.append(
                f"label {label!r} mixes scripts {sorted(scripts)}: "
                "lookalike-character (homograph) shape")
        elif scripts and scripts != {"LATIN"} and any(
                c.isascii() is False for c in label):
            reasons.append(
                f"label {label!r} is non-Latin script {sorted(scripts)}; "
                "confirm it is the host you meant")
    if any(ord(c) > 127 for c in host):
        reasons.append("host contains non-ASCII characters; "
                       "compare it character by character")
    return {"url": url.strip(), "host": host,
            "decoded_host": ".".join(decoded),
            "warn": bool(reasons), "reasons": reasons,
            "verdict": ("WARNING: lookalike-domain risk; do not join/sign "
                        "in until the host is confirmed out of band"
                        if reasons else "no homograph signal")}


# -- five-hole audit of this deployment only --------------------------

_PROBE_ACTIONS = ("bootstrap_failed", "auth_failure", "chain_brief")


def log_review(room, actor):
    """Prior-probing review: surface probing-shaped entries already in
    this room's own audit log before claiming a first find."""
    room._require_owner(actor)
    rows = room.db.execute(
        "SELECT action, detail, created FROM audit WHERE action LIKE "
        "'%fail%' OR action LIKE '%denied%' OR action LIKE '%probe%' "
        "OR action='bootstrap_failed' ORDER BY created DESC LIMIT 200"
    ).fetchall()
    by_action = {}
    for r in rows:
        by_action[r[0]] = by_action.get(r[0], 0) + 1
    return {"probe_entries": len(rows), "by_action": by_action,
            "recent": [{"action": r[0], "detail": str(r[1])[:80],
                        "created": r[2]} for r in rows[:10]],
            "note": ("prior probing present; do not claim first-find"
                     if rows else "no probing-shaped entries in audit log")}


def _hole_idor():
    from .core import Room
    r = Room(":memory:")
    try:
        owner = r.register_agent("owner", "owner", kind="human")
        outsider = r.register_agent("outsider", "agent")
        rm = r.create_room(r.auth(owner["token"]), "private")
        r.post_message(r.auth(owner["token"]), rm["room_id"], "secret note")
        try:
            r.list_messages(r.auth(outsider["token"]), rm["room_id"])
            return False, "non-member read another room by id"
        except PermissionError:
            return True, "non-member room/message read by id denied"
    finally:
        r.close()


def _hole_login_limit():
    from .account_sync import AccountSync, LOGIN_FAIL_LIMIT
    s = AccountSync(":memory:")
    try:
        proof = "ab" * 32
        s.handle("POST", "/api/account/register", {}, {
            "email": "a@example.com", "salt": "AAECAwQFBgcICQoLDA0ODw==",
            "authProof": proof,
            "wrappedKey": {"iv": "AAECAwQFBgcICQoL",
                           "ciphertext": "AAECAwQFBgcICQoLDA0ODxAREhM"}})
        codes = [s.handle("POST", "/api/account/login", {}, {
            "email": "a@example.com", "authProof": "cd" * 32})[0]
            for _ in range(LOGIN_FAIL_LIMIT + 2)]
        ok = 429 in codes
        return ok, f"login failures throttled per account (codes {codes[-1]})"
    finally:
        s.close()


def _hole_admin_inventory():
    from .server import STATIC_FILES, TOOLS
    admin = [p for p in STATIC_FILES if "admin" in p.lower()]
    admin += [t for t in TOOLS if "admin" in t.lower()]
    return (not admin,
            f"route/tool inventory: {len(STATIC_FILES)} static, "
            f"{len(TOOLS)} tools, admin surfaces: {admin or 'none'}")


def _hole_upload_allowlist():
    from .intake import IntakeError, detect
    cases = [("book.txt", b"MZ\x90\x00" + b"\x00" * 64),
             ("book.pdf", b"\x7fELF" + b"\x00" * 64),
             ("run.exe", b"MZ\x90\x00" + b"\x00" * 64)]
    rejected = 0
    for name, data in cases:
        try:
            detect(name, data)
        except IntakeError:
            rejected += 1
    return (rejected == len(cases),
            f"disguised-executable uploads rejected {rejected}/{len(cases)}")


def _hole_reset_expiry():
    from .account_sync import CHALLENGE_TTL, RECOVERY_SESSION_TTL
    ok = RECOVERY_SESSION_TTL <= 3600 and CHALLENGE_TTL <= 600
    return ok, (f"recovery session expires in {RECOVERY_SESSION_TTL}s, "
                f"passkey challenge in {CHALLENGE_TTL}s")


_HOLES = (("idor", _hole_idor), ("login_limit", _hole_login_limit),
          ("old_admin_inventory", _hole_admin_inventory),
          ("upload_allowlist", _hole_upload_allowlist),
          ("reset_expiry", _hole_reset_expiry))


def five_hole_audit(room, actor):
    """Run the five own-deployment attack fixtures, store the retest
    receipt, and review the log for prior probing. Owner only.
    Re-running is the retest: same attacks, receipt each time."""
    with room.lock:
        _ensure(room)
        room._require_owner(actor)
        from . import __version__
        results = []
        for name, fn in _HOLES:
            try:
                closed, evidence = fn()
            except Exception as e:  # a fixture error is a finding, not a pass
                closed, evidence = False, f"fixture error: {e}"
            results.append({"hole": name, "closed": bool(closed),
                            "evidence": evidence})
        closed_n = sum(r["closed"] for r in results)
        receipt = {
            "id": uuid.uuid4().hex[:16], "created": int(time.time()),
            "version": __version__, "scope": "own deployment only",
            "closed": closed_n, "total": len(results),
            "second_try": ("nothing" if closed_n == len(results)
                           else "open holes remain; see results"),
            "results": results, "log_review": log_review(room, actor)}
        room.db.execute("INSERT INTO audit_receipts VALUES(?,?,?,?,?,?)",
                        (receipt["id"], receipt["created"], __version__,
                         closed_n, len(results), json.dumps(receipt)))
        room.db.commit()
        room._audit(actor["id"], "five_hole_audit",
                    f"{closed_n}/{len(results)} closed")
        return receipt


def audit_receipts(room, actor, limit=10):
    with room.lock:
        _ensure(room)
        room._require_owner(actor)
        rows = room.db.execute(
            "SELECT receipt FROM audit_receipts ORDER BY created DESC "
            "LIMIT ?", (max(1, min(int(limit), 50)),)).fetchall()
        return [json.loads(r[0]) for r in rows]
