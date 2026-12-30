"""Agent control room: session board, ACP agent registry, diff review,
delegation receipts. Original implementation.

What is real here:
- Sessions persist in SQLite with a validated status state machine and a
  transition history; the board groups them Needs attention / Working /
  Pinned / Idle & done from that stored state.
- The ACP registry stores owner-added agents (stdio command or HTTP
  endpoint, or the built-in synthetic mock). "Test" performs a real
  ACP-style JSON-RPC `initialize` handshake: stdio agents are spawned
  argv-only (never a shell), owner-only, with a hard timeout and kill;
  HTTP agents get one POST with a capped response. The mock answers
  in-process and is labelled mock in every result and receipt — it never
  claims a real agent answered.
- The diff viewer parses unified diffs server-side (files, +/- counts,
  hunks) and persists per-file included/pending choices on the session.
- Delegation receipts export who/task/status/evidence/diff summary as
  Markdown or JSON, generated from stored state.

Honest limits: registering an agent does not run tasks on it; a passing
handshake proves only that something answered `initialize` at test time.
"""
import json
import os
import re
import shlex
import subprocess
import time
import urllib.request
import uuid
from urllib.parse import urlparse

STATUSES = ("needs_attention", "working", "idle", "done", "failed")
TRANSITIONS = {
    "idle": {"working", "needs_attention"},
    "working": {"needs_attention", "idle", "done", "failed"},
    "needs_attention": {"working", "idle", "done", "failed"},
    "done": {"working"},
    "failed": {"working", "idle"},
}
GROUPS = ("needs_attention", "working", "pinned", "idle_done")
MAX_DIFF_CHARS = 500_000
MAX_FILES = 200
MAX_LINES_PER_FILE = 400
HANDSHAKE_TIMEOUT = 6.0
MAX_RESPONSE = 65_536


def _require_owner(actor):
    if not actor or actor.get("role") != "owner":
        raise PermissionError("owner only")


def _ensure(room):
    room.db.executescript(
        "CREATE TABLE IF NOT EXISTS cr_sessions("
        "id TEXT PRIMARY KEY, title TEXT, agent TEXT, task TEXT,"
        "status TEXT, pinned INTEGER DEFAULT 0, evidence TEXT,"
        "diff TEXT, included TEXT, history TEXT,"
        "created INTEGER, updated INTEGER);"
        "CREATE TABLE IF NOT EXISTS cr_agents("
        "id TEXT PRIMARY KEY, name TEXT UNIQUE, transport TEXT,"
        "target TEXT, last_test TEXT, created INTEGER);")
    room.db.commit()


def _clean(value, cap):
    # Single-line fields only: newlines would let a title/agent name
    # spoof extra lines in the exported receipt.
    return " ".join(str(value or "").split())[:cap]


# ---------------------------------------------------------------- sessions
def _session_row(row):
    return {
        "id": row["id"], "title": row["title"], "agent": row["agent"],
        "task": row["task"], "status": row["status"],
        "pinned": bool(row["pinned"]), "evidence": row["evidence"],
        "has_diff": bool(row["diff"]),
        "included": json.loads(row["included"]) if row["included"] else None,
        "history": json.loads(row["history"] or "[]"),
        "created": row["created"], "updated": row["updated"],
    }


def _get_session(room, session_id):
    row = room.db.execute("SELECT * FROM cr_sessions WHERE id=?",
                          (str(session_id or ""),)).fetchone()
    if row is None:
        raise ValueError("unknown session")
    return row


def group_of(session):
    if session["pinned"]:
        return "pinned"
    if session["status"] in ("needs_attention", "working"):
        return session["status"]
    return "idle_done"


def board(room, actor):
    _require_owner(actor)
    _ensure(room)
    groups = {g: [] for g in GROUPS}
    for row in room.db.execute(
            "SELECT * FROM cr_sessions ORDER BY updated DESC LIMIT 300"):
        s = _session_row(row)
        groups[group_of(s)].append(s)
    return {"groups": groups,
            "counts": {g: len(v) for g, v in groups.items()}}


def create_session(room, actor, args):
    _require_owner(actor)
    _ensure(room)
    title = _clean(args.get("title"), 200)
    if not title:
        raise ValueError("session title required")
    status = args.get("status") or "working"
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    now = int(time.time())
    sid = "crs_" + uuid.uuid4().hex[:12]
    history = [{"from": None, "to": status, "at": now,
                "note": "created"}]
    room.db.execute(
        "INSERT INTO cr_sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (sid, title, _clean(args.get("agent"), 120),
         _clean(args.get("task"), 2000), status,
         1 if args.get("pinned") else 0,
         _clean(args.get("evidence"), 4000), "", None,
         json.dumps(history), now, now))
    room.db.commit()
    return _session_row(_get_session(room, sid))


def transition(room, actor, args):
    _require_owner(actor)
    _ensure(room)
    row = _get_session(room, args.get("session_id"))
    target = args.get("status")
    if target not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    current = row["status"]
    if target != current and target not in TRANSITIONS[current]:
        raise ValueError(
            f"cannot move {current} -> {target}; allowed: "
            f"{sorted(TRANSITIONS[current])}")
    now = int(time.time())
    history = json.loads(row["history"] or "[]")
    history.append({"from": current, "to": target, "at": now,
                    "note": _clean(args.get("note"), 300)})
    evidence = _clean(args.get("evidence"), 4000) or row["evidence"]
    room.db.execute(
        "UPDATE cr_sessions SET status=?, evidence=?, history=?,"
        " updated=? WHERE id=?",
        (target, evidence, json.dumps(history[-100:]), now, row["id"]))
    room.db.commit()
    return _session_row(_get_session(room, row["id"]))


def set_pinned(room, actor, args):
    _require_owner(actor)
    _ensure(room)
    row = _get_session(room, args.get("session_id"))
    if not isinstance(args.get("pinned"), bool):
        raise ValueError("pinned must be true or false")
    room.db.execute(
        "UPDATE cr_sessions SET pinned=?, updated=? WHERE id=?",
        (1 if args["pinned"] else 0, int(time.time()), row["id"]))
    room.db.commit()
    return _session_row(_get_session(room, row["id"]))


def delete_session(room, actor, args):
    _require_owner(actor)
    _ensure(room)
    row = _get_session(room, args.get("session_id"))
    room.db.execute("DELETE FROM cr_sessions WHERE id=?", (row["id"],))
    room.db.commit()
    return {"deleted": row["id"]}


# ------------------------------------------------------------------- diffs
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_diff(text):
    """Parse a unified diff into files with typed lines and counts."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("diff text required")
    if len(text) > MAX_DIFF_CHARS:
        raise ValueError(f"diff over {MAX_DIFF_CHARS} chars; split it")
    files, current = [], None
    old_left = new_left = 0  # hunk lines still owed per side

    def new_file(old, new):
        nonlocal current
        if len(files) >= MAX_FILES:
            raise ValueError(f"diff over {MAX_FILES} files; split it")
        current = {"old_path": old, "path": new, "additions": 0,
                   "deletions": 0, "binary": False, "truncated": False,
                   "lines": []}
        files.append(current)

    def add_line(kind, content):
        if kind == "add":
            current["additions"] += 1
        elif kind == "del":
            current["deletions"] += 1
        if len(current["lines"]) < MAX_LINES_PER_FILE:
            current["lines"].append({"kind": kind, "text": content[:500]})
        else:
            current["truncated"] = True

    for raw in text.splitlines():
        if (old_left > 0 or new_left > 0) and current is not None:
            if raw.startswith("+"):
                add_line("add", raw[1:]); new_left -= 1
            elif raw.startswith("-"):
                add_line("del", raw[1:]); old_left -= 1
            elif raw.startswith("\\"):
                add_line("meta", raw)
            else:
                add_line("context", raw[1:] if raw.startswith(" ") else raw)
                old_left -= 1; new_left -= 1
            continue
        if raw.startswith("diff --git "):
            parts = raw.split(" ")
            old = parts[2][2:] if len(parts) > 3 and parts[2].startswith("a/") else ""
            new = parts[3][2:] if len(parts) > 3 and parts[3].startswith("b/") else old
            new_file(old, new)
            continue
        if raw.startswith("--- "):
            path = raw[4:].strip()
            if current is None or current["lines"]:
                new_file("" if path == "/dev/null" else path.removeprefix("a/"), "")
            elif path != "/dev/null":
                current["old_path"] = path.removeprefix("a/")
            continue
        if raw.startswith("+++ "):
            path = raw[4:].strip()
            if current is None:
                new_file("", "")
            current["path"] = (current["old_path"] if path == "/dev/null"
                               else path.removeprefix("b/"))
            continue
        if current is None:
            continue
        if raw.startswith("Binary files") or raw.startswith("GIT binary patch"):
            current["binary"] = True
            continue
        if raw.startswith(("index ", "new file", "deleted file",
                           "similarity", "rename from", "rename to",
                           "old mode", "new mode")):
            if raw.startswith("rename to "):
                current["path"] = raw[len("rename to "):].strip()
            if raw.startswith("rename from "):
                current["old_path"] = raw[len("rename from "):].strip()
            continue
        m = _HUNK.match(raw)
        if m:
            add_line("hunk", raw)
            old_left = int(m.group(2) or 1)
            new_left = int(m.group(4) or 1)
        elif raw.startswith("+"):
            add_line("add", raw[1:])
        elif raw.startswith("-"):
            add_line("del", raw[1:])
        elif raw.startswith("\\"):
            add_line("meta", raw)
        elif raw.startswith(" ") or raw == "":
            add_line("context", raw[1:] if raw else "")
    files = [f for f in files if f["path"] or f["old_path"]]
    if not files:
        raise ValueError("no file diffs found in that text")
    for f in files:
        f["path"] = f["path"] or f["old_path"]
    return {"files": files,
            "additions": sum(f["additions"] for f in files),
            "deletions": sum(f["deletions"] for f in files)}


def attach_diff(room, actor, args):
    _require_owner(actor)
    _ensure(room)
    row = _get_session(room, args.get("session_id"))
    parsed = parse_diff(args.get("diff") or "")
    room.db.execute(
        "UPDATE cr_sessions SET diff=?, included=NULL, updated=?"
        " WHERE id=?",
        (args["diff"], int(time.time()), row["id"]))
    room.db.commit()
    return {"session_id": row["id"], **parsed,
            "included": [f["path"] for f in parsed["files"]]}


def session_diff(room, actor, args):
    _require_owner(actor)
    _ensure(room)
    row = _get_session(room, args.get("session_id"))
    if not row["diff"]:
        return {"session_id": row["id"], "files": [], "additions": 0,
                "deletions": 0, "included": [],
                "note": "no diff attached yet"}
    parsed = parse_diff(row["diff"])
    included = (json.loads(row["included"]) if row["included"]
                else [f["path"] for f in parsed["files"]])
    for f in parsed["files"]:
        f["included"] = f["path"] in included
    return {"session_id": row["id"], **parsed, "included": included}


def set_included(room, actor, args):
    _require_owner(actor)
    _ensure(room)
    row = _get_session(room, args.get("session_id"))
    if not row["diff"]:
        raise ValueError("attach a diff before choosing files")
    paths = {f["path"] for f in parse_diff(row["diff"])["files"]}
    included = args.get("included")
    if not isinstance(included, list) or not all(
            isinstance(p, str) for p in included):
        raise ValueError("included must be a list of file paths")
    unknown = [p for p in included if p not in paths]
    if unknown:
        raise ValueError(f"not in this diff: {unknown[:3]}")
    room.db.execute(
        "UPDATE cr_sessions SET included=?, updated=? WHERE id=?",
        (json.dumps(sorted(set(included))), int(time.time()), row["id"]))
    room.db.commit()
    return session_diff(room, actor, {"session_id": row["id"]})


# ------------------------------------------------------------- ACP registry
def _validate_agent(name, transport, target):
    name = _clean(name, 80)
    if not name:
        raise ValueError("agent name required")
    if transport not in ("stdio", "http", "mock"):
        raise ValueError("transport must be stdio, http or mock")
    target = _clean(target, 500)
    if transport == "mock":
        target = "synthetic-mock"
    elif transport == "stdio":
        if not target:
            raise ValueError("stdio agent needs a command")
        argv = _argv(target)
        if not argv:
            raise ValueError("stdio command is empty")
    else:
        url = urlparse(target)
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ValueError("endpoint must be an http(s) URL")
        if url.username or url.password:
            raise ValueError("no credentials in the endpoint URL")
    return name, transport, target


def _argv(command):
    parts = shlex.split(command, posix=(os.name != "nt"))
    if os.name == "nt":
        parts = [p.strip('"') for p in parts]
    return [p for p in parts if p]


def add_agent(room, actor, args):
    _require_owner(actor)
    _ensure(room)
    name, transport, target = _validate_agent(
        args.get("name"), args.get("transport"), args.get("target"))
    if room.db.execute("SELECT 1 FROM cr_agents WHERE name=?",
                       (name,)).fetchone():
        raise ValueError(f"agent {name!r} already registered")
    aid = "cra_" + uuid.uuid4().hex[:12]
    room.db.execute("INSERT INTO cr_agents VALUES (?,?,?,?,NULL,?)",
                    (aid, name, transport, target, int(time.time())))
    room.db.commit()
    return {"id": aid, "name": name, "transport": transport,
            "target": target, "last_test": None,
            "mock": transport == "mock"}


def list_agents(room, actor):
    _require_owner(actor)
    _ensure(room)
    agents = []
    for row in room.db.execute(
            "SELECT * FROM cr_agents ORDER BY name LIMIT 100"):
        agents.append({
            "id": row["id"], "name": row["name"],
            "transport": row["transport"], "target": row["target"],
            "mock": row["transport"] == "mock",
            "last_test": json.loads(row["last_test"])
            if row["last_test"] else None})
    return {"agents": agents}


def remove_agent(room, actor, args):
    _require_owner(actor)
    _ensure(room)
    row = room.db.execute("SELECT * FROM cr_agents WHERE id=?",
                          (str(args.get("agent_id") or ""),)).fetchone()
    if row is None:
        raise ValueError("unknown agent")
    room.db.execute("DELETE FROM cr_agents WHERE id=?", (row["id"],))
    room.db.commit()
    return {"removed": row["name"]}


def _initialize_request():
    return {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": 1,
                       "clientCapabilities": {},
                       "clientInfo": {"name": "agent-control-room",
                                      "version": "1"}}}


def _judge_handshake(payload, mock):
    """payload: parsed JSON-RPC response or None. Returns test verdict."""
    label = "mock (synthetic, in-process)" if mock else "real handshake"
    if not isinstance(payload, dict):
        return {"ok": False, "mock": mock,
                "detail": f"{label}: no JSON-RPC response object"}
    if payload.get("error"):
        err = payload["error"]
        msg = err.get("message") if isinstance(err, dict) else str(err)
        return {"ok": False, "mock": mock,
                "detail": f"{label}: agent returned error: "
                          f"{str(msg)[:200]}"}
    result = payload.get("result")
    if not isinstance(result, dict):
        return {"ok": False, "mock": mock,
                "detail": f"{label}: response has no result object"}
    info = result.get("agentInfo") or {}
    agent_name = _clean(info.get("name"), 80) if isinstance(info, dict) else ""
    return {"ok": True, "mock": mock,
            "protocol_version": result.get("protocolVersion"),
            "agent_name": agent_name,
            "detail": f"{label}: initialize answered"
                      + (f" by {agent_name}" if agent_name else "")}


def _test_stdio(target):
    argv = _argv(target)
    line = json.dumps(_initialize_request()) + "\n"
    try:
        proc = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, shell=False, text=True)
    except OSError as e:
        return {"ok": False, "mock": False,
                "detail": f"real handshake: could not start "
                          f"{argv[0]!r}: {e.strerror or e}"}
    # Bounded read: a spewing agent must not buffer unbounded stdout
    # in this process. Read at most MAX_RESPONSE chars, then kill.
    import threading
    chunks = []

    def _reader():
        try:
            while sum(len(c) for c in chunks) <= MAX_RESPONSE:
                chunk = proc.stdout.read(4096)
                if not chunk:
                    break
                chunks.append(chunk)
        except (OSError, ValueError):
            pass

    reader = threading.Thread(target=_reader, daemon=True)
    reader.start()
    try:
        proc.stdin.write(line)
        proc.stdin.close()
    except (OSError, ValueError):
        pass
    reader.join(HANDSHAKE_TIMEOUT)
    if proc.poll() is None:
        proc.kill()
    proc.wait(timeout=5)
    reader.join(1)
    out = "".join(chunks)[:MAX_RESPONSE]
    if not out.strip():
        return {"ok": False, "mock": False,
                "detail": "real handshake: no reply within "
                          f"{HANDSHAKE_TIMEOUT:.0f}s; process killed"}
    for candidate in out.splitlines()[:20]:
        try:
            return _judge_handshake(json.loads(candidate), mock=False)
        except ValueError:
            continue
    return {"ok": False, "mock": False,
            "detail": "real handshake: reply was not JSON-RPC"}


def _test_http(target):
    body = json.dumps(_initialize_request()).encode()
    req = urllib.request.Request(
        target, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=HANDSHAKE_TIMEOUT) as resp:
            raw = resp.read(MAX_RESPONSE + 1)
    except Exception as e:  # URLError/HTTPError/timeout: report, never raise
        return {"ok": False, "mock": False,
                "detail": f"real handshake: request failed: "
                          f"{str(e)[:200]}"}
    if len(raw) > MAX_RESPONSE:
        return {"ok": False, "mock": False,
                "detail": "real handshake: response over size cap"}
    try:
        return _judge_handshake(json.loads(raw.decode("utf-8", "replace")),
                                mock=False)
    except ValueError:
        return {"ok": False, "mock": False,
                "detail": "real handshake: reply was not JSON-RPC"}


def _test_mock():
    return _judge_handshake(
        {"jsonrpc": "2.0", "id": 1,
         "result": {"protocolVersion": 1,
                    "agentInfo": {"name": "synthetic-mock"},
                    "agentCapabilities": {}}}, mock=True)


def test_agent(room, actor, args):
    _require_owner(actor)
    _ensure(room)
    row = room.db.execute("SELECT * FROM cr_agents WHERE id=?",
                          (str(args.get("agent_id") or ""),)).fetchone()
    if row is None:
        raise ValueError("unknown agent")
    started = time.time()
    if row["transport"] == "mock":
        verdict = _test_mock()
    elif row["transport"] == "stdio":
        verdict = _test_stdio(row["target"])
    else:
        verdict = _test_http(row["target"])
    verdict = {**verdict, "agent": row["name"],
               "transport": row["transport"], "at": int(time.time()),
               "ms": round((time.time() - started) * 1000)}
    room.db.execute("UPDATE cr_agents SET last_test=? WHERE id=?",
                    (json.dumps(verdict), row["id"]))
    room.db.commit()
    return verdict


# ----------------------------------------------------------------- receipt
def receipt(room, actor, args):
    _require_owner(actor)
    _ensure(room)
    row = _get_session(room, args.get("session_id"))
    s = _session_row(row)
    diff = session_diff(room, actor, {"session_id": row["id"]})
    included_files = [f for f in diff["files"] if f.get("included")]
    data = {
        "kind": "delegation-receipt", "version": 1,
        "generated_at": int(time.time()),
        "session": {k: s[k] for k in
                    ("id", "title", "agent", "task", "status", "pinned",
                     "evidence", "created", "updated")},
        "group": group_of(s),
        "diff": {
            "files_total": len(diff["files"]),
            "files_included": [f["path"] for f in included_files],
            "files_pending": [f["path"] for f in diff["files"]
                              if not f.get("included")],
            "additions_included": sum(f["additions"]
                                      for f in included_files),
            "deletions_included": sum(f["deletions"]
                                      for f in included_files),
        },
        "history": s["history"],
        "note": "Generated from stored control-room state. Status and "
                "evidence are as recorded; a receipt does not prove "
                "the work itself was verified.",
    }
    lines = [
        f"# Delegation receipt — {s['title']}", "",
        f"- Agent: {s['agent'] or '(unnamed)'}",
        f"- Task: {s['task'] or '(none recorded)'}",
        f"- Status: {s['status']} (group: {data['group']})"
        + (" · pinned" if s["pinned"] else ""),
        f"- Evidence: {s['evidence'] or '(none recorded)'}",
        f"- Diff: {len(included_files)}/{len(diff['files'])} files "
        f"included, +{data['diff']['additions_included']}"
        f"/-{data['diff']['deletions_included']} in included files",
    ]
    if data["diff"]["files_pending"]:
        lines.append("- Pending files: "
                     + ", ".join(data["diff"]["files_pending"]))
    lines += ["", "## Transitions"]
    for h in s["history"]:
        lines.append(f"- {h.get('from') or '∅'} → {h.get('to')}"
                     + (f" — {h['note']}" if h.get("note") else ""))
    lines += ["", f"_{data['note']}_"]
    return {"receipt": data, "markdown": "\n".join(lines) + "\n"}
