"""Shorts desk: check a SaaS Short script before filming, judge it after.

Original slice from the Dec 17 + Dec 27 creator audits (@theecommguy
de-slopping / one clear CTA / no fabricated stats; @abzudn launch
honesty) and the YouTube-Shorts-for-SaaS lesson set: one feature, one
problem, hook first, proof on screen, captions, a single next step,
and measurement by qualified interest -- never raw views alone.

This module computes; it does not film, post, send, or sign up for
anything. Filming and posting stay manual, on the user's tap.
"""
import html
import json
import math
import re

WORDS_PER_SECOND = 2.5          # ~150 wpm spoken pace
HOOK_MAX_WORDS = 12
TARGET_MIN_S, TARGET_MAX_S = 15.0, 45.0
HARD_MAX_S = 180.0              # Shorts ceiling; a tip rarely needs it
MAX_BEATS, MAX_TEXT = 12, 600

_FAKE = re.compile(
    r"(\d[\d,]*\+?\s*(happy\s+)?(customers|users|clients)|#\s*1\b|"
    r"guaranteed|secret code|risk[- ]free|everyone is|viral|"
    r"\d+(\.\d+)?\s*%)", re.I)
_SLOP = re.compile(
    r"(elevate your|unlock the power|game[- ]chang|revolutioni[sz]e|"
    r"next[- ]level|seamless(ly)?|cutting[- ]edge|in today'?s world)", re.I)
_CTA_VERBS = re.compile(
    r"\b(buy|subscribe|download|sign up|book|comment|click|join|try|"
    r"get|watch|follow|dm|link in bio)\b", re.I)
# Strong next-step verbs: in the hook/beats they compete with the CTA.
_COMPETING_CTA = re.compile(
    r"\b(buy|subscribe|download|sign up|book|comment|click|join|"
    r"follow|dm|link in bio)\b", re.I)
_MAX_COUNT = 10 ** 12
_FORBIDDEN = ("post", "publish", "upload", "schedule", "price",
              "auto_post", "account", "password", "token")


def _text(value, field, limit=MAX_TEXT, required=True):
    if not required and (value is None or value == ""):
        return ""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    value = value.strip()
    if len(value) > limit:
        raise ValueError(f"{field} too long (max {limit} chars)")
    return value


def _words(s):
    return len(re.findall(r"[\w']+", s))


def _seconds(words):
    return round(words / WORDS_PER_SECOND, 1)


def check_script(spec):
    """Validate + time a Short script. Returns checks, shot list, pack."""
    if not isinstance(spec, dict):
        raise ValueError("spec must be an object")
    for key in spec:
        if key in _FORBIDDEN:
            raise ValueError(f"{key!r} is not accepted: this desk never "
                             "posts, prices, or holds accounts")
    problem = _text(spec.get("problem"), "problem", 160)
    feature = _text(spec.get("feature"), "feature", 160)
    hook = _text(spec.get("hook"), "hook", 160)
    cta = _text(spec.get("cta"), "cta", 160)
    captions = spec.get("captions")
    if not isinstance(captions, bool):
        raise ValueError("captions must be true or false")
    beats = spec.get("beats")
    if not isinstance(beats, list) or not beats or len(beats) > MAX_BEATS:
        raise ValueError(f"beats must be a list of 1-{MAX_BEATS}")
    clean = []
    for i, b in enumerate(beats):
        if not isinstance(b, dict):
            raise ValueError(f"beats[{i}] must be an object")
        clean.append({"say": _text(b.get("say"), f"beats[{i}].say"),
                      "show": _text(b.get("show"), f"beats[{i}].show",
                                    required=False)})

    hook_w = _words(hook)
    spoken = [hook] + [b["say"] for b in clean] + [cta]
    total_w = sum(_words(s) for s in spoken)
    total_s = _seconds(total_w)
    cta_hits = len(_CTA_VERBS.findall(cta))
    competing = _COMPETING_CTA.findall(
        " ".join([hook] + [b["say"] for b in clean]))
    all_text = " ".join(spoken + [problem, feature])
    # A show line must describe something concrete, not just claim
    # "proof"/"demo" generically (heuristic; the user verifies).
    proof_beats = sum(1 for b in clean if len(b["show"]) >= 20
                      and b["show"].strip().lower() not in
                      {"proof", "demo", "screen", "the screen"})

    checks = {
        # Heuristic only: single short strings, no list separators.
        # Whether it is really one problem/feature is the user's call.
        "one_problem_one_feature": all(
            ";" not in t and " + " not in t and ". " not in t
            for t in (problem, feature)),
        "hook_fast": hook_w <= HOOK_MAX_WORDS,
        "duration_in_target": TARGET_MIN_S <= total_s <= TARGET_MAX_S,
        "duration_legal_short": total_s <= HARD_MAX_S,
        "single_cta": cta_hits == 1 and not competing,
        "captions_on": captions,
        "proof_on_screen": proof_beats >= 1,
        "no_fake_stats": not _FAKE.search(all_text),
        "no_slop_phrases": not _SLOP.search(all_text),
        "cta_names_the_thing": "get started" not in cta.lower(),
    }
    fixes = []
    if not checks["hook_fast"]:
        fixes.append(f"hook is {hook_w} words; cut to <= {HOOK_MAX_WORDS} "
                     f"(~{_seconds(HOOK_MAX_WORDS)}s) so the outcome lands first")
    if total_s < TARGET_MIN_S:
        fixes.append(f"only ~{total_s}s spoken; add one proof beat, "
                     f"aim {TARGET_MIN_S:.0f}-{TARGET_MAX_S:.0f}s")
    if total_s > TARGET_MAX_S:
        fixes.append(f"~{total_s}s spoken; cut to one idea "
                     f"({TARGET_MIN_S:.0f}-{TARGET_MAX_S:.0f}s), split the rest")
    if cta_hits != 1:
        fixes.append(f"cta has {cta_hits} action verbs; keep exactly one "
                     "next step")
    if competing:
        fixes.append("competing next step(s) in hook/beats "
                     f"({', '.join(sorted(set(competing)))}); the only "
                     "ask belongs in the cta")
    if not checks["one_problem_one_feature"]:
        fixes.append("problem/feature reads like a list; name one "
                     "problem and one feature (heuristic check)")
    if not captions:
        fixes.append("turn captions on; most Shorts are watched muted")
    if not proof_beats:
        fixes.append("no beat says what is shown; add the real screen "
                     "doing the thing, not a claim about it")
    if not checks["no_fake_stats"]:
        fixes.append("remove unverifiable stats/superlatives "
                     f"({ _FAKE.search(all_text).group(0)!r}); show the "
                     "true number or none")
    if not checks["no_slop_phrases"]:
        fixes.append("replace slop phrasing "
                     f"({_SLOP.search(all_text).group(0)!r}) with the "
                     "actual product words")
    if not checks["cta_names_the_thing"]:
        fixes.append("cta 'get started' names nothing; name the thing "
                     "and its price/effort if any")

    t, shots = 0.0, []
    for label, say, show in ([("hook", hook, clean[0]["show"])] +
                             [(f"beat {i+1}", b["say"], b["show"])
                              for i, b in enumerate(clean)] +
                             [("cta", cta, "")]):
        dur = _seconds(_words(say))
        shots.append({"at_s": round(t, 1), "label": label, "say": say,
                      "show": show, "dur_s": dur})
        t += dur
    ready = all(checks.values())
    pack = {"problem": problem, "feature": feature, "ready": ready,
            "checks": checks, "fixes": fixes, "words": total_w,
            "est_seconds": total_s, "hook_words": hook_w,
            "proof_beats": proof_beats, "shots": shots,
            "heuristic_checks": ["one_problem_one_feature",
                                 "proof_on_screen", "no_fake_stats",
                                 "no_slop_phrases"],
            "ready_meaning": "heuristic checks pass; proof and claims "
                             "are the user's to verify, not verified "
                             "readiness or eligibility",
            "manual": "filming and posting are manual, on the user's "
                      "tap; nothing here posts or sends"}
    pack["markdown"] = _markdown(pack)
    return pack


def _markdown(p):
    lines = [f"# Short: {p['feature']}", "",
             f"Problem: {p['problem']}",
             f"Ready (heuristic checks): "
             f"{'yes' if p['ready'] else 'no'} · "
             f"~{p['est_seconds']}s · {p['words']} words", "", "## Shots"]
    for s in p["shots"]:
        lines.append(f"- {s['at_s']}s [{s['label']}] say: {s['say']}"
                     + (f" | show: {s['show']}" if s["show"] else ""))
    if p["fixes"]:
        lines += ["", "## Fixes"] + [f"- {f}" for f in p["fixes"]]
    lines += ["", p["manual"]]
    return "\n".join(lines)


def _count(value, field):
    if isinstance(value, bool) or not isinstance(value, int) \
            or value < 0 or value > _MAX_COUNT:
        raise ValueError(
            f"{field} must be an integer between 0 and {_MAX_COUNT}")
    return value


def _wilson_lower(k, n, z=1.96):
    if n == 0:
        return 0.0
    p, d = k / n, 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    spread = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(max(0.0, centre - spread), 5)


def metrics_verdict(rows):
    """Judge posted Shorts by qualified interest, not views.

    rows: [{title, views, qualified}] where qualified = profile taps,
    signups, replies or meetings from people who could actually use it.
    """
    if not isinstance(rows, list) or not rows or len(rows) > 100:
        raise ValueError("rows must be a list of 1-100")
    out = []
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            raise ValueError(f"rows[{i}] must be an object")
        title = _text(r.get("title"), f"rows[{i}].title", 160)
        views = _count(r.get("views"), f"rows[{i}].views")
        qualified = _count(r.get("qualified"), f"rows[{i}].qualified")
        if qualified > views:
            raise ValueError(f"rows[{i}]: qualified cannot exceed views")
        rate = round(qualified / views, 5) if views else 0.0
        lower = _wilson_lower(qualified, views)
        if views < 200:
            verdict = "insufficient data: under 200 views, keep testing"
        elif qualified == 0:
            verdict = ("views-only trap: people watched, nobody qualified "
                       "acted; fix hook audience or cta, do not scale")
        elif lower >= 0.005:
            verdict = ("retest manually at a larger sample: qualified "
                       "rate holds at the lower bound; no spend is "
                       "implied or authorised here")
        elif qualified >= 3:
            verdict = "iterate: real interest, tighten hook/cta and retest"
        else:
            verdict = "weak: qualified actions too few to trust"
        out.append({"title": title, "views": views,
                    "qualified": qualified, "qualified_rate": rate,
                    "wilson_lower": lower, "verdict": verdict})
    out.sort(key=lambda r: (r["wilson_lower"], r["qualified"]),
             reverse=True)
    return {"rows": out,
            "best": out[0]["title"],
            "note": "ranked by Wilson lower bound of qualified rate, "
                    "never by raw views"}


def export_json(pack):
    return json.dumps(pack, indent=2, sort_keys=True)


def render_html(pack):
    rows = "".join(
        f"<tr><td>{s['at_s']}s</td><td>{html.escape(s['label'])}</td>"
        f"<td>{html.escape(s['say'])}</td>"
        f"<td>{html.escape(s['show'])}</td></tr>" for s in pack["shots"])
    fixes = "".join(f"<li>{html.escape(f)}</li>" for f in pack["fixes"])
    return ("<!doctype html><meta charset=utf-8><title>Shorts desk</title>"
            "<style>body{font-family:system-ui;margin:2rem;max-width:44rem}"
            "table{border-collapse:collapse}td{border:1px solid #999;"
            "padding:.4rem}</style>"
            f"<h1>Short: {html.escape(pack['feature'])}</h1>"
            f"<p>Problem: {html.escape(pack['problem'])}<br>"
            f"Ready: {'yes' if pack['ready'] else 'no'} · "
            f"~{pack['est_seconds']}s · {pack['words']} words</p>"
            f"<table>{rows}</table>"
            + (f"<h2>Fixes</h2><ul>{fixes}</ul>" if fixes else "")
            + f"<p>{html.escape(pack['manual'])}</p>")
