"""Open-twins slices (Dec 27 2026): original lite equivalents of six
paid SaaS shapes, patterns only, no code/look copied, nothing installed.

- CRM-lite (HubSpot/Twenty shape): contacts + deal pipeline stages with
  weighted totals. No email sending, no enrichment, no tracking.
- Ledger-lite (QuickBooks/Bigcapital shape): double-entry in integer
  cents, debits must equal credits, trial balance. Not tax software;
  no filing, no bank feeds, labelled in snapshot.
- Project board (Jira/Plane shape): issues, states, cycles, counts.
- Automation flows (Zapier/Activepieces shape): local triggers and an
  allowlist of in-room actions only; a flow can never send, spend,
  post externally, or run code. Every run leaves a receipt.
- Dictation desk (Wispr/Handy shape): session records,
  deterministic transcript cleanup (fillers, spoken punctuation), and
  named-target insert records. Honest limit: speech recognition itself
  is the device's (or pasted text); this module never claims to hear.
- Notes blocks (Notion/AppFlowy shape): typed blocks plus database
  views (filter/sort/group over block properties). Local only.

Owner-only writes, secret-scanned, empty by default, receipt export
with SHA-256 over canonical rows.
"""
import hashlib, json, re, sqlite3

from .core import _id, _now, _scan

STAGES = ["lead", "qualified", "proposal", "won", "lost"]
ISSUE_STATES = ["backlog", "todo", "in_progress", "in_review", "done", "cancelled"]
BLOCK_TYPES = {"heading", "text", "todo", "row"}
FLOW_ACTIONS = {"add_note_block", "move_deal", "create_issue", "memo_block"}
FLOW_TRIGGERS = {"manual", "deal_won", "issue_done", "entry_posted"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS twin_contacts(id TEXT PRIMARY KEY, name TEXT,
 email TEXT DEFAULT '', company TEXT DEFAULT '', created INTEGER);
CREATE TABLE IF NOT EXISTS twin_deals(id TEXT PRIMARY KEY, contact_id TEXT,
 title TEXT, stage TEXT, amount_cents INTEGER DEFAULT 0,
 probability INTEGER DEFAULT 0, created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS twin_accounts(id TEXT PRIMARY KEY, name TEXT UNIQUE,
 kind TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS twin_entries(id TEXT PRIMARY KEY, memo TEXT,
 lines TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS twin_issues(id TEXT PRIMARY KEY, title TEXT,
 state TEXT, cycle TEXT DEFAULT '', priority INTEGER DEFAULT 0,
 created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS twin_flows(id TEXT PRIMARY KEY, name TEXT UNIQUE,
 trigger TEXT, steps TEXT, enabled INTEGER DEFAULT 1, created INTEGER);
CREATE TABLE IF NOT EXISTS twin_flow_runs(id TEXT PRIMARY KEY, flow_id TEXT,
 detail TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS twin_dictation(id TEXT PRIMARY KEY, target TEXT,
 raw TEXT, cleaned TEXT, source TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS twin_blocks(id TEXT PRIMARY KEY, page TEXT,
 type TEXT, text TEXT, props TEXT DEFAULT '{}', done INTEGER DEFAULT 0,
 created INTEGER);
"""


def _ensure(room):
    room.db.executescript(SCHEMA)


def _text(v, field, limit=300):
    v = str(v or "").strip()
    if not v:
        raise ValueError(f"{field} is required")
    if len(v) > limit:
        raise ValueError(f"{field} too long (max {limit})")
    _scan(v)
    return v


def _int(v, field):
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError(f"{field} must be an integer")
    return v


def _rows(room, sql, args=()):
    return [dict(r) for r in room.db.execute(sql, args)]


# -- CRM-lite -------------------------------------------------------------
def contact_add(room, actor, name, email="", company=""):
    room._require_owner(actor); _ensure(room)
    cid = _id()
    room.db.execute("INSERT INTO twin_contacts VALUES(?,?,?,?,?)",
                    (cid, _text(name, "name", 120),
                     _scan(str(email or ""), str(company or "")) or str(email or "")[:160], str(company or "")[:120], _now()))
    room.db.commit(); room._audit(actor["id"], "twin_contact_add", name)
    return {"id": cid, "name": name}


def deal_add(room, actor, contact_id, title, amount_cents=0, probability=0):
    room._require_owner(actor); _ensure(room)
    if not room.db.execute("SELECT 1 FROM twin_contacts WHERE id=?",
                           (contact_id,)).fetchone():
        raise ValueError("unknown contact")
    amount, prob = _int(amount_cents, "amount_cents"), _int(probability, "probability")
    if amount < 0 or not 0 <= prob <= 100:
        raise ValueError("amount_cents >= 0 and probability 0..100 required")
    did, now = _id(), _now()
    room.db.execute("INSERT INTO twin_deals VALUES(?,?,?,?,?,?,?,?)",
                    (did, contact_id, _text(title, "title", 160), "lead",
                     amount, prob, now, now))
    room.db.commit(); room._audit(actor["id"], "twin_deal_add", title)
    return {"id": did, "stage": "lead"}


def deal_move(room, actor, deal_id, stage):
    room._require_owner(actor); _ensure(room)
    if stage not in STAGES:
        raise ValueError(f"stage must be one of {STAGES}")
    prev = room.db.execute("SELECT stage FROM twin_deals WHERE id=?",
                           (deal_id,)).fetchone()
    if not prev:
        raise ValueError("unknown deal")
    room.db.execute("UPDATE twin_deals SET stage=?, updated=? WHERE id=?",
                    (stage, _now(), deal_id))
    room.db.commit(); room._audit(actor["id"], "twin_deal_move", f"{deal_id}:{stage}")
    if stage == "won" and prev["stage"] != "won":
        _fire(room, actor, "deal_won", {"deal_id": deal_id})
    return {"id": deal_id, "stage": stage}


def pipeline(room, actor):
    room._require_owner(actor); _ensure(room)
    deals = _rows(room, "SELECT * FROM twin_deals ORDER BY created")
    out = {}
    for s in STAGES:
        rows = [d for d in deals if d["stage"] == s]
        out[s] = {"count": len(rows),
                  "amount_cents": sum(d["amount_cents"] for d in rows),
                  "weighted_cents": sum(d["amount_cents"] * (100 if s == "won" else 0 if s == "lost" else d["probability"]) // 100 for d in rows),
                  "deals": rows}
    return {"stages": out,
            "contacts": _rows(room, "SELECT * FROM twin_contacts ORDER BY created"),
            "manual": "No email sending, enrichment, or tracking; pipeline records only."}


# -- Ledger-lite ----------------------------------------------------------
def account_add(room, actor, name, kind="asset"):
    room._require_owner(actor); _ensure(room)
    if kind not in {"asset", "liability", "equity", "income", "expense"}:
        raise ValueError("kind must be asset/liability/equity/income/expense")
    aid = _id()
    try:
        room.db.execute("INSERT INTO twin_accounts VALUES(?,?,?,?)",
                        (aid, _text(name, "account name", 80), kind, _now()))
    except sqlite3.IntegrityError:
        room.db.rollback(); raise ValueError("account already exists")
    room.db.commit(); room._audit(actor["id"], "twin_account_add", name)
    return {"id": aid, "name": name, "kind": kind}


def entry_post(room, actor, memo, lines):
    """lines: [{account, debit_cents, credit_cents}]; must balance."""
    room._require_owner(actor); _ensure(room)
    memo = _text(memo, "memo", 200)
    if not isinstance(lines, list) or len(lines) < 2:
        raise ValueError("an entry needs at least two lines")
    names = {r["name"] for r in _rows(room, "SELECT name FROM twin_accounts")}
    clean, td, tc = [], 0, 0
    for ln in lines:
        if not isinstance(ln, dict):
            raise ValueError("each line must be an object")
        acct = str(ln.get("account", ""))
        if acct not in names:
            raise ValueError(f"unknown account {acct!r}; add it first")
        d = _int(ln.get("debit_cents", 0), "debit_cents")
        c = _int(ln.get("credit_cents", 0), "credit_cents")
        if d < 0 or c < 0 or (d and c) or not (d or c):
            raise ValueError("each line is debit xor credit, positive cents")
        td += d; tc += c
        clean.append({"account": acct, "debit_cents": d, "credit_cents": c})
    if td != tc:
        raise ValueError(f"entry does not balance: debits {td} != credits {tc} cents")
    eid = _id()
    room.db.execute("INSERT INTO twin_entries VALUES(?,?,?,?)",
                    (eid, memo, json.dumps(clean), _now()))
    room.db.commit(); room._audit(actor["id"], "twin_entry_post", memo)
    _fire(room, actor, "entry_posted", {"entry_id": eid})
    return {"id": eid, "total_cents": td}


def trial_balance(room, actor):
    room._require_owner(actor); _ensure(room)
    bal = {}
    for e in _rows(room, "SELECT lines FROM twin_entries"):
        for ln in json.loads(e["lines"]):
            bal[ln["account"]] = bal.get(ln["account"], 0) \
                + ln["debit_cents"] - ln["credit_cents"]
    return {"balances_cents": bal, "sum_cents": sum(bal.values()),
            "balanced": sum(bal.values()) == 0,
            "manual": "Records only; not tax software, no filing or bank feeds."}


# -- Project board --------------------------------------------------------
def issue_add(room, actor, title, cycle="", priority=0):
    room._require_owner(actor); _ensure(room)
    iid, now = _id(), _now()
    room.db.execute("INSERT INTO twin_issues VALUES(?,?,?,?,?,?,?)",
                    (iid, _text(title, "title", 200), "backlog",
                     _scan(str(cycle or "")) or _scan(str(cycle or "")) or str(cycle or "")[:40], _int(priority, "priority"), now, now))
    room.db.commit(); room._audit(actor["id"], "twin_issue_add", title)
    return {"id": iid, "state": "backlog"}


def issue_move(room, actor, issue_id, state):
    room._require_owner(actor); _ensure(room)
    if state not in ISSUE_STATES:
        raise ValueError(f"state must be one of {ISSUE_STATES}")
    prev = room.db.execute("SELECT state FROM twin_issues WHERE id=?",
                           (issue_id,)).fetchone()
    if not prev:
        raise ValueError("unknown issue")
    room.db.execute("UPDATE twin_issues SET state=?, updated=? WHERE id=?",
                    (state, _now(), issue_id))
    room.db.commit(); room._audit(actor["id"], "twin_issue_move", f"{issue_id}:{state}")
    if state == "done" and prev["state"] != "done":
        _fire(room, actor, "issue_done", {"issue_id": issue_id})
    return {"id": issue_id, "state": state}


def board(room, actor, cycle=""):
    room._require_owner(actor); _ensure(room)
    rows = _rows(room, "SELECT * FROM twin_issues ORDER BY priority DESC, created")
    if cycle:
        rows = [r for r in rows if r["cycle"] == cycle]
    return {"states": {s: [r for r in rows if r["state"] == s]
                       for s in ISSUE_STATES},
            "counts": {s: sum(1 for r in rows if r["state"] == s)
                       for s in ISSUE_STATES}}


# -- Automation flows (local allowlist only) ------------------------------
def flow_add(room, actor, name, trigger, steps):
    room._require_owner(actor); _ensure(room)
    if trigger not in FLOW_TRIGGERS:
        raise ValueError(f"trigger must be one of {sorted(FLOW_TRIGGERS)}")
    if not isinstance(steps, list) or not steps:
        raise ValueError("a flow needs at least one step")
    if len(steps) > 20:
        raise ValueError("a flow has at most 20 steps")
    for st in steps:
        if not isinstance(st, dict) or not isinstance(st.get("args", {}), dict):
            raise ValueError("each step must be an object with object args")
        if st.get("action") not in FLOW_ACTIONS:
            raise ValueError(
                f"action {st.get('action')!r} not allowed; local allowlist "
                f"only {sorted(FLOW_ACTIONS)} — flows never send, spend, "
                "post externally, or run code")
        _scan(json.dumps(st))
    fid = _id()
    try:
        room.db.execute("INSERT INTO twin_flows VALUES(?,?,?,?,1,?)",
                        (fid, _text(name, "flow name", 80), trigger,
                         json.dumps(steps), _now()))
    except sqlite3.IntegrityError:
        room.db.rollback(); raise ValueError("flow name already exists")
    room.db.commit(); room._audit(actor["id"], "twin_flow_add", name)
    return {"id": fid, "name": name}


def _run_steps(room, actor, flow, context):
    done = []
    try:
        return _run_steps_inner(room, actor, flow, context, done)
    except Exception as exc:
        rid = _id()
        room.db.execute("INSERT INTO twin_flow_runs VALUES(?,?,?,?)",
                        (rid, flow["id"], json.dumps(
                            {"steps_done": done, "error": str(exc)}), _now()))
        room.db.commit()
        raise


def _run_steps_inner(room, actor, flow, context, done):
    for st in json.loads(flow["steps"]):
        a, args = st["action"], st.get("args", {})
        if a == "add_note_block":
            block_add(room, actor, args.get("page", "flows"), "text",
                      args.get("text", f"flow {flow['name']} ran"))
        elif a == "move_deal":
            deal_move(room, actor, context.get("deal_id") or args["deal_id"],
                      args.get("stage", "qualified"))
        elif a == "create_issue":
            issue_add(room, actor, args.get("title", f"from flow {flow['name']}"))
        elif a == "memo_block":
            block_add(room, actor, "ledger-memos", "text",
                      args.get("text", "flow memo"))
        done.append(a)
    rid = _id()
    room.db.execute("INSERT INTO twin_flow_runs VALUES(?,?,?,?)",
                    (rid, flow["id"], json.dumps({"steps": done,
                     "context": context}), _now()))
    room.db.commit()
    return {"run_id": rid, "steps_done": done}


def flow_run(room, actor, flow_id):
    room._require_owner(actor); _ensure(room)
    row = room.db.execute("SELECT * FROM twin_flows WHERE id=?",
                          (flow_id,)).fetchone()
    if not row:
        raise ValueError("unknown flow")
    if not row["enabled"]:
        raise ValueError("flow is disabled")
    return _run_steps(room, actor, dict(row), {"manual": True})


def _fire(room, actor, trigger, context):
    # Total-run budget across nested fires: breadth cannot explode.
    if getattr(room, "_twin_budget", None) is None:
        room._twin_budget = [50]
        try:
            _fire_inner(room, actor, trigger, context)
        finally:
            room._twin_budget = None
    else:
        _fire_inner(room, actor, trigger, context)


def _fire_inner(room, actor, trigger, context):
    for flow in _rows(room, "SELECT * FROM twin_flows WHERE trigger=? AND enabled=1",
                      (trigger,)):
        if room._twin_budget[0] <= 0:
            rid = _id()
            room.db.execute("INSERT INTO twin_flow_runs VALUES(?,?,?,?)",
                            (rid, flow["id"], json.dumps(
                                {"error": "flow run budget exhausted"}), _now()))
            room.db.commit(); continue
        room._twin_budget[0] -= 1
        try:
            _run_steps(room, actor, flow, context)
        except Exception:
            pass  # _run_steps already receipted the failure


# -- Dictation desk -------------------------------------------------------
_FILLERS = re.compile(r"\b(um+|uh+|erm+|like,|you know,)\s*", re.I)
_SPOKEN = [(" new paragraph ", "\n\n"), (" new line ", "\n"),
           (" period", "."), (" comma", ","), (" question mark", "?"),
           (" exclamation mark", "!"), (" colon", ":")]


def clean_transcript(raw):
    text = " " + str(raw or "").strip() + " "
    for spoken, mark in _SPOKEN:
        if mark.startswith("\n"):
            continue
        if mark in ",:":
            text = text.replace(spoken, mark + " ")
        else:
            text = re.sub(r"\s" + re.escape(spoken.strip()) +
                          r"(?=\s+(?:new (?:line|paragraph)\b)|\s*$)",
                          mark, text)
    for spoken, mark in _SPOKEN:
        if mark.startswith("\n"):
            text = text.replace(spoken, mark + " ")
    text = _FILLERS.sub("", text)
    text = re.sub(r"\s+([.,?!:])", r"\1", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text).strip()
    text = re.sub(r"(^|[.!?]\s+)([a-z])",
                  lambda m: m.group(1) + m.group(2).upper(), text)
    if text and text[-1] not in ".?!\n":
        text += "."
    return text


def dictation_insert(room, actor, target, raw, source="device"):
    room._require_owner(actor); _ensure(room)
    target = _text(target, "target field", 80)
    raw = _text(raw, "transcript", 8000)
    if source not in {"device", "pasted"}:
        raise ValueError("source must be device or pasted; recognition "
                         "is the device's, never claimed here")
    cleaned = clean_transcript(raw)
    did = _id()
    room.db.execute("INSERT INTO twin_dictation VALUES(?,?,?,?,?,?)",
                    (did, target, raw, cleaned, source, _now()))
    room.db.commit(); room._audit(actor["id"], "twin_dictation", target)
    return {"id": did, "target": target, "cleaned": cleaned,
            "manual": "Speech recognition is the device's (or pasted); "
                      "cleanup + named-target record function here; pasting into "
                      "another app field stays manual."}


# -- Notes blocks + database views ---------------------------------------
def block_add(room, actor, page, type_, text, props=None):
    room._require_owner(actor); _ensure(room)
    if type_ not in BLOCK_TYPES:
        raise ValueError(f"type must be one of {sorted(BLOCK_TYPES)}")
    props = props or {}
    if not isinstance(props, dict):
        raise ValueError("props must be an object")
    _scan(json.dumps(props))
    bid = _id()
    room.db.execute("INSERT INTO twin_blocks VALUES(?,?,?,?,?,0,?)",
                    (bid, _text(page, "page", 80), type_,
                     _text(text, "block text", 4000),
                     json.dumps(props), _now()))
    room.db.commit(); room._audit(actor["id"], "twin_block_add", page)
    return {"id": bid, "page": page, "type": type_}


def block_toggle(room, actor, block_id):
    room._require_owner(actor); _ensure(room)
    row = room.db.execute("SELECT * FROM twin_blocks WHERE id=?",
                          (block_id,)).fetchone()
    if not row:
        raise ValueError("unknown block")
    if row["type"] != "todo":
        raise ValueError("only todo blocks toggle")
    done = 0 if row["done"] else 1
    room.db.execute("UPDATE twin_blocks SET done=? WHERE id=?", (done, block_id))
    room.db.commit(); room._audit(actor["id"], "twin_block_toggle", block_id)
    return {"id": block_id, "done": bool(done)}


def database_view(room, actor, page, filter_prop="", filter_value="",
                  sort_prop="", group_prop=""):
    room._require_owner(actor); _ensure(room)
    rows = _rows(room, "SELECT * FROM twin_blocks WHERE page=? ORDER BY created",
                 (page,))
    for r in rows:
        r["props"] = json.loads(r["props"] or "{}")
    if filter_prop:
        rows = [r for r in rows
                if str(r["props"].get(filter_prop, "")) == str(filter_value)]
    if sort_prop:
        rows.sort(key=lambda r: str(r["props"].get(sort_prop, "")))
    groups = None
    if group_prop:
        groups = {}
        for r in rows:
            groups.setdefault(str(r["props"].get(group_prop, "")), []).append(r)
    return {"page": page, "rows": rows, "groups": groups, "count": len(rows)}


# -- Snapshot / receipt ---------------------------------------------------
def snapshot(room, actor):
    room._require_owner(actor); _ensure(room)
    return {"pipeline": pipeline(room, actor),
            "trial_balance": trial_balance(room, actor),
            "board": board(room, actor),
            "flows": _rows(room, "SELECT id,name,trigger,enabled FROM twin_flows"),
            "flow_runs": _rows(room, "SELECT * FROM twin_flow_runs ORDER BY created"),
            "dictation": _rows(room, "SELECT * FROM twin_dictation ORDER BY created"),
            "pages": [r["page"] for r in _rows(
                room, "SELECT DISTINCT page FROM twin_blocks ORDER BY page")]}


def receipt(room, actor):
    snap = snapshot(room, actor)
    canon = json.dumps(snap, sort_keys=True, default=str)
    return {"sha256": hashlib.sha256(canon.encode()).hexdigest(),
            "counts": {"contacts": len(snap["pipeline"]["contacts"]),
                       "issues": sum(snap["board"]["counts"].values()),
                       "flows": len(snap["flows"]),
                       "dictation": len(snap["dictation"])}}


def counts(room, actor):
    room._require_owner(actor); _ensure(room)
    q = lambda sql: room.db.execute(sql).fetchone()[0]
    stages = {s: q(f"SELECT COUNT(*) FROM twin_deals WHERE stage='{s}'")
              for s in STAGES}
    return {"stages": stages, "contacts": q("SELECT COUNT(*) FROM twin_contacts"),
            "issues": q("SELECT COUNT(*) FROM twin_issues"),
            "notes": q("SELECT COUNT(*) FROM twin_blocks WHERE page='notes'"),
            "flows": q("SELECT COUNT(*) FROM twin_flows")}
