"""Paved Paths — watch what people actually do, then pave it.

Adopted Dec 28, 2026 from a 43s clip: "Don't design the system.
Watch people... let them walk through the grass... then pave the
dirt paths, because those are where people are going to be. That
is the least friction environment." Original implementation.

Pure logic mirror of the browser panel (static/paved-paths.js):
on-device counts of named destinations only, no content, no
network. A dirt path emerges after 3 uses in 14 days; paving pins
a one-tap shortcut; dismissal suppresses until use doubles;
manual paths are labelled manual. Safety fence the clip omits:
destructive / sending / paying destinations are never recorded
and can never be paved.
"""
import json
import re

DAY_MS = 86400000
UNSAFE = re.compile(
    r"(delete|remove|erase|destroy|pay|buy|purchase|checkout|send|"
    r"submit|reset|uninstall|sign.?out|log.?out|clear|wipe|archive|"
    r"block|report|publish|post|share|upload|download|install|"
    r"update|merge|release|approve|reject|confirm)", re.I)
ID_OK = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,79}$")


def clean_label(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()[:80]


def is_safe_target(path_id, label):
    return bool(ID_OK.match(str(path_id or ""))) and not UNSAFE.search(
        f"{path_id} {clean_label(label)}")


def create_state(raw=None):
    state = {"v": 1, "recording": True, "paths": {}}
    if not isinstance(raw, dict):
        return state
    if raw.get("recording") is False:
        state["recording"] = False
    paths = raw.get("paths") if isinstance(raw.get("paths"), dict) else {}
    for path_id in list(paths)[:200]:
        p = paths[path_id]
        if not isinstance(p, dict) or not is_safe_target(path_id, p.get("label")):
            continue
        uses = [t for t in (p.get("uses") or [])
                if isinstance(t, (int, float)) and t > 0][-50:]
        state["paths"][path_id] = {
            "label": clean_label(p.get("label")) or path_id,
            "uses": uses,
            "total": max(len(uses), min(100000, int(p.get("total") or 0))),
            "paved": p.get("paved") is True,
            "manual": p.get("manual") is True,
            "dismissed_at": max(0, int(p.get("dismissed_at") or 0)),
            "paved_at_total": max(0, int(p.get("paved_at_total") or 0)),
            "steps": max(1, min(20, int(p.get("steps") or 3))),
        }
    return state


def record_use(state, path_id, label, at_ms, steps=3):
    if not state["recording"]:
        return {"recorded": False, "reason": "recording-off"}
    if not is_safe_target(path_id, label):
        return {"recorded": False, "reason": "unsafe-or-unnamed"}
    p = state["paths"].get(path_id)
    if p is None:
        if len(state["paths"]) >= 200:
            return {"recorded": False, "reason": "path-cap"}
        p = state["paths"][path_id] = {
            "label": clean_label(label) or path_id, "uses": [], "total": 0,
            "paved": False, "manual": False, "dismissed_at": 0,
            "paved_at_total": 0, "steps": max(1, min(20, int(steps or 3)))}
    if label:
        p["label"] = clean_label(label) or p["label"]
    p["uses"] = (p["uses"] + [at_ms])[-50:]
    p["total"] += 1
    return {"recorded": True, "total": p["total"]}


def recent_uses(p, now_ms, days=14):
    cut = now_ms - days * DAY_MS
    return sum(1 for t in p["uses"] if cut <= t <= now_ms + DAY_MS)


def path_score(p, now_ms):
    return round(sum(0.5 ** (max(0, (now_ms - t) / DAY_MS) / 14)
                     for t in p["uses"]), 2)


def _entry(path_id, p, now_ms):
    return {"id": path_id, "label": p["label"], "total": p["total"],
            "recent": recent_uses(p, now_ms),
            "score": path_score(p, now_ms),
            "last_used": max(p["uses"], default=0),
            "steps_saved_estimate":
                max(0, p["total"] - p["paved_at_total"])
                * max(0, p["steps"] - 1)}


def suggestions(state, now_ms):
    out = []
    for path_id, p in state["paths"].items():
        if p["paved"] or p["manual"] or recent_uses(p, now_ms) < 3:
            continue
        if p["dismissed_at"] and p["total"] < p["dismissed_at"] * 2:
            continue
        out.append(_entry(path_id, p, now_ms))
    return sorted(out, key=lambda e: -e["score"])


def paved_list(state, now_ms):
    out = []
    for path_id, p in state["paths"].items():
        if not p["paved"]:
            continue
        e = _entry(path_id, p, now_ms)
        e["manual"] = p["manual"]
        e["stale"] = (not p["manual"] and e["last_used"] > 0
                      and now_ms - e["last_used"] > 30 * DAY_MS)
        out.append(e)
    return sorted(out, key=lambda e: (-e["score"], -e["total"]))


def pave(state, path_id):
    p = state["paths"].get(path_id)
    if not p or not is_safe_target(path_id, p["label"]):
        return False
    p["paved"] = True
    p["dismissed_at"] = 0
    p["paved_at_total"] = p["total"]
    return True


def unpave(state, path_id):
    p = state["paths"].get(path_id)
    if not p:
        return False
    p["paved"] = False
    return True


def dismiss(state, path_id):
    p = state["paths"].get(path_id)
    if not p:
        return False
    p["dismissed_at"] = max(1, p["total"])
    return True


def add_manual(state, path_id, label):
    if not is_safe_target(path_id, label):
        return {"ok": False, "reason": "unsafe-or-unnamed"}
    if path_id not in state["paths"] and len(state["paths"]) >= 200:
        return {"ok": False, "reason": "path-cap"}
    p = state["paths"].setdefault(path_id, {
        "label": "", "uses": [], "total": 0, "paved": False,
        "manual": False, "dismissed_at": 0, "paved_at_total": 0,
        "steps": 3})
    p["label"] = clean_label(label) or path_id
    p["manual"] = True
    p["paved"] = True
    p["paved_at_total"] = p["total"]
    return {"ok": True}


def set_recording(state, on):
    state["recording"] = on is True
    return state["recording"]


def clear_all(state):
    state["paths"] = {}
    return state


def export_data(state):
    return json.dumps({"app": "kevoroom", "kind": "paved-paths", "v": 1,
                       "state": state}, indent=2)


def import_data(state, text):
    try:
        data = json.loads(str(text))
    except (ValueError, TypeError):
        return {"ok": False, "reason": "not-json"}
    if not isinstance(data, dict) or data.get("kind") != "paved-paths" \
            or not isinstance(data.get("state"), dict):
        return {"ok": False, "reason": "not-paved-paths"}
    # Browser state uses camelCase keys; accept both spellings.
    raw = data["state"]
    if isinstance(raw.get("paths"), dict):
        for p in raw["paths"].values():
            if isinstance(p, dict):
                if "dismissedAt" in p:
                    p["dismissed_at"] = p.pop("dismissedAt")
                if "pavedAtTotal" in p:
                    p["paved_at_total"] = p.pop("pavedAtTotal")
    fresh = create_state(raw)
    state["recording"] = fresh["recording"]
    state["paths"] = fresh["paths"]
    return {"ok": True, "paths": len(fresh["paths"])}


def synthetic_proof():
    now = 1767225600000
    s = create_state()
    for i in range(4):
        record_use(s, "open-room", "Open room", now - i * DAY_MS, 4)
    record_use(s, "delete-room", "Delete room", now)
    record_use(s, "settings", "Settings", now)
    sug = [e["id"] for e in suggestions(s, now)]
    pave(s, "open-room")
    record_use(s, "open-room", "Open room", now, 4)
    record_use(s, "open-room", "Open room", now, 4)
    return {"suggestions": sug,
            "paved": [e["id"] for e in paved_list(s, now)],
            "unsafe_recorded": "delete-room" in s["paths"],
            "steps_saved_estimate":
                paved_list(s, now)[0]["steps_saved_estimate"]}
