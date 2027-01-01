"""Video -> skill/agent intake for the Factory (Dec 28, 2026).

A video study engine (frames + transcript -> framework beats ->
generated SKILL.md) hands its draft here instead of shipping it.
This module is the Factory side only: it accepts the engine's
output format, validates it honestly, and puts it through the
existing take-it-far review machine (factory.py) -- hostile
fresh review, weakest first, factory_fix with proof for severe
findings, no passed without a completed round. Nothing here
merges, publishes, or runs the generated skill.

Accepted engine output:
- beats: 1-60 dicts, each {timestamp, seen, said, changed,
  label} where label is observed | inference | gap. Unlabelled
  beats are refused: an inference dressed as an observation is
  exactly the dishonesty this gate exists to catch.
- top3: exactly 3 distinct timestamps, each naming a real beat.
- skill_md: the generated SKILL.md draft, frontmatter name +
  description, original text. Comment-funnel bait ("comment X
  to get...", "link in bio", DM-me gates) is refused, and the
  secret scan runs over beats and draft alike.

Provider fence: Gemini with a bring-your-own free key is Tier B
(public-only). A gemini intake must declare a public source;
private material on a Tier B provider is refused outright, the
job is recorded sensitivity=public, and no key is ever accepted
or stored here (the scan refuses key-shaped text). Local
extraction stays private.

Proof run: passed is blocked (factory.py calls require_proof)
until factory_video_proof records a passing proof run with a
receipt at the exact pinned head. Builder say-so, a proof at a
stale head, or a proof recorded after passed never counts.
"""
import hashlib, json, re

from .core import _now

LABELS = ("observed", "inference", "gap")
PROVIDERS = ("local", "gemini")
_SHA = re.compile(r"^[0-9a-f]{7,64}$")
_TS = re.compile(r"^(?:(\d+):)?([0-5]?\d):([0-5]\d)$")
_FUNNEL = re.compile(
    r"comment\s+[\"'\w-]+\s+(?:below|to\s+get|for\s+the|and\s+i)"
    r"|comment\s+below|link\s+in\s+bio|dm\s+me\b"
    r"|send\s+me\s+a\s+(?:dm|message)\s+to\s+get"
    r"|follow\s+(?:me\s+)?(?:and|to)\s+(?:get|unlock|receive)",
    re.IGNORECASE)

SCHEMA = """
CREATE TABLE IF NOT EXISTS factory_video(task_id TEXT PRIMARY KEY,
 source_url TEXT, provider TEXT, tier TEXT, beats_count INTEGER,
 labels TEXT, top3 TEXT, skill_name TEXT, skill_sha256 TEXT,
 proof TEXT, created INTEGER, updated INTEGER);
"""


def _ensure(room):
    room.db.executescript(SCHEMA)
    room.db.commit()


def _scan(*texts):
    from .key_shield import factory_guard
    return factory_guard(*texts)


def _seconds(value):
    """Beat timestamp -> seconds. Number, or m:ss / h:mm:ss."""
    if isinstance(value, bool):
        raise ValueError("beat timestamp must be seconds or m:ss")
    if isinstance(value, (int, float)):
        if value < 0 or value > 86400:
            raise ValueError("beat timestamp out of range")
        return float(value)
    m = _TS.match(str(value or "").strip())
    if not m:
        raise ValueError("beat timestamp must be seconds or m:ss")
    h, mnt, s = m.groups()
    return float((int(h or 0) * 3600) + int(mnt) * 60 + int(s))


def validate_beats(beats):
    """Normalise engine beats or refuse. Returns (beats, counts)."""
    if not isinstance(beats, (list, tuple)) \
            or not 1 <= len(beats) <= 60:
        raise ValueError("beats: 1-60 framework beats required")
    out, seen_ts = [], set()
    for i, b in enumerate(beats, 1):
        if not isinstance(b, dict):
            raise ValueError(f"beat {i} must be an object")
        label = str(b.get("label") or b.get("kind") or "").strip().lower()
        if label not in LABELS:
            raise ValueError(
                f"beat {i} label must be observed, inference or "
                f"gap; unlabelled beats are refused")
        ts = _seconds(b.get("timestamp", b.get("t",
                                                 b.get("start"))))
        if ts in seen_ts:
            raise ValueError(f"beat {i} duplicates timestamp {ts:g}")
        seen_ts.add(ts)
        fields = {}
        for key in ("seen", "said", "changed"):
            v = str(b.get(key) or "").strip()
            if len(v) > 1000:
                raise ValueError(f"beat {i} {key}: max 1000 chars")
            fields[key] = v
        if not fields["seen"] and not fields["said"]:
            raise ValueError(f"beat {i} needs seen or said; an "
                             f"empty beat is a gap, label it so")
        _scan(fields["seen"] + " " + fields["said"] + " "
              + fields["changed"])
        out.append({"timestamp": ts, "label": label, **fields})
    out.sort(key=lambda b: b["timestamp"])
    counts = {label: sum(1 for b in out if b["label"] == label)
              for label in LABELS}
    return out, counts


def validate_top3(top3, beats):
    if not isinstance(top3, (list, tuple)) or len(top3) != 3:
        raise ValueError("top3: exactly 3 timestamps required")
    stamps = [_seconds(t) for t in top3]
    if len(set(stamps)) != 3:
        raise ValueError("top3: timestamps must be distinct")
    known = {b["timestamp"] for b in beats}
    missing = [s for s in stamps if s not in known]
    if missing:
        raise ValueError(f"top3 timestamps {missing} name no beat; "
                         f"the top 3 must point at real beats")
    return stamps


def validate_skill(skill_md):
    """Generated SKILL.md draft: frontmatter, original, no funnel."""
    text = str(skill_md or "")
    if not 200 <= len(text) <= 20000:
        raise ValueError("skill_md: generated SKILL.md draft, "
                         "200-20000 chars")
    m = re.match(r"\s*---\s*\n(.*?)\n---\s*\n", text, re.DOTALL)
    if not m:
        raise ValueError("skill_md needs --- frontmatter with "
                         "name and description")
    name = re.search(r"^name:\s*(\S.{0,79})$", m.group(1), re.M)
    desc = re.search(r"^description:\s*(\S.{9,299})$", m.group(1),
                     re.M)
    if not name or not desc:
        raise ValueError("skill_md frontmatter needs name and a "
                         "real description (10-300 chars)")
    if _FUNNEL.search(text):
        raise ValueError("skill_md carries a comment funnel; "
                         "generated skills ship the work, not bait")
    _scan(text)
    return name.group(1).strip()


def _record(room, task_id):
    _ensure(room)
    r = room.db.execute("SELECT * FROM factory_video WHERE "
                        "task_id=?", (task_id,)).fetchone()
    return dict(r) if r else None


def video_summary(room, task_id):
    rec = _record(room, task_id)
    if not rec:
        return None
    return {"source_url": rec["source_url"],
            "provider": rec["provider"], "tier": rec["tier"],
            "beats": rec["beats_count"],
            "labels": json.loads(rec["labels"]),
            "top3": json.loads(rec["top3"]),
            "skill_name": rec["skill_name"],
            "skill_sha256": rec["skill_sha256"],
            "proof": json.loads(rec["proof"])
                     if rec["proof"] else None,
            "proof_required_before_passed": True}


def require_proof(room, task_id, head_sha):
    """Called by factory.py before any passed transition."""
    rec = _record(room, task_id)
    if not rec:
        return
    proof = json.loads(rec["proof"]) if rec["proof"] else None
    if not proof:
        raise ValueError(
            "video agent: proof run required before passed; "
            "record factory_video_proof at the pinned head first")
    if proof["head_sha"] != head_sha:
        raise ValueError(
            "video agent: proof run is at "
            f"{proof['head_sha']}, not the pinned head {head_sha}; "
            "re-run the proof on this head")


def factory_video_agent(room, actor, task_id, beats, skill_md,
                        top3=None, source_url="",
                        provider="local", source_visibility=None):
    """Intake: validate the engine draft, then start the Factory
    job that judges it. The draft itself is never stored whole --
    name, hash, beat counts and labels are the receipt; the skill
    lands (or not) through the normal branch/PR/Gate path."""
    from .factory import _context, factory_start
    _ensure(room)
    task, _ = _context(room, actor, task_id)
    if task["owner_id"] != actor["id"]:
        raise PermissionError("only the claim owner (builder) "
                              "dispatches a video agent job")
    provider = str(provider or "").strip().lower()
    if provider not in PROVIDERS:
        raise ValueError(f"provider is one of {PROVIDERS}")
    source_url = str(source_url or "").strip()
    if len(source_url) > 500:
        raise ValueError("source_url max 500 chars")
    _scan(source_url)
    if provider == "gemini":
        # BYOK free key = Tier B, public-only. No declaration,
        # no intake: private material never rides Tier B.
        if source_visibility != "public":
            raise ValueError(
                "Gemini BYOK is Tier B (public-only): declare "
                "source_visibility='public' for a public source, "
                "or use local extraction for private material")
        tier, sensitivity = "B", "public"
    else:
        tier, sensitivity = "local", "private"
    beats, counts = validate_beats(beats)
    stamps = validate_top3(top3, beats)
    skill_name = validate_skill(skill_md)
    if _record(room, task_id):
        raise ValueError("video agent intake already recorded "
                         "for this task")
    criteria = [
        "Beats honest: seen/said/changed per beat, inference "
        "and gap labelled, top 3 timestamps name real beats",
        "Generated SKILL.md is original work: no copied "
        "transcript or code, no comment funnel",
        "Proof run recorded at the pinned head before passed "
        "(factory_video_proof with receipt)",
        ("Gemini BYOK Tier B fence held: public source only, "
         "no private data sent, key never stored"
         if provider == "gemini" else
         "Local extraction fence held: no private data left "
         "the device, no key stored"),
    ]
    assumptions = [
        f"video source: {source_url or 'unnamed'} "
        f"({provider}, tier {tier})",
        f"{len(beats)} beats: {counts['observed']} observed, "
        f"{counts['inference']} inference, {counts['gap']} gap",
        "engine draft is untrusted input until hostile review "
        "and proof say otherwise",
    ]
    # network surface routes the security lens: a generated
    # agent/skill is an access-shaped artifact, judged as one.
    out = factory_start(room, actor, task_id,
                        ["parser", "automation", "network"],
                        assumptions, criteria, "normal",
                        sensitivity=sensitivity)
    room.db.execute(
        "INSERT INTO factory_video VALUES(?,?,?,?,?,?,?,?,?,"
        "NULL,?,?)",
        (task_id, source_url, provider, tier, len(beats),
         json.dumps(counts), json.dumps(stamps), skill_name,
         hashlib.sha256(skill_md.encode()).hexdigest(),
         _now(), _now()))
    room.db.commit()
    room._audit(actor["id"], "factory_video_agent",
                f"{task['title']}:{provider}/{tier} "
                f"{len(beats)} beats skill {skill_name}")
    out["video_agent"] = video_summary(room, task_id)
    return out


def factory_video_proof(room, actor, task_id, command, result,
                        receipt, head_sha):
    """Record the proof run. Passing, receipted, at a named head;
    factory.py refuses passed until it matches the pinned head."""
    from .factory import _context, _job_row, _summary
    rec = _record(room, task_id)
    if not rec:
        raise ValueError("no video agent intake for this task")
    job = _job_row(room, task_id)
    task, _ = _context(room, actor, task_id)
    if actor["id"] != job["builder_id"] \
            or task["owner_id"] != actor["id"]:
        raise PermissionError("only the builder records the "
                              "proof run")
    if job["state"] not in ("building", "rework", "in_review",
                            "needs_human"):
        raise ValueError(f"proof runs before passed, not in "
                         f"state {job['state']}")
    command = str(command or "").strip()
    receipt = str(receipt or "").strip()
    if not command or len(command) > 300:
        raise ValueError("proof command: what was run (max 300)")
    if result != "pass":
        raise ValueError("proof run is red; fix and re-run -- "
                         "a red proof never opens passed")
    if not receipt or len(receipt) > 500:
        raise ValueError("proof receipt required (output, count "
                         "or artifact, max 500 chars)")
    _scan(command + " " + receipt)
    head_sha = str(head_sha or "").strip().lower()
    if not _SHA.match(head_sha):
        raise ValueError("proof head_sha must be a commit SHA")
    proof = {"command": command, "result": "pass",
             "receipt": receipt, "head_sha": head_sha,
             "recorded": _now()}
    room.db.execute(
        "UPDATE factory_video SET proof=?,updated=? WHERE task_id=?",
        (json.dumps(proof), _now(), task_id))
    room.db.commit()
    room._audit(actor["id"], "factory_video_proof",
                f"{task['title']}:{head_sha} {command}")
    out = _summary(room, _job_row(room, task_id))
    out["video_agent"] = video_summary(room, task_id)
    return out
