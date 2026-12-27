"""Workflow-as-connected-files intake for room jobs. Original code.

A job is not an "agent" to steer; it is a path through plain files:
a router routes to numbered stage folders, each stage contract names
what it reads, the one file it writes, and the check that can fail.
Intake runs a deterministic gap-check (required information vs what
was actually provided) and writes gaps.md before any work starts, so
missing inputs surface before a lane burns credits. The owner reviews
gaps; work stages stay blocked while a required input is missing.

Honest limits: the route, the gap-check, the stage order and the exit
checks are deterministic code. A model stage's *output* is not --
the folder narrows variance, it does not remove it. Mechanical steps
are labelled script/human/model so steady work leaves the model.

Stdlib only. No network, no model call, no creator code or branding.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import zipfile
from pathlib import Path

from .core import _id, _now, _scan

VERBS = ("routes", "reads", "uses", "writes", "reviews")
KINDS = ("script", "model", "human")
_AGENT_WORDS = re.compile(
    r"\b(agent|bot|assistant|copilot|chatgpt|gpt|ai)\b", re.I)
_MECHANICAL = re.compile(
    r"\b(fetch|download|convert|rename|move|copy|format|count|sort|"
    r"validate|check links?|resize|compress|transcribe|export|import|"
    r"send email|schedule)\b", re.I)
_SLUG = re.compile(r"[^a-z0-9]+")
MAX_STAGES = 12
MAX_REQUIRED = 30
MAX_TEXT = 4000
MAX_ZIP_BYTES = 5_000_000
MAX_ZIP_FILES = 250


def slugify(text, fallback="workflow"):
    slug = _SLUG.sub("-", str(text or "").strip().lower()).strip("-")
    return (slug[:60].strip("-") or fallback)


def _text(value, what, limit=300, minimum=1):
    if not isinstance(value, str) or len(value.strip()) < minimum \
            or len(value) > limit:
        raise ValueError(f"{what} must be {minimum}-{limit} chars of text")
    _scan(value)
    return value.strip()


def reframe(title, outcome=""):
    """Rename-the-problem check before building routing/agent code.

    Weinberg's 20/80 (1971) is a framing estimate from one worked
    example, not a measurement; it is reported here as a question --
    how much of this job exists only because of how it was named? --
    never as a statistic about the user's job.
    """
    title = _text(title, "title")
    outcome = _text(outcome, "outcome", limit=1000) if outcome else ""
    agent_words = sorted({m.group(0).lower()
                          for m in _AGENT_WORDS.finditer(title)})
    stripped = _AGENT_WORDS.sub("", title)
    stripped = re.sub(r"\s+", " ", stripped).strip(" -:") or title
    suggested = outcome or stripped
    return {
        "title": title,
        "agent_framing": bool(agent_words),
        "agent_words": agent_words,
        "suggested_workflow_name": suggested,
        "questions": [
            "What is the workflow, named as verb + outcome, with no "
            "'agent' in the goal?",
            "Which steps are the same every run? Those are a route "
            "and a check, not a persona to steer.",
            "Which step actually needs judgement? Only that step "
            "needs a model; the rest is script or human review.",
            "What file does each step read, and the one file it writes?",
        ],
        "weinberg_note": (
            "Framing check only: in Weinberg's 1971 worked example "
            "under a fifth of the code met the problem itself and "
            "much of the rest could go by reframing. That is an "
            "estimate to interrogate this job with, not a measured "
            "ratio for it."),
        "removable_if_reframed": (
            ["persona prompt", "agent routing/steering code",
             "handoff protocol between invented agents",
             "memory layer for one linear process"]
            if agent_words else []),
    }


def _required(required):
    if required is None:
        required = []
    if not isinstance(required, list) or len(required) > MAX_REQUIRED:
        raise ValueError(f"required must be a list of <= {MAX_REQUIRED}")
    out, seen = [], set()
    for item in required:
        if isinstance(item, str):
            item = {"key": item, "label": item}
        if not isinstance(item, dict):
            raise ValueError("required items must be text or objects")
        key = slugify(_text(item.get("key", ""), "required key", 80))
        if key in seen:
            raise ValueError(f"duplicate required key: {key}")
        seen.add(key)
        out.append({
            "key": key,
            "label": _text(item.get("label") or key, "required label", 200),
            "why": _text(item["why"], "required why", 300)
                   if item.get("why") else "",
        })
    return out


def _provided(provided):
    if provided is None:
        provided = {}
    if not isinstance(provided, dict) or len(provided) > MAX_REQUIRED:
        raise ValueError("provided must be an object of key -> value")
    out = {}
    for key, value in provided.items():
        out[slugify(_text(str(key), "provided key", 80))] = \
            _text(str(value), f"provided {key}", MAX_TEXT) \
            if str(value).strip() else ""
    return {k: v for k, v in out.items() if v}


def gap_check(required, provided):
    """Deterministic: ready only when every required key is provided.

    Placeholder-looking values ("tbd", "?", "later") count as missing:
    a gap-check that passes on filler is worse than none.
    """
    req, prov = _required(required), _provided(provided)
    filler = {"tbd", "?", "-", "later", "unknown", "n/a", "none", "todo"}
    gaps = []
    for item in req:
        value = prov.get(item["key"], "")
        if not value or value.strip().lower() in filler:
            gaps.append({
                "key": item["key"], "label": item["label"],
                "question": f"What is the {item['label']}?"
                            + (f" ({item['why']})" if item["why"] else ""),
            })
    ready = not gaps
    lines = ["# Gaps", "",
             "Status: READY — every required input is present."
             if ready else
             "Status: BLOCKED — work does not start until these land.",
             ""]
    if gaps:
        lines += [f"- [ ] **{g['key']}** — {g['question']}" for g in gaps]
        lines += ["", "Owner reviews this list; fill a gap by providing "
                      "the value, never by deleting the requirement."]
    else:
        lines += ["Owner review: no gaps. The route may start."]
    return {"ready": ready, "gaps": gaps,
            "provided_keys": sorted(prov), "gaps_md": "\n".join(lines) + "\n"}


def _stage_kind(name, job, kind):
    if kind:
        if kind not in KINDS:
            raise ValueError(f"stage kind must be one of {KINDS}")
        return kind
    if re.search(r"\b(review|approve|sign[- ]?off)\b", name + " " + job, re.I):
        return "human"
    if _MECHANICAL.search(name + " " + job):
        return "script"
    return "model"


def _relative(value):
    # Reject ambiguous Windows and POSIX paths even on the other platform.
    if (not isinstance(value, str) or not value or "\\" in value
            or any(c in value for c in ':*?"<>|')
            or any(part in ("", ".", "..") or part.endswith((" ", "."))
                   or any(ord(c) < 32 for c in part)
                   or part.split(".")[0].upper() in
                   {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                    *(f"LPT{i}" for i in range(1, 10))}
                   for part in value.split("/"))):
        raise ValueError("workflow path must be canonical and relative")
    return value


def _within(root, rel):
    rel = _relative(rel)
    dest = root
    for part in rel.split("/"):
        dest = dest / part
        if dest.is_symlink():
            raise ValueError("workflow symlink refused")
    if root not in dest.resolve().parents:
        raise ValueError("workflow path escapes root")
    return dest


def plan(title, outcome="", required=None, provided=None, stages=None):
    """Build the verb-labelled file graph. Every arrow has a verb."""
    title = _text(title, "title")
    outcome = _text(outcome, "outcome", limit=1000) if outcome else title
    req, prov = _required(required), _provided(provided)
    gaps = gap_check(req, prov)
    if stages is None:
        stages = [
            {"name": "intake", "job": "Gap-check the request against "
             "required information; write gaps.md.",
             "kind": "script",
             "reads": ["01_intake/request.md",
                       "01_intake/required-information.md"],
             "writes": "01_intake/gaps.md",
             "check": "contains: Status:"},
            {"name": "work", "job": f"Do the work: {outcome}",
             "reads": ["01_intake/request.md", "01_intake/gaps.md"],
             "writes": "02_work/output/result.md",
             "check": "nonempty"},
            {"name": "review", "job": "Owner reviews the result "
             "against the outcome; approve or send back.",
             "kind": "human",
             "reads": ["02_work/output/result.md"],
             "writes": "03_review/output/verdict.md",
             "check": "contains: approved"},
        ]
    if not isinstance(stages, list) or not stages \
            or len(stages) > MAX_STAGES:
        raise ValueError(f"stages must be a list of 1-{MAX_STAGES}")
    norm, seen = [], set()
    for i, stage in enumerate(stages, 1):
        if not isinstance(stage, dict):
            raise ValueError("each stage must be an object")
        name = slugify(_text(stage.get("name", ""), "stage name", 80))
        if name in seen:
            raise ValueError(f"duplicate stage: {name}")
        seen.add(name)
        folder = f"{i:02d}_{name}"
        job = _text(stage.get("job") or name, "stage job", 1000)
        writes = stage.get("writes") or f"{folder}/output/result.md"
        writes = _text(writes, "stage writes", 200)
        _relative(writes)
        if not (writes.startswith(f"{folder}/output/")
                or (i == 1 and name == "intake"
                    and writes == "01_intake/gaps.md")):
            raise ValueError("stage writes must stay in its own output folder")
        reads = stage.get("reads") or (
            [norm[-1]["writes"]] if norm else ["01_intake/request.md"])
        if not isinstance(reads, list) or len(reads) > 10:
            raise ValueError("stage reads must be a list of <= 10 paths")
        reads = [_text(r, "stage read", 200) for r in reads]
        for r in reads:
            _relative(r)
        reference = stage.get("reference") or []
        if not isinstance(reference, list) or len(reference) > 10:
            raise ValueError("stage reference must be a list of <= 10")
        reference = [_text(r, "reference", 200) for r in reference]
        for r in reference:
            _relative(r)
        check = _text(stage.get("check") or "nonempty", "stage check", 200)
        if check != "nonempty" and not check.startswith("contains:"):
            raise ValueError("stage check must be 'nonempty' or "
                             "'contains: <text>'")
        kind = _stage_kind(name, job, stage.get("kind"))
        contract_chars = len(job) + sum(len(r) for r in reads + reference)
        norm.append({
            "index": i, "name": name, "folder": folder, "job": job,
            "kind": kind, "reads": reads, "writes": writes,
            "reference": reference, "check": check,
            "review_gate": kind == "human",
            # Honest estimate, labelled: contract + named files only,
            # not a measured token count of any real run.
            "context_estimate_tokens": max(1, contract_chars // 4),
        })
    edges = [{"from": "AGENTS.md", "verb": "routes",
              "to": f"{norm[0]['folder']}/CONTEXT.md"}]
    for stage in norm:
        for r in stage["reads"]:
            edges.append({"from": f"{stage['folder']}/CONTEXT.md",
                          "verb": "reads", "to": r})
        for r in stage["reference"]:
            edges.append({"from": f"{stage['folder']}/CONTEXT.md",
                          "verb": "uses", "to": r})
        edges.append({"from": stage["folder"], "verb": "writes",
                      "to": stage["writes"]})
        if stage["review_gate"]:
            edges.append({"from": "owner", "verb": "reviews",
                          "to": stage["writes"]})
    for a, b in zip(norm, norm[1:]):
        edges.append({"from": a["writes"], "verb": "routes",
                      "to": f"{b['folder']}/CONTEXT.md"})
    assert all(e["verb"] in VERBS for e in edges)
    return {
        "title": title, "outcome": outcome, "slug": slugify(title),
        "reframe": reframe(title, outcome),
        "required": req, "provided": prov,
        "ready": gaps["ready"], "gaps": gaps["gaps"],
        "stages": norm, "edges": edges,
        "graph_lines": [f"{e['from']} —{e['verb']}→ {e['to']}"
                        for e in edges],
        "determinism": ("Route, gap-check, stage order and exit checks "
                        "are deterministic code. A model stage's output "
                        "is not; the folder narrows variance, it does "
                        "not remove it."),
    }


def _contract(stage):
    lines = [f"# Stage {stage['index']:02d}: {stage['name']}", "",
             f"Job: {stage['job']}", f"Kind: {stage['kind']}"
             + (" (owner gate: approval required)" if stage["review_gate"]
                else ""), "", "## Reads (working files, change every run)"]
    lines += [f"- {r}" for r in stage["reads"]] or ["- (none)"]
    lines += ["", "## Uses (reference, stable across runs)"]
    lines += [f"- {r}" for r in stage["reference"]] or ["- (none)"]
    lines += ["", "## Writes (exactly one output; edit it before the "
              "next stage runs)", f"- {stage['writes']}", "",
              "## Check (must pass without asking a model's opinion)",
              f"- {stage['check']}", ""]
    return "\n".join(lines)


def scaffold(root, plan_dict):
    """Write the folder. Refuses to overwrite a non-empty tree."""
    root = Path(root)
    if root.is_symlink():
        raise ValueError("workflow root must not be a symlink")
    if root.exists() and any(root.iterdir()):
        raise ValueError(f"refusing to overwrite non-empty {root}")
    root.mkdir(parents=True, exist_ok=True)
    root = root.resolve()
    p = _canonical_plan(plan_dict)
    gaps = gap_check(p["required"], p["provided"])
    files = {
        "AGENTS.md": (
            f"# {p['title']}\n\nOutcome: {p['outcome']}\n\n"
            "Router: read stages in number order. Each stage contract "
            "names what it reads, the one file it writes, and its "
            "check. Do not start a stage while gaps.md says BLOCKED. "
            "Any model or person can run this folder; the route is "
            "the files, not a persona.\n\n## Graph\n\n"
            + "\n".join(f"- {line}" for line in p["graph_lines"]) + "\n"),
        "plan.json": json.dumps(p, indent=2) + "\n",
        "01_intake/request.md": f"# Request\n\n{p['title']}\n\n"
                                f"Outcome: {p['outcome']}\n",
        "01_intake/required-information.md": "# Required information\n\n"
            + ("\n".join(f"- **{r['key']}** — {r['label']}"
                         + (f" ({r['why']})" if r["why"] else "")
                         + (f"\n  Provided: {p['provided'][r['key']]}"
                            if r["key"] in p["provided"] else
                            "\n  Provided: (missing)")
                         for r in p["required"]) or "- (none required)")
            + "\n",
        "01_intake/gaps.md": gaps["gaps_md"],
    }
    for stage in p["stages"]:
        files[f"{stage['folder']}/CONTEXT.md"] = _contract(stage)
        files[f"{stage['folder']}/STATUS.md"] = \
            f"Status: pending\nStage: {stage['name']}\n"
        files[f"{stage['folder']}/output/.gitkeep"] = ""
    for rel, text in files.items():
        dest = (root / rel).resolve()
        if root not in dest.parents and dest != root:
            raise ValueError(f"path escapes workflow root: {rel}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
    return {"root": str(root), "files": sorted(files),
            "ready": gaps["ready"], "gaps": gaps["gaps"]}


def _canonical_plan(p):
    try:
        rebuilt = plan(p["title"], p["outcome"], p["required"], p["provided"],
                       [{k: stage[k] for k in ("name", "job", "kind", "reads",
                         "writes", "reference", "check")} for stage in p["stages"]])
    except (KeyError, TypeError, AttributeError) as e:
        raise ValueError("invalid workflow plan") from e
    if rebuilt != p:
        raise ValueError("workflow plan metadata is not canonical")
    return rebuilt


def _load(root):
    root = Path(root)
    if root.is_symlink():
        raise ValueError("workflow root must not be a symlink")
    root = root.resolve()
    plan_path = _within(root, "plan.json")
    if not plan_path.is_file():
        raise ValueError("not a workflow folder (no plan.json)")
    return root, _canonical_plan(json.loads(plan_path.read_text(encoding="utf-8")))


def walk(root):
    """Cold-start audit: can a fresh person/model resume from files?"""
    root, p = _load(root)
    problems, stage_states = [], []
    gaps_text = ""
    gaps_path = _within(root, "01_intake/gaps.md")
    if gaps_path.is_file():
        gaps_text = gaps_path.read_text(encoding="utf-8")
    else:
        problems.append("missing 01_intake/gaps.md")
    blocked = "Status: BLOCKED" in gaps_text
    if gaps_text and blocked == bool(p.get("ready")):
        problems.append("gaps.md disagrees with plan.json; re-run "
                        "the gap-check instead of editing either file")
        blocked = True
    resume = None
    for stage in p["stages"]:
        contract = _within(root, stage["folder"] + "/CONTEXT.md")
        status_path = _within(root, stage["folder"] + "/STATUS.md")
        state = "pending"
        if not contract.is_file():
            problems.append(f"missing {stage['folder']}/CONTEXT.md")
        else:
            text = contract.read_text(encoding="utf-8")
            for marker in ("## Reads", "## Writes", "## Check"):
                if marker not in text:
                    problems.append(
                        f"{stage['folder']}/CONTEXT.md lacks {marker}")
        if status_path.is_file():
            status = status_path.read_text(encoding="utf-8")
            if "Status: done" in status:
                state = "done"
                m = re.search(r"Output-Sha256: ([0-9a-f]{64})", status)
                out = _within(root, stage["writes"])
                if not out.is_file():
                    state = "stale"
                    problems.append(f"{stage['name']}: output missing")
                elif not m or hashlib.sha256(
                        out.read_bytes()).hexdigest() != m.group(1):
                    # Edit surface used: output changed after the check.
                    state = "edited"
                else:
                    try:
                        done = _passes(stage, out.read_text(encoding="utf-8"))
                    except UnicodeDecodeError:
                        done = False
                    if not done:
                        state = "edited"
        stage_states.append({"name": stage["name"], "state": state,
                             "kind": stage["kind"]})
        if resume is None and state != "done":
            resume = stage["name"]
    return {"root": str(root), "title": p["title"], "blocked": blocked,
            "problems": problems, "stages": stage_states,
            "resume_stage": None if blocked else resume,
            "complete": resume is None and not blocked and not problems}


def _passes(stage, output):
    check = stage["check"]
    return bool(output.strip()) and (not check.startswith("contains:")
           or check.split(":", 1)[1].strip().lower() in output.lower())


def advance(root, stage_name, output, approved=False):
    """Run one stage boundary: order, gap gate, review gate, check."""
    root, p = _load(root)
    stage_row = next((s for s in p["stages"] if s["name"] == stage_name),
                     None)
    if stage_row and stage_row["kind"] == "script" \
            and stage_name == "intake" and not str(output or "").strip():
        # Deterministic step: the gap-check writes its own output;
        # nobody types a status line by hand.
        output = _within(root, "01_intake/gaps.md").read_text(encoding="utf-8")
    output = _text(output, "stage output", 100_000)
    state = walk(root)
    if state["blocked"]:
        raise PermissionError("gaps.md is BLOCKED; fill required "
                              "information before work starts")
    if state["problems"]:
        raise ValueError(f"workflow folder is damaged: {state['problems']}")
    stage = next((s for s in p["stages"] if s["name"] == stage_name), None)
    if stage is None:
        raise ValueError(f"unknown stage: {stage_name}")
    if state["resume_stage"] != stage_name:
        raise PermissionError(
            f"stages run in order; next is {state['resume_stage']!r}, "
            f"not {stage_name!r}")
    if stage["review_gate"] and not approved:
        raise PermissionError("owner review gate: approval required")
    check = stage["check"]
    if check.startswith("contains:"):
        needle = check.split(":", 1)[1].strip()
        if needle.lower() not in output.lower():
            raise ValueError(f"exit check failed: output must contain "
                             f"{needle!r}")
    elif not output.strip():
        raise ValueError("exit check failed: output is empty")
    dest = _within(root, stage["writes"])
    if root not in dest.parents:
        raise ValueError("stage writes escapes workflow root")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(output if output.endswith("\n") else output + "\n",
                    encoding="utf-8")
    digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    _within(root, stage["folder"] + "/STATUS.md").write_text(
        f"Status: done\nStage: {stage['name']}\n"
        f"Output: {stage['writes']}\nOutput-Sha256: {digest}\n",
        encoding="utf-8")
    # Re-running a stage invalidates everything downstream: a review
    # of the old output must never bless the new one.
    for later in p["stages"]:
        if later["index"] > stage["index"]:
            _within(root, later["folder"] + "/STATUS.md").write_text(
                f"Status: pending\nStage: {later['name']}\n",
                encoding="utf-8")
    after = walk(root)
    return {"stage": stage_name, "wrote": stage["writes"],
            "sha256": digest, "next_stage": after["resume_stage"],
            "complete": after["complete"]}


def export_zip(root):
    """Share the folder as a zip (any model/person can open it)."""
    root, _p = _load(root)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(root.rglob("*")):
            if path.is_file() and not path.is_symlink():
                z.write(path, path.relative_to(root).as_posix())
    return buf.getvalue()


def import_zip(base, slug, data):
    """Import only canonical, confined bundles; imported approvals are untrusted."""
    if not isinstance(data, (bytes, bytearray)) or len(data) > MAX_ZIP_BYTES:
        raise ValueError("workflow zip must be <= 5 MB")
    dest_root = Path(base).resolve() / slugify(slug)
    if dest_root.is_symlink() or (dest_root.exists() and any(dest_root.iterdir())):
        raise ValueError("refusing to overwrite an existing workflow")
    with zipfile.ZipFile(io.BytesIO(bytes(data))) as z:
        infos = z.infolist()
        if len(infos) > MAX_ZIP_FILES or sum(i.file_size for i in infos) > MAX_ZIP_BYTES:
            raise ValueError("expanded workflow zip exceeds limits")
        names = set()
        folded = set()
        for info in infos:
            name = _relative(info.filename.rstrip("/") if info.is_dir()
                             else info.filename)
            if name.casefold() in folded or info.external_attr >> 28 == 0o12:
                raise ValueError("duplicate or symlink zip entry refused")
            names.add(name)
            folded.add(name.casefold())
        if "plan.json" not in names:
            raise ValueError("not a workflow zip (no plan.json)")
        file_names = {i.filename for i in infos if not i.is_dir()}
        for name in names:
            parts = name.split("/")
            if any("/".join(parts[:i]) in file_names for i in range(1, len(parts))):
                raise ValueError("zip file conflicts with a parent directory")
        p = _canonical_plan(json.loads(z.read("plan.json")))
        # Create a fresh local route from validated inputs. Imported STATUS
        # files are not authenticated owner approvals. Keep outputs for
        # review/re-run, but never mark them done without local checks.
        # Check the complete archive before creating the destination.
        extracted = {i.filename: z.read(i) for i in infos if not i.is_dir()}
        generated = scaffold(dest_root, p)
        for rel, content in extracted.items():
            if rel.casefold() in {p.casefold() for p in generated["files"]}:
                continue
            dest = _within(dest_root, rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
    return walk(dest_root)


# -- room integration ---------------------------------------------------

def _ensure(room):
    room.db.executescript("""
    CREATE TABLE IF NOT EXISTS wf_jobs(
      id TEXT PRIMARY KEY, task_id TEXT, room_id TEXT, root TEXT,
      plan_json TEXT, state TEXT, created_by TEXT,
      created INTEGER, updated INTEGER);
    """)
    room.db.commit()


def _base():
    return Path(os.environ.get("KEVOROOM_WORKFLOWS_DIR", "workflows"))


def _job(room, actor, job_id):
    _ensure(room)
    meta = room.db.execute("SELECT room_id FROM wf_jobs WHERE id=?",
                           (job_id,)).fetchone()
    if not meta:
        raise ValueError("unknown workflow job")
    rm = room._room(meta["room_id"])
    _require_plaintext(room, rm)
    room._require_member(actor, rm)
    return dict(room.db.execute("SELECT * FROM wf_jobs WHERE id=?",
                                (job_id,)).fetchone())


def _require_plaintext(room, rm):
    room._require_not_public(rm, "workflow jobs")
    if rm["e2ee"]:
        raise PermissionError("workflow files are unavailable in E2EE rooms")


def _public(room, job):
    p = json.loads(job["plan_json"])
    state = None
    if Path(job["root"]).exists():
        try:
            state = walk(job["root"])
        except (ValueError, OSError, UnicodeDecodeError) as e:
            # One damaged/legacy folder must not error the whole list.
            state = {"root": job["root"], "title": p["title"],
                     "blocked": True, "stages": [], "resume_stage": None,
                     "complete": False,
                     "problems": [f"workflow folder is damaged: {e}"]}
    return {"workflow_id": job["id"], "task_id": job["task_id"],
            "title": p["title"], "outcome": p["outcome"],
            "state": job["state"], "ready": p["ready"],
            "gaps": p["gaps"], "reframe": p["reframe"],
            "graph_lines": p["graph_lines"], "stages": p["stages"],
            "determinism": p["determinism"], "walk": state}


def start(room, actor, room_id, title, outcome="", required=None,
          provided=None, stages=None, base=None):
    """Core journey: intake a job as a workflow, gap-gated, task-linked.

    The linked task stays Proposed (intake only, unclaimable) while
    gaps block or the prompt gate is missing -- this never fakes a
    gate to make work look buildable.
    """
    with room.lock:
        rm = room._room(room_id)
        _require_plaintext(room, rm)
        room._require_active(actor, rm)
        room._require_member(actor, rm, write=True)
        p = plan(title, outcome, required, provided, stages)
        _ensure(room)
        job_id = _id()
        root = (Path(base) if base else _base()) / f"{p['slug']}-{job_id[:8]}"
        scaffold(root, p)
        try:
            task = room.create_task(actor, rm["id"], p["title"],
                                    status="Proposed")
        except Exception:
            import shutil
            shutil.rmtree(root, ignore_errors=True)
            raise
        state = "ready" if p["ready"] else "blocked"
        room.db.execute(
            "INSERT INTO wf_jobs VALUES(?,?,?,?,?,?,?,?,?)",
            (job_id, task["task_id"], rm["id"], str(root.resolve()),
             json.dumps(p), state, actor["id"], _now(), _now()))
        room.db.commit()
        room._audit(actor["id"], "workflow_start", p["title"])
        return _public(room, _job(room, actor, job_id))


def list_jobs(room, actor, room_id=None):
    with room.lock:
        _ensure(room)
        rows = room.db.execute(
            "SELECT id, room_id FROM wf_jobs ORDER BY created DESC LIMIT 50").fetchall()
        out = []
        for row in rows:
            job = dict(row)
            rm = room._room(job["room_id"])
            if room_id and rm["id"] != room._room(room_id)["id"]:
                continue
            try:
                _require_plaintext(room, rm)
                room._require_member(actor, rm)
            except PermissionError:
                continue
            out.append(_public(room, _job(room, actor, job["id"])))
        return out


def get(room, actor, workflow_id):
    with room.lock:
        job = _job(room, actor, workflow_id)
        rm = room._room(job["room_id"])
        _require_plaintext(room, rm)
        room._require_member(actor, rm)
        return _public(room, job)


def fill(room, actor, workflow_id, provided):
    """Provide missing inputs; rewrites gaps.md. Refused mid-run."""
    with room.lock:
        job = _job(room, actor, workflow_id)
        rm = room._room(job["room_id"])
        _require_plaintext(room, rm)
        room._require_active(actor, rm)
        room._require_member(actor, rm, write=True)
        state = walk(job["root"])
        if any(s["state"] == "done" for s in state["stages"]):
            raise PermissionError(
                "inputs cannot change after a stage has run; start a "
                "new workflow so the record stays honest")
        p = json.loads(job["plan_json"])
        merged = {**p["provided"], **_provided(provided)}
        p = plan(p["title"], p["outcome"], p["required"], merged,
                 [{k: s[k] for k in
                   ("name", "job", "kind", "reads", "writes",
                    "reference", "check")} for s in p["stages"]])
        gaps = gap_check(p["required"], p["provided"])
        root, _ = _load(job["root"])
        _within(root, "01_intake/gaps.md").write_text(gaps["gaps_md"], encoding="utf-8")
        _within(root, "plan.json").write_text(json.dumps(p, indent=2) + "\n", encoding="utf-8")
        req_lines = ["# Required information", ""]
        for r in p["required"]:
            req_lines.append(f"- **{r['key']}** — {r['label']}")
            req_lines.append(
                f"  Provided: {p['provided'].get(r['key'], '(missing)')}")
        _within(root, "01_intake/required-information.md").write_text(
            "\n".join(req_lines) + "\n", encoding="utf-8")
        new_state = "ready" if p["ready"] else "blocked"
        room.db.execute(
            "UPDATE wf_jobs SET plan_json=?, state=?, updated=? WHERE id=?",
            (json.dumps(p), new_state, _now(), workflow_id))
        room.db.commit()
        room._audit(actor["id"], "workflow_fill", p["title"])
        return _public(room, _job(room, actor, workflow_id))


def advance_job(room, actor, workflow_id, stage, output, approved=False):
    with room.lock:
        job = _job(room, actor, workflow_id)
        rm = room._room(job["room_id"])
        _require_plaintext(room, rm)
        room._require_active(actor, rm)
        room._require_member(actor, rm, write=True)
        p = json.loads(job["plan_json"])
        stage_row = next((s for s in p["stages"] if s["name"] == stage),
                         None)
        if not p["ready"]:
            raise PermissionError("gaps block this workflow; fill "
                                  "required information first")
        if stage_row and stage_row["review_gate"]:
            room._require_owner(actor)  # owner reviews, nobody else
        result = advance(job["root"], stage, output, approved=approved)
        new_state = "complete" if result["complete"] else "running"
        room.db.execute(
            "UPDATE wf_jobs SET state=?, updated=? WHERE id=?",
            (new_state, _now(), workflow_id))
        room.db.commit()
        room._audit(actor["id"], "workflow_advance",
                    f"{p['title']}:{stage}")
        return {**result, "workflow": _public(room, _job(room, actor, workflow_id))}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(
        description="Workflow-as-connected-files: plan, scaffold, "
                    "walk, advance, export, import.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("walk", "export"):
        s = sub.add_parser(name); s.add_argument("root")
        if name == "export":
            s.add_argument("out")
    s = sub.add_parser("advance")
    s.add_argument("root"); s.add_argument("stage")
    s.add_argument("--output", required=True)
    s.add_argument("--approved", action="store_true")
    s = sub.add_parser("import")
    s.add_argument("base"); s.add_argument("slug"); s.add_argument("zip")
    args = ap.parse_args(argv)
    if args.cmd == "walk":
        print(json.dumps(walk(args.root), indent=2))
    elif args.cmd == "advance":
        print(json.dumps(advance(args.root, args.stage, args.output,
                                 approved=args.approved), indent=2))
    elif args.cmd == "export":
        Path(args.out).write_bytes(export_zip(args.root))
        print(args.out)
    elif args.cmd == "import":
        print(json.dumps(import_zip(args.base, args.slug,
                                    Path(args.zip).read_bytes()),
                         indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
