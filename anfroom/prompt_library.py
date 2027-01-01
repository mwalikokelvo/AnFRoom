"""Prompt/recipe library with highlighted swap-ins, filled for real.

A library entry is a reusable prompt (or recipe text) whose variable
parts are swap-ins: ``{{topic}}`` required, ``{{tone:plain}}`` with a
default. The owner creates/edits/deletes entries; any active member can
list, read, fill and export them. Filling actually substitutes: missing
required swap-ins and unknown values are errors, never silent blanks,
and the receipt names what was filled from input vs default. Export is
JSON (round-trips through import) or markdown for copy/paste.

Honest limits: this stores and fills text only — it never sends the
prompt anywhere. Copying to the clipboard happens in the browser UI;
the filled text is always shown so copy failure is visible, not silent.
Secret-shaped bodies/values are refused, same as the rest of the room.
"""
from __future__ import annotations

import json
import re

from .core import _id, _now, _scan

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
SWAP_RE = re.compile(r"\{\{\s*([a-z][a-z0-9_]{0,39})(?::([^{}]{0,200}))?\s*\}\}")
MAX_BODY = 8000

SCHEMA = """
CREATE TABLE IF NOT EXISTS prompt_library(
 id TEXT PRIMARY KEY, slug TEXT UNIQUE, title TEXT, body TEXT,
 tags TEXT, created_by TEXT, created INTEGER, updated INTEGER);
"""

STARTERS = [
    {"slug": "outcome-first-ask", "title": "Outcome-first ask",
     "tags": ["pyramid"],
     "body": ("Outcome: {{outcome}}\nCheck that proves it: {{check}}\n"
              "Constraints: {{constraints:none beyond the house rules}}\n"
              "Example of good: {{example}}\n"
              "Build the smallest thing that passes the check, then show "
              "the receipt.")},
    {"slug": "honest-status", "title": "Honest status report",
     "tags": ["report"],
     "body": ("Report on {{subject}} in this shape only:\n"
              "Done and proven: {{proven}}\n"
              "Built but UNVERIFIED: {{unverified}}\n"
              "Blocked, and on whom: {{blocked:nothing}}\n"
              "Next single step: {{next_step}}")},
]


def _ensure(room):
    room.db.executescript(SCHEMA)
    room.db.commit()


def swap_ins(body):
    """[{name, default|None}] in first-appearance order; conflicts error."""
    found, order = {}, []
    for name, default in SWAP_RE.findall(body or ""):
        default = default if default != "" else None
        if name in found:
            if found[name] != default:
                raise ValueError(
                    f"swap-in {name!r} has conflicting defaults")
            continue
        found[name] = default
        order.append(name)
    return [{"name": n, "default": found[n]} for n in order]


def _validate(slug, title, body, tags):
    if not isinstance(slug, str) or not SLUG_RE.match(slug):
        raise ValueError("slug must be lowercase letters/digits/dashes, 2-64 chars")
    if not isinstance(title, str) or not title.strip() or len(title) > 120:
        raise ValueError("title required, max 120 chars")
    if not isinstance(body, str) or not body.strip() or len(body) > MAX_BODY:
        raise ValueError(f"body required, max {MAX_BODY} chars")
    if "{{" in SWAP_RE.sub("", body):
        raise ValueError("unclosed or malformed swap-in; use {{name}} or {{name:default}}")
    tags = tags or []
    if not isinstance(tags, list) or len(tags) > 12 or not all(
            isinstance(t, str) and 0 < len(t) <= 40 for t in tags):
        raise ValueError("tags must be at most 12 short strings")
    _scan(title, body, " ".join(tags))
    swap_ins(body)  # conflicting defaults fail at write time, not fill time
    return slug, title.strip(), body, sorted(set(tags))


def _row(room, slug):
    row = room.db.execute("SELECT * FROM prompt_library WHERE slug=?",
                          (slug,)).fetchone()
    if not row:
        raise ValueError(f"unknown prompt {slug!r}")
    return dict(row)


def _public(row):
    return {"id": row["id"], "slug": row["slug"], "title": row["title"],
            "body": row["body"], "tags": json.loads(row["tags"] or "[]"),
            "swap_ins": swap_ins(row["body"]),
            "created": row["created"], "updated": row["updated"]}


def create(room, actor, slug, title, body, tags=None):
    room._require_owner(actor)
    slug, title, body, tags = _validate(slug, title, body, tags)
    _ensure(room)
    if room.db.execute("SELECT 1 FROM prompt_library WHERE slug=?",
                       (slug,)).fetchone():
        raise ValueError(f"prompt {slug!r} already exists; update it instead")
    now = _now()
    room.db.execute(
        "INSERT INTO prompt_library VALUES(?,?,?,?,?,?,?,?)",
        (_id(), slug, title, body, json.dumps(tags), actor["id"], now, now))
    room.db.commit()
    room._audit(actor["id"], "prompt_library_create", slug)
    return _public(_row(room, slug))


def update(room, actor, slug, title=None, body=None, tags=None):
    room._require_owner(actor)
    _ensure(room)
    row = _row(room, slug)
    slug, title, body, tags = _validate(
        slug, title if title is not None else row["title"],
        body if body is not None else row["body"],
        tags if tags is not None else json.loads(row["tags"] or "[]"))
    room.db.execute(
        "UPDATE prompt_library SET title=?, body=?, tags=?, updated=?"
        " WHERE slug=?", (title, body, json.dumps(tags), _now(), slug))
    room.db.commit()
    room._audit(actor["id"], "prompt_library_update", slug)
    return _public(_row(room, slug))


def delete(room, actor, slug):
    room._require_owner(actor)
    _ensure(room)
    _row(room, slug)
    room.db.execute("DELETE FROM prompt_library WHERE slug=?", (slug,))
    room.db.commit()
    room._audit(actor["id"], "prompt_library_delete", slug)
    return {"slug": slug, "deleted": True}


def list_entries(room, actor, query=""):
    room._require_active(actor)
    _ensure(room)
    rows = [dict(r) for r in room.db.execute(
        "SELECT * FROM prompt_library ORDER BY slug")]
    if query:
        q = str(query).lower()
        rows = [r for r in rows if q in r["slug"] or q in r["title"].lower()
                or q in (r["tags"] or "").lower()]
    return [_public(r) for r in rows]


def get(room, actor, slug):
    room._require_active(actor)
    _ensure(room)
    return _public(_row(room, slug))


def fill(room, actor, slug, values=None):
    """Substitute swap-ins. Missing required / unknown values are errors."""
    room._require_active(actor)
    _ensure(room)
    entry = _public(_row(room, slug))
    values = values or {}
    if not isinstance(values, dict):
        raise ValueError("values must be an object of swap-in name to text")
    known = {s["name"]: s["default"] for s in entry["swap_ins"]}
    unknown = sorted(set(values) - set(known))
    if unknown:
        raise ValueError(f"unknown swap-ins for {slug!r}: {', '.join(unknown)}")
    filled, from_default, missing = {}, [], []
    for name, default in known.items():
        value = values.get(name)
        if value is None or (isinstance(value, str) and not value.strip()):
            if default is None:
                missing.append(name)
                continue
            value = default
            from_default.append(name)
        if not isinstance(value, str) or len(value) > 2000:
            raise ValueError(f"swap-in {name!r} must be text, max 2000 chars")
        _scan(value)
        filled[name] = value
    if missing:
        raise ValueError(
            f"missing required swap-ins: {', '.join(sorted(missing))}")
    text = SWAP_RE.sub(lambda m: filled[m.group(1)], entry["body"])
    room._audit(actor["id"], "prompt_library_fill", slug)
    return {"slug": slug, "text": text,
            "filled_from_input": sorted(set(filled) - set(from_default)),
            "filled_from_default": sorted(from_default)}


def export(room, actor, slug=None, fmt="json"):
    room._require_active(actor)
    _ensure(room)
    entries = ([_public(_row(room, slug))] if slug
               else [_public(dict(r)) for r in room.db.execute(
                   "SELECT * FROM prompt_library ORDER BY slug")])
    if fmt == "markdown":
        parts = [f"## {e['title']} (`{e['slug']}`)\n\n{e['body']}"
                 for e in entries]
        return {"format": "markdown", "count": len(entries),
                "text": "\n\n".join(parts)}
    if fmt != "json":
        raise ValueError("format must be json or markdown")
    payload = [{"slug": e["slug"], "title": e["title"], "body": e["body"],
                "tags": e["tags"]} for e in entries]
    return {"format": "json", "count": len(entries),
            "text": json.dumps({"prompts": payload}, indent=2)}


def import_entries(room, actor, text):
    """Import a JSON export. Existing slugs are skipped, never overwritten."""
    room._require_owner(actor)
    _ensure(room)
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as e:
        raise ValueError("import text must be the JSON export format") from e
    prompts = data.get("prompts") if isinstance(data, dict) else None
    if not isinstance(prompts, list) or len(prompts) > 100:
        raise ValueError("expected {\"prompts\": [...]} with at most 100 entries")
    created, skipped = [], []
    for item in prompts:
        if not isinstance(item, dict):
            raise ValueError("each prompt must be an object")
        slug = item.get("slug")
        if isinstance(slug, str) and room.db.execute(
                "SELECT 1 FROM prompt_library WHERE slug=?", (slug,)).fetchone():
            skipped.append(slug)
            continue
        created.append(create(room, actor, slug, item.get("title"),
                              item.get("body"), item.get("tags"))["slug"])
    return {"created": created, "skipped_existing": skipped}


def seed_starters(room, actor):
    room._require_owner(actor)
    _ensure(room)
    created = []
    for starter in STARTERS:
        if room.db.execute("SELECT 1 FROM prompt_library WHERE slug=?",
                           (starter["slug"],)).fetchone():
            continue
        created.append(create(room, actor, **starter)["slug"])
    return {"created": created, "total": len(list_entries(room, actor))}
