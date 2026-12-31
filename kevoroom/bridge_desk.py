"""Bridge Desk: paste a legacy schema/evidence map, preview the typed
contract, and export a gated-write checklist.

Original implementation. This desk is a preview/planner surface, labelled
as such: it never opens a database, never executes SQL, and never writes
anywhere. The functioning bridge (REST localhost / MCP stdio / CLI,
read-only by default, writes gated behind explicit approval + backup +
audit receipt) is the bridge-builder tool; this desk prepares and checks
the paperwork for it. Paste input is parsed as text only.
"""
from __future__ import annotations

import hashlib
import json
import re

MAX_PASTE_CHARS = 200_000
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\Z")
SENSITIVE_RE = re.compile(
    r"(pass(word|wd)?|secret|token|api[_-]?key|private|credential|ssn|salt|hash)",
    re.I)
CREATE_RE = re.compile(
    r"CREATE\s+(TABLE|VIEW)\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"`\[]?"
    r"([A-Za-z_][A-Za-z0-9_]*)[\"`\]]?\s*(?:\((.*?)\)\s*)?(?:AS\s+.*?)?;",
    re.I | re.S)
FK_RE = re.compile(
    r"FOREIGN\s+KEY\s*\(\s*[\"`\[]?([A-Za-z_][A-Za-z0-9_]*)[\"`\]]?\s*\)"
    r"\s*REFERENCES\s+[\"`\[]?([A-Za-z_][A-Za-z0-9_]*)[\"`\]]?"
    r"\s*\(\s*[\"`\[]?([A-Za-z_][A-Za-z0-9_]*)[\"`\]]?\s*\)", re.I)
SKIP_PREFIXES = ("PRIMARY", "FOREIGN", "UNIQUE", "CHECK", "CONSTRAINT", "KEY",
                 "INDEX")

CHECKLIST_ITEMS = [
    ("owner_approval", "Owner explicitly approved this write path "
     "(reads approval is not write approval)"),
    ("contract_current", "Contract regenerated from current schema; "
     "source hash matches the live database"),
    ("relations_verified", "Every relation this write depends on is "
     "declared or owner-verified (no inferred guesses)"),
    ("approval_token", "Approval token file created (0600), token not "
     "committed, printed, or shared"),
    ("backup", "Pre-write backup taken and its SHA-256 recorded; "
     "restore rehearsed on a copy"),
    ("synthetic_rehearsal", "Same write rehearsed end-to-end on synthetic "
     "data with receipt"),
    ("receipt_destination", "Audit receipt destination set and append-only"),
    ("rollback_plan", "Rollback plan named (restore backup / inverse op)"),
]


class BridgeDeskError(ValueError):
    pass


def _json_type(declared):
    d = (declared or "").upper()
    if "INT" in d:
        return "integer"
    if any(k in d for k in ("REAL", "FLOA", "DOUB", "NUM")):
        return "number"
    if "BOOL" in d:
        return "boolean"
    return "string"


def _split_top_level(body):
    parts, depth, current = [], 0, ""
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += ch
    if current.strip():
        parts.append(current)
    return parts


def parse_schema(text):
    """Accept pasted CREATE TABLE/VIEW DDL or an inspector evidence JSON.
    Returns {name: {kind, columns:[{name,declared_type,not_null,pk}],
    declared_fks:[...]}}. Text only; nothing is executed."""
    if not isinstance(text, str) or not text.strip():
        raise BridgeDeskError("paste a schema (CREATE TABLE ...) or evidence JSON")
    if len(text) > MAX_PASTE_CHARS:
        raise BridgeDeskError(f"paste too large (>{MAX_PASTE_CHARS} chars)")
    stripped = text.strip()
    if stripped.startswith("{"):
        return _parse_evidence_json(stripped)
    tables = {}
    for kind, name, body in CREATE_RE.findall(text):
        body = body or ""
        columns, fks = [], []
        for part in _split_top_level(body):
            part = part.strip()
            if not part:
                continue
            fk = FK_RE.search(part)
            if fk:
                fks.append({"column": fk.group(1), "ref_table": fk.group(2),
                            "ref_column": fk.group(3), "confidence": 1.0,
                            "evidence": "declared FOREIGN KEY in pasted DDL"})
                continue
            if part.upper().startswith(SKIP_PREFIXES):
                continue
            m = re.match(r"[\"`\[]?([A-Za-z_][A-Za-z0-9_]*)[\"`\]]?\s+"
                         r"([A-Za-z]+(?:\s*\([^)]*\))?)?(.*)$", part, re.S)
            if not m:
                continue
            rest = (m.group(3) or "").upper()
            columns.append({
                "name": m.group(1),
                "declared_type": (m.group(2) or "").strip(),
                "not_null": "NOT NULL" in rest,
                "pk": "PRIMARY KEY" in rest,
            })
        if columns or kind.upper() == "VIEW":
            tables[name] = {"kind": kind.lower(), "columns": columns,
                            "declared_fks": fks}
    if not tables:
        raise BridgeDeskError(
            "no CREATE TABLE/VIEW found; paste DDL or evidence JSON")
    return tables


def _parse_evidence_json(text):
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise BridgeDeskError(f"evidence JSON does not parse: {exc}")
    tables = {}
    for entry in (data.get("tables") or []) + (data.get("views") or []):
        name = entry.get("name", "")
        if not IDENT_RE.match(name):
            continue
        tables[name] = {
            "kind": entry.get("kind", "table"),
            "columns": [{"name": c["name"],
                         "declared_type": c.get("declared_type", ""),
                         "not_null": bool(c.get("not_null")),
                         "pk": bool(c.get("pk_position"))}
                        for c in entry.get("columns", [])
                        if IDENT_RE.match(c.get("name", ""))],
            "declared_fks": entry.get("declared_fks", []),
        }
    if not tables:
        raise BridgeDeskError("evidence JSON has no tables/views")
    return tables


def contract_preview(text, name="legacy-bridge"):
    """Typed contract preview from pasted schema/evidence. Read-only
    default; sensitive columns flagged and excluded; relations carry
    confidence + evidence (paste-only inference is labelled unverified)."""
    schema = parse_schema(text)
    tables = {}
    for tname, t in schema.items():
        props = {}
        for c in t["columns"]:
            sensitive = bool(SENSITIVE_RE.search(c["name"]))
            props[c["name"]] = {
                "type": _json_type(c["declared_type"]),
                "declared_type": c["declared_type"],
                "nullable": not (c["not_null"] or c["pk"]),
                "sensitive": sensitive,
                "readable": not sensitive,
                "writable": t["kind"] == "table" and not sensitive,
            }
        tables[tname] = {
            "kind": t["kind"],
            "primary_key": [c["name"] for c in t["columns"] if c["pk"]],
            "properties": props,
            "operations": ["list", "get"] + (
                ["insert", "update", "delete"] if t["kind"] == "table" else []),
            "write_policy": "gated: explicit approval + approval token + "
                            "backup + audit receipt",
        }
    relations = []
    for tname, t in schema.items():
        for fk in t["declared_fks"]:
            relations.append({
                "from": f"{tname}.{fk['column']}",
                "to": f"{fk['ref_table']}.{fk['ref_column']}",
                "confidence": 1.0, "evidence": fk["evidence"]})
    return {
        "contract": "bridge-builder/1-preview", "name": name,
        "default_mode": "read-only",
        "preview_only": True,
        "note": "Preview from pasted text. The bridge itself runs in the "
                "bridge-builder tool against the real database, read-only "
                "by default; this desk opens no database and writes nothing.",
        "paste_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "tables": tables, "relations": relations,
        "sensitive_columns": [f"{t}.{c}" for t, tv in tables.items()
                              for c, p in tv["properties"].items()
                              if p["sensitive"]],
    }


def gated_write_checklist(preview, table, op, checked=None):
    """Checklist state for one proposed gated write. Refuses views and
    unknown tables/ops; ready only when every item is checked."""
    checked = set(checked or [])
    t = preview["tables"].get(table)
    if t is None:
        raise BridgeDeskError(f"unknown table: {table}")
    if op not in ("insert", "update", "delete"):
        raise BridgeDeskError(f"op must be insert/update/delete, got {op!r}")
    if t["kind"] != "table":
        raise BridgeDeskError(f"{table} is a view; writes refused")
    items = [{"id": item_id, "label": label, "checked": item_id in checked}
             for item_id, label in CHECKLIST_ITEMS]
    missing = [i["id"] for i in items if not i["checked"]]
    return {"table": table, "op": op, "items": items, "missing": missing,
            "ready": not missing,
            "gate": "bridge started with --allow-writes + approval token "
                    "matching token file + pre-write backup + audit receipt"}


def export_checklist(preview, table, op, checked=None):
    """Functioning export: always returns real markdown + JSON content.
    Stamped NOT READY (with missing items named) until fully checked —
    the export never claims readiness it has not earned."""
    state = gated_write_checklist(preview, table, op, checked)
    stamp = "READY" if state["ready"] else "NOT READY"
    lines = [
        f"# Gated-write checklist — {table} {op} [{stamp}]",
        "",
        f"Contract preview: {preview['name']} "
        f"(paste sha256 {preview['paste_sha256'][:16]}…, read-only default)",
        f"Gate: {state['gate']}",
        "",
    ]
    for item in state["items"]:
        lines.append(f"- [{'x' if item['checked'] else ' '}] {item['label']}")
    if state["missing"]:
        lines += ["", "Missing before any write: "
                  + ", ".join(state["missing"])]
    lines += ["", "Exported from Bridge Desk (preview/planner). The write "
              "itself runs only in the bridge-builder tool under the gate "
              "above, leaving backup + audit receipt."]
    return {"filename": f"bridge-checklist-{table}-{op}.md",
            "markdown": "\n".join(lines) + "\n",
            "json": {"stamp": stamp, **state},
            "ready": state["ready"]}
