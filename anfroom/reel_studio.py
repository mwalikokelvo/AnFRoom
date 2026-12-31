"""Original reel studio core (Dec 15, 2026 video harvest).

Mechanisms learned, style/content not cloned: workspace folders,
master style sheet, storyboard, captions, export metadata.
Render-plan only: no execution, no network, no Edge-TTS (voice/service
rights not cleared). Use own voice or licensed local TTS.
"""
import re
import math

ALLOWED_TTS = {"own_voice", "kokoro", "piper", "chatterbox"}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def validate_style_sheet(sheet):
    """Return list of problems; empty means valid original style sheet."""
    p = []
    if not isinstance(sheet, dict):
        return ["style sheet must be an object"]
    for k in ("name", "palette", "type", "transitions", "caption_style",
              "provenance"):
        if not sheet.get(k):
            p.append(f"missing {k}")
    pal = sheet.get("palette") or {}
    if not isinstance(pal, dict):
        p.append("palette must be an object")
        pal = {}
    if not isinstance(sheet.get("transitions"), list):
        p.append("transitions must be a list")
    for k, v in pal.items():
        if not HEX.match(str(v)):
            p.append(f"palette.{k} must be #rrggbb")
    prov = str(sheet.get("provenance", "")).lower()
    if "original" not in prov:
        p.append("provenance must state original style, mechanisms only")
    if "clone" in prov and not any(x in prov for x in
            ("not a clone", "no clone", "not cloning", "never clone")):
        p.append("cloning another creator's style is refused")
    return p


def _finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def validate_storyboard(scenes):
    p, t = [], 0.0
    if not isinstance(scenes, list) or not scenes:
        return ["storyboard needs at least one scene in a list"]
    for i, s in enumerate(scenes):
        if not isinstance(s, dict):
            p.append(f"scene {i}: must be an object")
            continue
        if not s.get("visual"):
            p.append(f"scene {i}: missing visual")
        d = s.get("duration_s", 0)
        if not _finite_number(d) or d <= 0:
            p.append(f"scene {i}: duration_s must be positive")
        else:
            t += float(d)
        if s.get("tts") and (not isinstance(s["tts"], str) or s["tts"] not in ALLOWED_TTS):
            p.append(f"scene {i}: tts {s['tts']} not cleared; use own voice "
                     "or licensed local TTS, never Edge-TTS")
    if not _finite_number(t):
        p.append("storyboard total duration must be finite")
    elif t > 180:
        p.append("reel over 180s; split or shorten")
    return p


def _ts(sec, vtt=False):
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    sep = "." if vtt else ","
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def captions(words, fmt="srt", max_chars=42, max_dur=4.0):
    """Chunk Whisper-style word timestamps [{word,start,end}] to SRT/VTT."""
    words = [w for w in words if w.get("start", -1) >= 0 and w.get("end", -1) >= w.get("start", 0)]
    cues, cur = [], []
    for w in words:
        if cur and (len(" ".join(x["word"] for x in cur)) + 1 + len(w["word"])
                    > max_chars or w["end"] - cur[0]["start"] > max_dur):
            cues.append(cur)
            cur = []
        cur.append(w)
    if cur:
        cues.append(cur)
    vtt = fmt == "vtt"
    out = ["WEBVTT", ""] if vtt else []
    for i, c in enumerate(cues, 1):
        if not vtt:
            out.append(str(i))
        out.append(f"{_ts(c[0]['start'], vtt)} --> {_ts(c[-1]['end'], vtt)}")
        out.append(" ".join(x["word"] for x in c))
        out.append("")
    return "\n".join(out)


def export_metadata(title, description, tags, assets):
    """Metadata + disclosure + per-asset licence checklist."""
    problems = []
    for a in assets:
        if not a.get("licence") or not a.get("source"):
            problems.append(f"asset {a.get('name','?')}: licence+source required")
        tool = re.sub(r"[^a-z]", "", str(a.get("tool", "")).lower())
        if "edgetts" in tool or "microsoftedge" in tool:
            problems.append("Edge-TTS not cleared for narration")
    return {
        "title": title.strip(), "description": description.strip(),
        "tags": sorted({t.strip().lower().lstrip("#") for t in tags if t.strip()}),
        "disclosure": "Original creation. AI/synthetic media disclosed where "
                      "used; style is original, mechanisms learned only.",
        "licence_checklist": assets, "problems": problems,
        "ready": not problems and bool(title.strip()),
    }


def validate_workspace(folders):
    need = {"raw", "style", "export"}
    have = {str(f).strip().lower() for f in folders}
    return [f"missing folder: {n}" for n in sorted(need - have)]


def render_plan(scenes, style_sheet):
    """Describe FFmpeg/HyperFrames steps; never execute here."""
    problems = validate_style_sheet(style_sheet) + validate_storyboard(scenes)
    return {
        "problems": problems,
        "steps": [
            "HyperFrames (Apache-2.0): HTML motion graphics per scene",
            "FFmpeg: cuts/concat; check build licence (LGPL vs GPL/libx264)",
            "Whisper (MIT): word timestamps -> captions() SRT/VTT",
            "Voice: own voice or licensed local TTS; Edge-TTS excluded",
            "Export metadata + synthetic disclosure + licence checklist",
        ],
        "total_s": sum(s["duration_s"] for s in scenes
                       if isinstance(s.get("duration_s"), (int, float))
                       and not isinstance(s.get("duration_s"), bool)),
        "execute": False,
    }

# --- Dec 25 delta: always-on style rule pack + render receipt gates ---
# Mechanisms only (folder contract, style.md rule, preview-then-render);
# no creator look/assets/code. Local Piper/Whisper/FFmpeg; Edge-TTS and
# cloud voices refused; HyperFrames optional only with telemetry off;
# no agent-vendor dependence. Long-first, sound-always, EN+ES.

WORKSPACE_CONTRACT = ("raw", "style-reference", "export")
SOUND_KINDS = {"dialogue", "ambient", "foley", "music"}
LOCAL_TOOLS = {"piper", "whisper", "ffmpeg", "kokoro", "own_voice"}


def validate_workspace_contract(folders):
    """raw/ + style-reference/ (alias style/) + export/ must all exist."""
    have = {str(f).strip().lower().strip("/") for f in folders}
    if "style" in have:
        have.add("style-reference")
    return [f"missing folder: {n}" for n in WORKSPACE_CONTRACT if n not in have]


def style_rule_pack(sheet):
    """Render an original style sheet as an always-on style.md rule pack.

    Returns (markdown, problems); markdown is '' when problems exist, so a
    cloned or incomplete sheet can never become a standing rule.
    """
    problems = validate_style_sheet(sheet)
    if not isinstance(sheet, dict):
        return "", problems
    for k in ("cuts", "motion", "sound"):
        if not sheet.get(k):
            problems.append(f"missing {k} rule")
    if problems:
        return "", problems
    lines = [
        f"# style.md — {sheet['name']} (always-on rule)",
        "",
        "Provenance: original style; mechanisms learned only, not a clone.",
        "Apply to every render until the owner edits this file.",
        "",
        f"- Cuts: {sheet['cuts']}",
        f"- Motion: {sheet['motion']}",
        f"- Sound: {sheet['sound']} (every scene carries sound; silent = reject)",
        f"- Captions: {sheet['caption_style']}",
        f"- Palette: {sheet['palette']}",
        f"- Type: {sheet['type']}",
        f"- Transitions: {', '.join(map(str, sheet['transitions']))}",
        "",
        "Gates: long video first, Shorts cut from the long; EN + ES tracks;",
        "neither the owner's face nor voice; dialogue scenes talk, other",
        "scenes use ambient/foley with mouth closed and no invented",
        "narration; preview approved before render; nothing uploads",
        "without the owner's tap.",
    ]
    return "\n".join(lines) + "\n", []


def render_receipt(project):
    """Validate a render project; return receipt dict, never executes.

    project keys: folders, style_sheet, format ('long'|'short'),
    long_id/long_duration_s (shorts), source_range [start,end] (shorts),
    scenes [{visual,duration_s,sound,tts?,mouth_closed?,narration?}],
    tracks {en: bool, es: bool}, tools [..], telemetry_disabled,
    owner_face, owner_voice, preview_approved, owner_tap, flow_credits_today.
    Approval flags are supplied metadata, not independently verified proof;
    neither readiness result authorizes execution or upload.
    """
    p = []
    if not isinstance(project, dict):
        p.append("project must be an object")
        project = {}
    folders = project.get("folders", [])
    if not isinstance(folders, list):
        p.append("folders must be a list")
        folders = []
    p += validate_workspace_contract(folders)
    _, style_problems = style_rule_pack(project.get("style_sheet"))
    p += style_problems
    scenes = project.get("scenes", [])
    board = validate_storyboard(scenes)
    if not isinstance(scenes, list):
        scenes = []
    if project.get("format") == "long":  # 180s cap is for reels/shorts
        board = [x for x in board if "over 180s" not in x]
    p += board
    total = sum(float(s["duration_s"]) for s in scenes if isinstance(s, dict)
                and _finite_number(s.get("duration_s")) and s["duration_s"] > 0)
    if not _finite_number(total):
        total = None
    for i, s in enumerate(scenes):
        if not isinstance(s, dict):
            continue
        sound = str(s.get("sound", "")).lower()
        if sound not in SOUND_KINDS:
            p.append(f"scene {i}: sound-always gate — sound must be one of "
                     f"{sorted(SOUND_KINDS)}, silent is rejected")
        if sound != "dialogue":
            if s.get("mouth_closed") is not True:
                p.append(f"scene {i}: non-dialogue scene needs mouth_closed")
            if s.get("narration"):
                p.append(f"scene {i}: no invented narration over "
                         "ambient/foley scenes")
    fmt = project.get("format")
    if fmt == "short":
        rng = project.get("source_range")
        long_duration = project.get("long_duration_s")
        if not isinstance(project.get("long_id"), str) or not project["long_id"].strip():
            p.append("long-first gate: a Short must name its source long_id")
        valid_duration = _finite_number(long_duration) and long_duration > 0
        if not valid_duration:
            p.append("long-first gate: Short needs finite positive long_duration_s")
        if (not isinstance(rng, list) or len(rng) != 2
                or not all(_finite_number(x) for x in rng)
                or not (0 <= rng[0] < rng[1])):
            p.append("long-first gate: Short needs finite source_range [start,end]")
        else:
            if valid_duration and rng[1] > long_duration:
                p.append("long-first gate: source_range exceeds the long video")
            if total is None or total > rng[1] - rng[0]:
                p.append("long-first gate: storyboard duration exceeds source_range")
    elif fmt != "long":
        p.append("format must be 'long' or 'short' (long first)")
    tracks = project.get("tracks", {})
    if not isinstance(tracks, dict):
        p.append("tracks must be an object")
        tracks = {}
    for lang in ("en", "es"):
        if tracks.get(lang) is not True:
            p.append(f"missing {lang.upper()} track (EN+ES always)")
    tools = project.get("tools", [])
    if not isinstance(tools, list):
        p.append("tools must be a list")
        tools = []
    accepted_tools = {re.sub(r"[^a-z]", "", tool) for tool in LOCAL_TOOLS}
    for tool in tools:
        t = re.sub(r"[^a-z]", "", str(tool).lower())
        if "edgetts" in t or "microsoftedge" in t:
            p.append("Edge-TTS refused: cloud voice, commercial rights "
                     "not cleared; use local Piper/Kokoro")
        elif t == "hyperframes" and project.get("telemetry_disabled") is not True:
            p.append("HyperFrames only with telemetry disabled "
                     "(HYPERFRAMES_NO_TELEMETRY=1) and local render")
        elif t not in accepted_tools and t != "hyperframes":
            p.append(f"tool {tool} not in local render lane "
                     f"{sorted(LOCAL_TOOLS)}")
    if project.get("owner_face") or project.get("owner_voice"):
        p.append("neither the owner's face nor voice may appear")
    if project.get("preview_approved") is not True:
        p.append("preview before render gate: explicit preview approval required")
    credits = project.get("flow_credits_today", 0)
    if not _finite_number(credits) or credits < 0:
        p.append("Flow budget gate: credits must be finite and nonnegative"); credits = 0
    if credits > 50:
        p.append("Flow budget gate: over 50 credits/day")
    return {
        "problems": p,
        "ready_to_render": not p,
        "upload_ready": not p and project.get("owner_tap") is True,
        "execute": False,
        "receipt": {
            "folders": list(WORKSPACE_CONTRACT),
            "format": fmt,
            "scenes": len(scenes),
            "total_s": total,
            "tracks": sorted(str(k) for k, v in tracks.items() if v is True),
            "tools": tools,
            "approval_basis": "caller-declared metadata, not verified approval",
            "gates": ["long-first", "sound-always", "EN+ES",
                      "no owner face/voice", "owner tap before upload",
                      "local Piper/Whisper/FFmpeg", "preview before render"],
        },
    }
