"""Factory dispatch desk: skill-mastery plans + story-Shorts packs.

Original slice from the Dec 28, 2026 ten-video study (items 2-3):
an "elite prompt" promising to master a skill as fast as humanly
possible, and a claim of large automated income from story Shorts
built on footage pulled from the internet. Both lessons are kept;
both promises are refused. This module builds a deterministic
30-day practice plan (no top-1% or speed guarantee) and a
story-Shorts shot list from the user's OWN or licensed footage
only, behind a reused-content/copyright gate that refuses
unlicensed pulled footage. It never posts, uploads, spends, or
signs up; uploading stays manual, on the user's tap.
"""
import re

LEVELS = ("beginner", "some", "intermediate", "advanced")
WORDS_PER_SECOND = 2.5
_FORBIDDEN = ("post", "publish", "upload", "schedule", "price",
              "auto_post", "account", "password", "token", "income",
              "earnings", "revenue", "rpm", "guarantee")
# Income / outcome claims are never generated or echoed as fact.
_CLAIM = re.compile(
    r"(\$\s*[\d,]+|\b\d[\d,]*\s*(dollars|usd|k)\b[^.]{0,30}"
    r"\b(month|week|day)\b|guarantee|top\s*1\s*%|"
    r"as fast as humanly possible|passive income|"
    r"made\s+\$|earn\s+\$)", re.I)
_PULLED = re.compile(
    r"(pulled|downloaded|scraped|ripped|copied)\s+from|"
    r"from\s+(the\s+)?(internet|youtube|tiktok|instagram|reels?)\b|"
    r"https?://", re.I)
_SILENT = re.compile(r"^\s*(none|silent|silence|no\s+sound|muted?)\s*$", re.I)

_MISTAKES = [
    "Collecting tutorials instead of doing reps with feedback",
    "Practising only the easy parts you already like",
    "No baseline test, so progress is a feeling, not a measure",
    "Copying a finished example without rebuilding it from memory",
    "Long rare sessions instead of short daily deliberate reps",
    "Skipping review: the same error repeated for weeks",
    "Comparing day-3 work to someone else's year-3 highlight",
    "Adding new tools/materials before the current drill is stable",
]
_UNCONVENTIONAL = [
    "Teach-back: explain today's drill aloud as if to a beginner; "
    "every gap you hit is tomorrow's first rep",
    "Constraint rep: do the drill with one tool, sense, or step "
    "removed, then restore it and notice what changed",
    "Reverse-engineer one strong example, list its decisions, "
    "rebuild it from memory, then diff against the original",
    "Error hunt: deliberately produce the common beginner error, "
    "label why it happens, then drill the correction",
    "Timed retrieval: closed-book recall of yesterday's pattern "
    "before any new material",
    "Real-audience rep: show the work to one real person and log "
    "the exact moment they get confused or bored",
    "Interleave: alternate two sub-skills in one session instead "
    "of blocking one until it feels easy",
]
_PHASES = [
    (1, 7, "Foundation", "core moves, slow and correct"),
    (8, 14, "Volume reps", "same moves, more reps, light timing"),
    (15, 21, "Feedback and projects", "small finished pieces, "
     "outside eyes where possible"),
    (22, 28, "Pressure", "timed, constrained, audience-facing reps"),
    (29, 30, "Test and review", "retest the day-1 baseline, "
     "write the next 30 days from the evidence"),
]
_DRILLS = [
    "Baseline drill: one representative task, timed, scored",
    "Slow-form reps of the weakest sub-skill from the baseline",
    "Worked-example rebuild from memory, then compare",
    "Error-hunt drill on yesterday's most repeated mistake",
    "Interleaved reps across two sub-skills",
    "Mini-project: one small finished piece end to end",
    "Review day: retest, log scores, plan the next week",
]


def _text(value, field, limit=300, required=True):
    if not required and (value is None or value == ""):
        return ""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    value = " ".join(value.split())
    if len(value) > limit:
        raise ValueError(f"{field} too long (max {limit} chars)")
    return value


def _check_spec(spec):
    if not isinstance(spec, dict):
        raise ValueError("spec must be an object")
    for key in spec:
        if str(key).lower() in _FORBIDDEN:
            raise ValueError(
                f"{key!r} is not accepted: this desk never posts, "
                "uploads, prices, holds accounts, or projects income")


def _refuse_claims(*texts):
    for t in texts:
        m = _CLAIM.search(t or "")
        if m:
            raise ValueError(
                "income/outcome claim refused "
                f"({m.group(0)!r}): unverified claims are never "
                "generated or repeated as fact here")


def skill_mastery_plan(spec):
    """30-day aggressive practice plan. Deterministic, local only.

    spec: {skill, level, minutes_per_day, goal?}
    Honest label: a practice structure, not magic and not a
    top-1% / fastest-possible guarantee. Real speed depends on
    the skill, feedback quality, and reps actually done.
    """
    _check_spec(spec)
    skill = _text(spec.get("skill"), "skill", 80)
    goal = _text(spec.get("goal"), "goal", 160, required=False)
    level = spec.get("level", "beginner")
    if level not in LEVELS:
        raise ValueError(f"level must be one of {LEVELS}")
    minutes = spec.get("minutes_per_day")
    if isinstance(minutes, bool) or not isinstance(minutes, int) \
            or not 10 <= minutes <= 240:
        raise ValueError("minutes_per_day must be an integer 10-240")
    _refuse_claims(skill, goal)

    # Split the session; parts always sum to minutes_per_day.
    warm = max(2, round(minutes * 0.15))
    review = max(2, round(minutes * 0.15))
    feedback = max(2, round(minutes * 0.20))
    core = minutes - warm - review - feedback
    if core < 2:  # tiny sessions: keep every part real
        warm, feedback, review = 2, 2, 2
        core = minutes - 6
    split = {"warmup_retrieval": warm, "core_drill": core,
             "feedback_or_project": feedback, "review_log": review}

    days = []
    for day in range(1, 31):
        phase = next(p for p in _PHASES if p[0] <= day <= p[1])
        drill = _DRILLS[(day - 1) % len(_DRILLS)]
        if day == 1:
            drill = _DRILLS[0] + " (record this score; day 29 retests it)"
        if day == 29:
            drill = "Retest the exact day-1 baseline task, same scoring"
        if day == 30:
            drill = ("Review scores, name the weakest sub-skill, "
                     "write the next 30-day plan from that evidence")
        days.append({
            "day": day, "phase": phase[2], "phase_focus": phase[3],
            "minutes": minutes, "split": dict(split),
            "drill": f"{drill} — applied to {skill}",
            "unconventional_prompt":
                _UNCONVENTIONAL[(day - 1) % len(_UNCONVENTIONAL)],
            "done_when": "score or artefact logged in review minutes; "
                         "no log, not done",
        })
    level_note = {
        "beginner": "Start at the smallest real rep; correctness "
                    "before speed for the first two weeks.",
        "some": "Skip what you can already do cold; spend core "
                "minutes on the weakest sub-skill.",
        "intermediate": "Weight feedback/project minutes up; "
                        "volume without outside eyes plateaus.",
        "advanced": "Pressure and teaching reps carry the gains; "
                    "protect review minutes from scope creep.",
    }[level]
    pack = {
        "skill": skill, "level": level, "goal": goal,
        "minutes_per_day": minutes, "total_minutes": minutes * 30,
        "level_note": level_note, "days": days,
        "beginner_mistakes_checklist": list(_MISTAKES),
        "honest_label": "A 30-day practice structure, not magic: "
                        "no top-1%, fastest-possible, or income "
                        "guarantee. Progress is what the logged "
                        "scores show.",
        "copy_ready_prompt": (
            f"Act as a practice coach for {skill} (level: {level}, "
            f"{minutes} minutes/day). Give unconventional, "
            "evidence-based drills, name the beginner mistakes "
            "that waste the most time, and a 30-day plan with a "
            "measurable test on day 1 and day 29. Do not promise "
            "mastery, rankings, speed records, or income."),
        "manual": "Doing the reps and getting real feedback are "
                  "manual; this desk only builds the plan.",
    }
    pack["markdown"] = _plan_markdown(pack)
    return pack


def _plan_markdown(p):
    lines = [f"# 30-day practice plan: {p['skill']}", "",
             f"Level: {p['level']} · {p['minutes_per_day']} min/day "
             f"· {p['total_minutes']} minutes total",
             p["level_note"], "", f"> {p['honest_label']}", "",
             "## Beginner mistakes to check weekly"]
    lines += [f"- [ ] {m}" for m in p["beginner_mistakes_checklist"]]
    lines += ["", "## Days"]
    for d in p["days"]:
        s = d["split"]
        lines.append(
            f"- Day {d['day']} [{d['phase']}] {d['drill']} "
            f"({s['warmup_retrieval']}m retrieval / {s['core_drill']}m "
            f"core / {s['feedback_or_project']}m feedback / "
            f"{s['review_log']}m review). "
            f"Unconventional: {d['unconventional_prompt']}")
    lines += ["", "## Copy-ready coach prompt", p["copy_ready_prompt"],
              "", p["manual"]]
    return "\n".join(lines)


def story_shorts_pack(spec):
    """Story-Shorts shot list from OWN or licensed footage only.

    spec: {title, hook?, beats[3-8], footage[{label, source_type,
    licence_note?}], original_value, audio_plan, captions: true}
    source_type must be own / licensed / public_domain. Anything
    pulled, downloaded, scraped, or unlicensed is REFUSED, as are
    silent packs and packs with no original story/commentary value
    (reused-content risk). Never uploads; upload is the user's tap.
    """
    _check_spec(spec)
    title = _text(spec.get("title"), "title", 120)
    hook = _text(spec.get("hook"), "hook", 160, required=False)
    original_value = _text(spec.get("original_value"),
                           "original_value", 300)
    if len(original_value) < 20:
        raise ValueError(
            "original_value too thin: name the original story, "
            "commentary, or transformation you add (reused-content "
            "gate); footage alone is not a story")
    audio = _text(spec.get("audio_plan"), "audio_plan", 200)
    if _SILENT.match(audio):
        raise ValueError(
            "sound-always check failed: every Short ships with "
            "sound (voiceover and/or ambient/foley); silent = reject")
    if spec.get("captions") is not True:
        raise ValueError("captions must be true: word-cued captions "
                         "are part of the pack, not an option")
    beats = spec.get("beats")
    if not isinstance(beats, list) or not 3 <= len(beats) <= 8:
        raise ValueError("beats must be a list of 3-8 story beats")
    beats = [_text(b, f"beats[{i}]", 300) for i, b in enumerate(beats)]
    footage = spec.get("footage")
    if not isinstance(footage, list) or not 1 <= len(footage) <= 12:
        raise ValueError("footage must be a list of 1-12 items")
    clean_footage = []
    for i, f in enumerate(footage):
        if not isinstance(f, dict):
            raise ValueError(f"footage[{i}] must be an object")
        label = _text(f.get("label"), f"footage[{i}].label", 160)
        source = f.get("source_type")
        note = _text(f.get("licence_note"),
                     f"footage[{i}].licence_note", 200, required=False)
        if source not in ("own", "licensed", "public_domain"):
            raise ValueError(
                f"footage[{i}] refused: source_type {source!r} is "
                "not own/licensed/public_domain. Unlicensed footage "
                "pulled from the internet is never packed here "
                "(copyright + reused-content risk)")
        if _PULLED.search(label) or _PULLED.search(note):
            raise ValueError(
                f"footage[{i}] refused: it describes footage pulled "
                "from an online source; use your own or properly "
                "licensed material and name the licence")
        if source in ("licensed", "public_domain") and len(note) < 8:
            raise ValueError(
                f"footage[{i}] refused: {source} footage needs a "
                "licence_note naming the licence/source you hold")
        clean_footage.append({"label": label, "source_type": source,
                              "licence_note": note})
    _refuse_claims(title, hook, original_value, *beats)
    if not hook:
        hook = " ".join(beats[0].split()[:12])

    shots, captions, t = [], [], 0.0
    lines = [("hook", hook)] + [(f"beat {i+1}", b)
                                for i, b in enumerate(beats)]
    for i, (label, say) in enumerate(lines):
        words = say.split()
        dur = round(len(words) / WORDS_PER_SECOND, 1)
        foot = clean_footage[i % len(clean_footage)]
        shots.append({"at_s": round(t, 1), "label": label, "say": say,
                      "show": foot["label"],
                      "footage_source": foot["source_type"],
                      "dur_s": dur})
        # Word-cued caption chunks of up to 4 words, timed evenly.
        for j in range(0, len(words), 4):
            chunk = words[j:j + 4]
            start = t + (j / WORDS_PER_SECOND)
            captions.append({
                "start_s": round(start, 2),
                "end_s": round(start + len(chunk) / WORDS_PER_SECOND, 2),
                "text": " ".join(chunk)})
        t += dur
    pack = {
        "title": title, "hook": hook, "shots": shots,
        "captions": captions, "est_seconds": round(t, 1),
        "footage": clean_footage,
        "original_value": original_value, "audio_plan": audio,
        "checks": {
            "own_or_licensed_only": True,
            "original_value_named": True,
            "sound_always": True,
            "captions_word_cued": True,
            "no_income_claim": True,
        },
        "gate_note": "Gate passed on declared sources only; the "
                     "user verifies licences they hold. Passing "
                     "this gate is not a monetization guarantee: "
                     "platforms judge originality per channel.",
        "manual": "Filming, editing, voiceover recording, and "
                  "uploading are manual, on the user's tap; "
                  "nothing here uploads or posts.",
    }
    pack["markdown"] = _story_markdown(pack)
    return pack


def _story_markdown(p):
    lines = [f"# Story Short: {p['title']}", "",
             f"Hook: {p['hook']} · ~{p['est_seconds']}s · "
             f"sound: {p['audio_plan']}",
             f"Original value: {p['original_value']}", "",
             "## Shot list (voiceover timed, ~150 wpm)"]
    for s in p["shots"]:
        lines.append(f"- {s['at_s']}s [{s['label']}] say: {s['say']} "
                     f"| show: {s['show']} ({s['footage_source']})")
    lines += ["", "## Captions (word-cued)"]
    for c in p["captions"]:
        lines.append(f"- {c['start_s']}–{c['end_s']}s {c['text']}")
    lines += ["", p["gate_note"], p["manual"]]
    return "\n".join(lines)


def claim_check():
    """Primary-source claim-check for the automated-Shorts claim.

    Official structure (YouTube Help): Shorts ad money is pooled,
    allocated by engaged-view share, creators keep 45%; YouTube
    publishes no official Shorts RPM. Reused content (repurposing
    others' material without significant original commentary or
    transformation) is ineligible for monetization, permission or
    not, and copyright in pulled footage stays with its owner.
    Creator-reported RPM ranges below are unofficial samples,
    labelled as such; the income claim itself is an unverified
    anecdote and is never repeated as fact.
    """
    rows = []
    for rpm in (0.03, 0.06, 0.10, 0.20):
        rows.append({
            "rpm_usd_per_1000_views": rpm,
            "views_needed_for_51000_usd": round(51000 / rpm * 1000),
            "source": "unofficial creator-reported sample range, "
                      "not a YouTube rate card"})
    return {
        "claim_label": "unverified anecdote: a bank-balance "
                       "screenshot in a video is not audited "
                       "evidence of source, period, or method",
        "official_structure": "Shorts revenue is a pooled share "
                              "(45% to creators of their allocated "
                              "Creator Pool), not a fixed per-view "
                              "rate; no official RPM is published",
        "reused_content": "Repurposing content already online "
                          "without significant original commentary, "
                          "substantive modification, or added value "
                          "is ineligible for monetization, even "
                          "with the original creator's permission; "
                          "non-original Shorts earn no pool share",
        "copyright": "Footage found online stays its owner's "
                     "copyright; credit, editing, or an AI tool "
                     "assembling it does not transfer rights. "
                     "Safe routes: own footage, a licence you "
                     "hold, public domain, or a real exception",
        "views_math": rows,
        "verdict": "At creator-reported Shorts RPMs, the claimed "
                   "monthly figure implies roughly 255M-1.7B "
                   "engaged views in a month, from a format the "
                   "monetization policy is built to exclude when "
                   "the footage is pulled. Treat as unverified; "
                   "build original or licensed instead.",
    }


def synthetic_proof():
    plan = skill_mastery_plan({"skill": "Spanish conversation",
                               "level": "beginner",
                               "minutes_per_day": 45})
    pack = story_shorts_pack({
        "title": "The morning the bus left without me",
        "beats": ["The bus pulled away as I reached the corner",
                  "I walked the whole way and met an old friend",
                  "We now walk together every single morning"],
        "footage": [{"label": "my own phone clip of the street",
                     "source_type": "own"}],
        "original_value": "My own true story, told in my words, "
                          "over footage I filmed myself",
        "audio_plan": "my voiceover plus street ambience",
        "captions": True})
    refused = False
    try:
        story_shorts_pack({
            "title": "x story here now",
            "beats": ["one beat here", "two beat here",
                      "three beat here"],
            "footage": [{"label": "viral clip",
                         "source_type": "unlicensed"}],
            "original_value": "a story I wrote myself in full",
            "audio_plan": "voiceover", "captions": True})
    except ValueError:
        refused = True
    return {"plan_days": len(plan["days"]),
            "plan_total_minutes": plan["total_minutes"],
            "story_shots": len(pack["shots"]),
            "caption_chunks": len(pack["captions"]),
            "unlicensed_refused": refused}
