"""F17 group A functioning slices — original code, local only.

Three mechanisms studied from outside products, rebuilt originally:

1. Feed-the-brain memory (Ultron/Darwin study): remember a note,
   recall it later by search, and surface still-open items from it.
   Storage is a local SQLite file the caller owns. No cloud, no
   account, no bundled data: a fresh store starts empty.

2. Morning digest preset + per-call log (OpenJarvis study): sectioned
   digest built from caller-supplied local data, cached by day and
   section set, with history. Speech is MANUAL by design: this module
   returns the exact text to read aloud and labels it; it never calls
   a cloud voice. The call log records tokens/latency the caller
   measured; energy is reported "not measurable here" unless the
   caller supplies a measured value — never invented.

3. Declarative interface remix (Ryu study): a manifest may only pick
   a built-in renderer, layout, accent colour and density. Anything
   else (code, URLs, unknown renderers) is rejected, so a remix can
   restyle a view but can never run anything.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time

MAX_TEXT = 4000
OPEN_MARKERS = ("todo", "waiting", "blocked", "follow up", "follow-up",
                "still open", "next step")


# ---------------------------------------------------------------- memory
class BrainStore:
    """Local remember/recall store. One SQLite file, caller-owned."""

    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS notes("
            "id INTEGER PRIMARY KEY, text TEXT NOT NULL, tags TEXT NOT NULL,"
            " created REAL NOT NULL)")
        self.db.commit()

    def remember(self, text, tags=(), now=None):
        text = (text or "").strip()
        if not text:
            raise ValueError("nothing to remember: text is empty")
        if len(text) > MAX_TEXT:
            raise ValueError(f"note too long (max {MAX_TEXT} chars)")
        clean_tags = sorted({str(t).strip().lower() for t in tags
                             if str(t).strip()})[:12]
        cur = self.db.execute(
            "INSERT INTO notes(text,tags,created) VALUES(?,?,?)",
            (text, json.dumps(clean_tags), now or time.time()))
        self.db.commit()
        return {"id": cur.lastrowid, "text": text, "tags": clean_tags,
                "receipt": f"remembered note #{cur.lastrowid} locally"}

    def recall(self, query, limit=10):
        words = [w for w in re.findall(r"[a-z0-9]+", (query or "").lower())
                 if len(w) > 2]
        if not words:
            return []
        rows = self.db.execute(
            "SELECT id,text,tags,created FROM notes ORDER BY created DESC"
        ).fetchall()
        scored = []
        for nid, text, tags, created in rows:
            hay = text.lower() + " " + tags.lower()
            score = sum(hay.count(w) for w in words)
            if score:
                scored.append((score, created, {
                    "id": nid, "text": text, "tags": json.loads(tags),
                    "score": score}))
        scored.sort(key=lambda s: (-s[0], -s[1]))
        return [item for _, _, item in scored[:max(1, min(limit, 50))]]

    def open_items(self, limit=20):
        """Notes that say work is still open — the 'act on it' surface."""
        rows = self.db.execute(
            "SELECT id,text FROM notes ORDER BY created DESC").fetchall()
        out = []
        for nid, text in rows:
            low = text.lower()
            hits = [m for m in OPEN_MARKERS if m in low]
            if hits and "done" not in low and "finished" not in low:
                out.append({"id": nid, "text": text, "why": hits})
            if len(out) >= limit:
                break
        return out

    def count(self):
        return self.db.execute("SELECT COUNT(*) FROM notes").fetchone()[0]


# ---------------------------------------------------------------- digest
DIGEST_SECTIONS = ("needs_you", "in_flight", "blocked", "done")
SECTION_TITLES = {"needs_you": "Needs you", "in_flight": "In flight",
                  "blocked": "Blocked", "done": "Done"}


def is_good_morning(text):
    return bool(re.search(r"\bgood\s+morning\b", (text or "").lower()))


class MorningDigest:
    """Sectioned digest with day cache + history. Speech stays manual."""

    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS digests("
            "cache_key TEXT PRIMARY KEY, day TEXT NOT NULL,"
            " body TEXT NOT NULL, created REAL NOT NULL)")
        self.db.commit()

    def build(self, day, sections, enabled=DIGEST_SECTIONS, now=None):
        enabled = tuple(s for s in DIGEST_SECTIONS if s in enabled)
        if not enabled:
            raise ValueError("enable at least one digest section")
        data = {s: [str(x).strip() for x in (sections.get(s) or [])
                    if str(x).strip()][:20] for s in enabled}
        key_src = day + "|" + ",".join(enabled) + "|" + json.dumps(
            data, sort_keys=True)
        cache_key = hashlib.sha256(key_src.encode()).hexdigest()
        hit = self.db.execute(
            "SELECT body FROM digests WHERE cache_key=?",
            (cache_key,)).fetchone()
        if hit:
            return {**json.loads(hit[0]), "cached": True}
        lines, spoken = [], []
        for s in enabled:
            items = data[s]
            lines.append(f"{SECTION_TITLES[s]}: {len(items)}")
            lines += [f"- {i}" for i in items]
            spoken.append(
                f"{SECTION_TITLES[s]}: "
                + ("; ".join(items) if items else "nothing") + ".")
        body = {
            "day": day, "sections": enabled, "counts":
                {s: len(data[s]) for s in enabled},
            "text": "\n".join(lines),
            "spoken_text": "Good morning. " + " ".join(spoken),
            "speech": "manual: read the spoken text aloud or paste it "
                      "into a local voice; no cloud voice is called",
            "cached": False,
        }
        self.db.execute(
            "INSERT OR REPLACE INTO digests VALUES(?,?,?,?)",
            (cache_key, day, json.dumps(body), now or time.time()))
        self.db.commit()
        return body

    def history(self, limit=14):
        rows = self.db.execute(
            "SELECT day,created FROM digests ORDER BY created DESC"
            " LIMIT ?", (max(1, min(limit, 60)),)).fetchall()
        return [{"day": d, "created": c} for d, c in rows]


class CallLog:
    """Per-call tokens/latency the caller measured. Energy honest."""

    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS calls("
            "id INTEGER PRIMARY KEY, label TEXT, tokens INTEGER,"
            " latency_ms INTEGER, energy_wh REAL, created REAL)")
        self.db.commit()

    def record(self, label, tokens, latency_ms, energy_wh=None, now=None):
        if tokens < 0 or latency_ms < 0:
            raise ValueError("tokens and latency cannot be negative")
        cur = self.db.execute(
            "INSERT INTO calls(label,tokens,latency_ms,energy_wh,created)"
            " VALUES(?,?,?,?,?)",
            (str(label)[:80], int(tokens), int(latency_ms),
             None if energy_wh is None else float(energy_wh),
             now or time.time()))
        self.db.commit()
        return {"id": cur.lastrowid,
                "energy": ("measured" if energy_wh is not None
                           else "not measurable here — not estimated")}

    def summary(self):
        row = self.db.execute(
            "SELECT COUNT(*),COALESCE(SUM(tokens),0),"
            "COALESCE(AVG(latency_ms),0),COUNT(energy_wh),"
            "COALESCE(SUM(energy_wh),0) FROM calls").fetchone()
        return {"calls": row[0], "tokens": row[1],
                "avg_latency_ms": round(row[2], 1),
                "energy_measured_calls": row[3],
                "energy_wh_total": row[4] if row[3] else None,
                "energy_note": "energy shown only where measured; "
                               "no leaderboard, nothing uploaded"}


# ---------------------------------------------------------------- remix
RENDERERS = ("table", "board", "inbox", "graph", "timeline",
             "messenger", "arena", "mission", "focus")
LAYOUTS = ("list", "grid", "columns")
DENSITIES = ("comfortable", "compact")
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_ALLOWED_KEYS = {"name", "renderer", "layout", "accent", "density",
                 "hide_details"}


def validate_remix(manifest):
    """Return a safe view config or raise. Declarative only: a remix
    picks among built-ins; it cannot carry code, URLs or new views."""
    if not isinstance(manifest, dict):
        raise ValueError("remix manifest must be an object")
    extra = set(manifest) - _ALLOWED_KEYS
    if extra:
        raise ValueError(f"remix keys not allowed: {sorted(extra)}")
    renderer = manifest.get("renderer", "table")
    if renderer not in RENDERERS:
        raise ValueError(f"unknown renderer: {renderer!r}")
    layout = manifest.get("layout", "list")
    if layout not in LAYOUTS:
        raise ValueError(f"unknown layout: {layout!r}")
    density = manifest.get("density", "comfortable")
    if density not in DENSITIES:
        raise ValueError(f"unknown density: {density!r}")
    accent = manifest.get("accent", "#2e7d5b")
    if not _HEX.match(str(accent)):
        raise ValueError("accent must be a #rrggbb colour")
    name = re.sub(r"[<>&\"']", "", str(manifest.get("name", "My view"))
                  ).strip()[:60]
    if not name:
        raise ValueError("remix needs a name")
    return {"name": name, "renderer": renderer, "layout": layout,
            "accent": accent.lower(), "density": density,
            "hide_details": bool(manifest.get("hide_details", False)),
            "receipt": f"remix '{name}' restyles the {renderer} view; "
                       "it runs no code"}
