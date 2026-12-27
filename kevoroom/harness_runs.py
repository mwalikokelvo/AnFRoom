"""Same-task harness comparison + held-out selection gate (Dec 26 harvest).

Original implementation of a generic mechanism: when several agent tools
run the same task, the comparison is only honest if the task, prompt and
starting commit match, and a run only wins on evidence it actually ran.
Making a revision and deciding to keep it are separate jobs: a candidate
harness replaces the parent only when it beats it on a held-out check the
agent never tuned against. No network, no execution; caller-supplied facts.
"""

import math

NEEDS = ("ask-first", "decide-and-prove", "decide-and-learn",
         "fastest-verified", "cheapest-verified")
_FAIR_FIELDS = ("task_id", "prompt_hash", "start_commit")


def _num(run, key, default=0):
    v = run.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        raise ValueError(f"{run.get('tool', '?')}: {key} must be a number >= 0")
    return v


def _verified(run):
    """Evidence actually run: tests all pass, build and typecheck pass."""
    v = run.get("verified")
    if not isinstance(v, dict):
        return False
    total, passed = v.get("tests_total"), v.get("tests_pass")
    return bool(type(total) is int and total > 0
                and type(passed) is int and passed == total
                and v.get("build") is True and v.get("typecheck") is True)


def _identifier(value):
    return isinstance(value, str) and bool(value.strip())


def _profile(run):
    asked = _num(run, "asked_before_code")
    return {
        "tool": run["tool"], "model": run["model"] if _identifier(run.get("model")) else "",
        "read_first": list(run.get("read_first") or []),
        "asked_before_code": asked,
        "scope_violations": list(run.get("scope_violations") or []),
        "disagreements_reported": _num(run, "disagreements_reported"),
        "permission_stops": _num(run, "permission_stops"),
        "minutes": _num(run, "minutes") if run.get("minutes") is not None else None,
        "cost": _num(run, "cost") if run.get("cost") is not None else None,
        "learned": bool(run.get("learned")),
        "verified": _verified(run),
        "style": ("ask-first" if asked else
                  "decide-and-learn" if run.get("learned") else
                  "decide-and-prove"),
    }


def compare(runs, need="decide-and-prove"):
    """Compare same-task runs. Returns dict; winner is None when the
    comparison is unfair or no run verified its work."""
    if need not in NEEDS:
        raise ValueError(f"unknown need {need!r}; pick one of {NEEDS}")
    if not runs or len(runs) < 2:
        raise ValueError("need at least two runs to compare")
    for r in runs:
        if not _identifier(r.get("tool")):
            raise ValueError("every run needs a tool name")
    mismatches = []
    for f in _FAIR_FIELDS:
        raw = [r.get(f) for r in runs]
        if not all(_identifier(v) for v in raw):
            mismatches.append(f"{f}: missing or invalid identifier")
        elif len(set(raw)) > 1:
            mismatches.append(f"{f}: {sorted(set(raw))}")
    profiles = [_profile(r) for r in runs]
    models = {p["model"] for p in profiles if p["model"]}
    notes = ["verification receipts are caller-reported; no checks executed here"]
    if len(models) > 1:
        notes.append("models differ (" + ", ".join(sorted(models)) +
                     "): this compares tool+model, not harness alone")
    if mismatches:
        return {"fair": False, "mismatches": mismatches, "need": need,
                "profiles": profiles, "winner": None,
                "verdict": "unfair comparison — same task, prompt and "
                           "starting commit required", "notes": notes}
    eligible = [p for p in profiles if p["verified"]]
    if not eligible:
        return {"fair": True, "mismatches": [], "need": need,
                "profiles": profiles, "winner": None,
                "verdict": "no winner — no run verified its work "
                           "(tests+build+typecheck)", "notes": notes}
    metric = {"fastest-verified": "minutes", "cheapest-verified": "cost"}.get(need)
    if metric:
        eligible = [p for p in eligible if p[metric] is not None]
        if not eligible:
            return {"fair": True, "mismatches": [], "need": need,
                    "profiles": profiles, "winner": None,
                    "verdict": f"no winner — no verified run reported {metric}",
                    "notes": notes}
    def key(p):
        scope = len(p["scope_violations"])
        if need == "ask-first":
            return (-p["asked_before_code"], scope, (p["minutes"] if p["minutes"] is not None else math.inf))
        if need == "decide-and-learn":
            return (not p["learned"], scope, (p["minutes"] if p["minutes"] is not None else math.inf))
        if need == "fastest-verified":
            return ((p["minutes"] if p["minutes"] is not None else math.inf), scope)
        if need == "cheapest-verified":
            return ((p["cost"] if p["cost"] is not None else math.inf), scope, (p["minutes"] if p["minutes"] is not None else math.inf))
        return (scope, -p["disagreements_reported"], (p["minutes"] if p["minutes"] is not None else math.inf))
    winner = min(eligible, key=key)
    unverified = [p["tool"] for p in profiles if not p["verified"]]
    if unverified:
        notes.append("unverified, cannot win: " + ", ".join(unverified))
    return {"fair": True, "mismatches": [], "need": need,
            "profiles": profiles, "winner": winner["tool"],
            "verdict": f"{winner['tool']} for {need} "
                       f"({winner['style']}, verified)", "notes": notes}


def one_line_change(before, after):
    """What changed between two runs of the same tool after one instruction
    line was edited. Attribution is honest only if exactly one line moved."""
    if (not _identifier(before.get("tool"))
            or before.get("tool") != after.get("tool")):
        raise ValueError("one-line change compares the same named tool twice")
    missing_instructions = any("instructions" not in r for r in (before, after))
    b = before.get("instructions", [])
    a = after.get("instructions", [])
    if any(not isinstance(lines, list) or
           any(not isinstance(line, str) for line in lines)
           for lines in (b, a)):
        raise ValueError("instructions must be ordered lists of lines")
    # Strip the common prefix and suffix without collapsing duplicates
    # or treating a rearrangement as no change.
    start = 0
    while start < min(len(a), len(b)) and a[start] == b[start]:
        start += 1
    end_a, end_b = len(a), len(b)
    while end_a > start and end_b > start and a[end_a - 1] == b[end_b - 1]:
        end_a -= 1
        end_b -= 1
    added, removed = a[start:end_a], b[start:end_b]
    pb, pa = _profile(before), _profile(after)
    moved = {k: (pb[k], pa[k]) for k in
             ("asked_before_code", "permission_stops", "minutes",
              "disagreements_reported", "learned", "verified")
             if pb[k] != pa[k]}
    uncertain = []
    if missing_instructions:
        uncertain.append("instructions not recorded")
    for field in (*_FAIR_FIELDS, "model"):
        left, right = before.get(field), after.get(field)
        if not _identifier(left) or not _identifier(right):
            uncertain.append(f"{field} unknown")
        elif left != right:
            uncertain.append(f"{field} changed")
    if uncertain:
        attribution = "UNVERIFIED — " + "; ".join(uncertain)
    elif len(added) > 1 or len(removed) > 1:
        attribution = "UNVERIFIED — more than one line changed"
    elif not added and not removed:
        attribution = "no instruction change recorded"
    else:
        attribution = "one line changed; behaviour delta attributable"
    return {"tool": pb["tool"], "added": added, "removed": removed,
            "moved": moved, "attribution": attribution}


def selection_gate(parent, candidate):
    """Keep the parent unless the candidate beats it on held-out score.
    Dev/practice gains that do not survive held-out are named, not shipped.
    Each: {name, dev_score, held_out_score, cost}."""
    for who, r in (("parent", parent), ("candidate", candidate)):
        for k in ("dev_score", "held_out_score", "cost"):
            if r.get(k) is None:
                raise ValueError(f"{who}: {k} required")
            _num(r, k)
    gap = round(candidate["dev_score"] - candidate["held_out_score"], 2)
    gain = round(candidate["held_out_score"] - parent["held_out_score"], 2)
    keep = candidate["held_out_score"] > parent["held_out_score"]
    return {"keep_candidate": keep,
            "decision": ("adopt candidate" if keep else
                         "keep parent — candidate did not beat it held-out"),
            "held_out_gain": gain, "candidate_dev_gap": gap,
            "cost_delta": round(candidate["cost"] - parent["cost"], 2),
            "warning": ("practice score flatters the candidate by "
                        f"{gap} points" if gap >= 5 else "")}


def report_md(result):
    lines = [f"# Harness runs — {result['verdict']}", ""]
    if result.get("mismatches"):
        lines += ["Unfair: " + "; ".join(result["mismatches"]), ""]
    for p in result["profiles"]:
        lines.append(
            f"- {p['tool']} ({p['model'] or 'model unstated'}): "
            f"{p['style']}, asked {p['asked_before_code']}, "
            f"scope violations {len(p['scope_violations'])}, "
            f"{p['minutes'] if p['minutes'] is not None else '?'} min, "
            f"{'verified' if p['verified'] else 'UNVERIFIED'}")
    lines += [""] + [f"Note: {n}" for n in result.get("notes", [])]
    return "\n".join(lines).rstrip() + "\n"
