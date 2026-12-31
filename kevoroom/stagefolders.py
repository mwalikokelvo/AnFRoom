"""Stage folders: folder structure as agent architecture (original).

Adopted pattern (studied Dec 28, 2026; no code/text/look copied):
numbered stage folders carry sequencing, small routing files carry
context scoping, plain files carry state. Two modes:

- Build: scaffold the smallest workspace that carries a described
  process (pipeline / record_library / knowledge_bundle / context_map /
  umbrella), each stage with a CONTEXT.md contract (Inputs split
  working vs reference, Process, Outputs, Check, Gate).
- Restructure: audit an existing folder, classify every file
  (catalog/contract/factory/product/dead/keep-out), propose a
  migration map, and move only after explicit human approval.
  Nothing is ever deleted; dead files go to _archive/.

Plus: a validator (walk test: a memory-less agent must orient, act,
report from files alone), a context router (minimal L0-L4 pack with a
token budget), and gate/drift checks (human gate needs an approval
record pinned to output hashes; stale outputs block advancing).

Pure stdlib. CLI:
    python -m kevoroom.stagefolders build <root> --name X --stages a,b,c
    python -m kevoroom.stagefolders audit <root> [--json] [--html out]
    python -m kevoroom.stagefolders apply <root> --map map.json --approved-by NAME
    python -m kevoroom.stagefolders validate <root> [--json] [--html out]
    python -m kevoroom.stagefolders route <root> <stage> [--budget N]
    python -m kevoroom.stagefolders approve <root> <stage> --by NAME
    python -m kevoroom.stagefolders advance <root> <stage>
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import shutil
import sys
import time

FORMS = ("pipeline", "record_library", "knowledge_bundle",
         "context_map", "umbrella")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,48}$")
_STAGE_DIR = re.compile(r"^(\d{2})_([a-z0-9][a-z0-9-]*)$")
_SECRET_NAME = re.compile(
    r"(^\.env($|\.)|secret|credential|\.pem$|\.key$|id_rsa|token)",
    re.I)
_FACTORY_DIRS = {"_shared", "_templates", "_tools", "_meta",
                 "references", "templates", "sop", "sops", "policies"}
_CATALOG = {"AGENTS.md", "CONTEXT.md", "README.md", "CLAUDE.md",
            "GEMINI.md", "_index.md", "MAP.md"}
_DEAD_EXT = {".tmp", ".bak", ".old", ".orig", ".swp"}
_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv"}
CONTRACT_SECTIONS = ("Inputs", "Process", "Outputs", "Check", "Gate")
DEFAULT_BUDGET = 6000  # approx tokens for one stage's context pack


class StageError(ValueError):
    pass


def _root(root):
    root = os.path.realpath(root)
    if os.path.islink(root.rstrip(os.sep)) and not os.path.isdir(root):
        raise StageError("root is not a directory")
    return root


def _inside(root, path):
    """Resolve path under root; refuse escapes and symlink hops out."""
    full = os.path.realpath(os.path.join(root, path))
    if full != root and not full.startswith(root + os.sep):
        raise StageError(f"path escapes workspace: {path}")
    return full


def _write_new(path, text):
    if os.path.lexists(path):
        raise StageError(f"refusing to overwrite: {path}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "x", encoding="utf-8") as fh:
        fh.write(text)


def _slug(name, what="name"):
    if "/" in str(name) or "\\" in str(name) or ".." in str(name):
        raise StageError(f"invalid {what}: {name!r}")
    s = re.sub(r"[^a-z0-9]+", "-", str(name).strip().lower()).strip("-")
    if not _SLUG.match(s):
        raise StageError(f"invalid {what}: {name!r}")
    return s


def _read(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- build

def _contract(stage_dir, purpose, working, reference, outputs, gate):
    lines = [f"# {stage_dir} — {purpose}", "", "## Inputs"]
    for p in working:
        lines.append(f"- Working (this run): `{p}`")
    for p in reference:
        lines.append(f"- Reference (every run): `{p}`")
    if not working and not reference:
        lines.append("- Working (this run): `input/` (drop files here)")
    lines += ["", "## Process",
              f"Do the {purpose} step. Read only the inputs above; "
              "write only the outputs below.", "", "## Outputs"]
    for p in outputs:
        lines.append(f"- `{p}`")
    lines += ["", "## Check",
              "- Every output exists, is non-empty, and a human can "
              "open and edit it before the next stage reads it.",
              "", "## Gate", f"- {gate}", ""]
    return "\n".join(lines)


def build(root, name, stages, form="pipeline", gates=None):
    """Scaffold a workspace. Refuses to overwrite anything."""
    if form not in FORMS:
        raise StageError(f"unknown form {form!r}; choose {FORMS}")
    root = _root(root)
    if os.path.isdir(root) and os.listdir(root):
        raise StageError("build target exists and is not empty; "
                         "use restructure audit instead")
    name = _slug(name, "workspace name")
    gates = gates or {}
    created = []

    def put(rel, text):
        _write_new(_inside(root, rel), text)
        created.append(rel)

    if form == "pipeline" or form == "umbrella":
        stage_slugs = [_slug(s, "stage") for s in stages]
        if not stage_slugs or len(set(stage_slugs)) != len(stage_slugs):
            raise StageError("stages must be non-empty and unique")
        dirs = [f"{i+1:02d}_{s}" for i, s in enumerate(stage_slugs)]
        routing = "\n".join(
            f"| {d} | read `{d}/CONTEXT.md`, do that step only |"
            for d in dirs)
        put("AGENTS.md",
            f"# {name}\n\nFolder structure is the architecture: "
            "numbered stages run in order, each stage's `output/` "
            "feeds the next. Start at the root `CONTEXT.md`.\n\n"
            "| Stage | Routing |\n|---|---|\n" + routing + "\n")
        put("CONTEXT.md",
            f"# {name} — pipeline\n\nForm: {form}. Sequence: "
            + " → ".join(dirs)
            + ".\nStable rules live in `_shared/` (factory); per-run "
              "files live in each stage's `output/` (product). "
              "Never mix them.\n")
        for i, d in enumerate(dirs):
            working = ([f"../{dirs[i-1]}/output/"] if i else [])
            gate = gates.get(stage_slugs[i], "auto")
            if gate not in ("auto", "human"):
                raise StageError(f"gate must be auto|human: {gate}")
            put(f"{d}/CONTEXT.md", _contract(
                d, stage_slugs[i].replace("-", " "), working,
                ["../_shared/rules.md"], [f"{d}/output/result.md"],
                "human — stop and get approval before advancing"
                if gate == "human" else "auto — check section is the gate"))
            os.makedirs(_inside(root, f"{d}/output"), exist_ok=True)
            if i == 0:
                os.makedirs(_inside(root, f"{d}/input"), exist_ok=True)
        put("_shared/rules.md",
            "# Shared rules (factory — stable every run)\n\n"
            "- One folder, one job. Routing files point; they store "
            "almost nothing.\n- Edit a rule here once; every stage "
            "reads it as reference.\n")
        put("_templates/record.md", "# Record\n\nStatus: new\n")
        os.makedirs(_inside(root, "_tools"), exist_ok=True)
        os.makedirs(_inside(root, "_archive"), exist_ok=True)
    elif form in ("record_library", "knowledge_bundle", "context_map"):
        shelves = {
            "record_library": ["records"],
            "knowledge_bundle": ["sources", "concepts", "claims"],
            "context_map": ["nodes"],
        }[form]
        put("AGENTS.md",
            f"# {name}\n\nForm: {form}. Shelves: "
            + ", ".join(f"`{s}/`" for s in shelves)
            + ". Read root `CONTEXT.md` first; copy new records from "
              "`_templates/`; `_index.md` is generated, never edited.\n")
        put("CONTEXT.md",
            f"# {name} — {form}\n\nEach shelf holds same-shaped "
            "files copied from one template. Status lives on disk "
            "in each record, not in chat.\n")
        for shelf in shelves:
            put(f"{shelf}/CONTEXT.md", _contract(
                shelf, f"keep the {shelf} shelf",
                [f"{shelf}/"], ["../_templates/record.md"],
                [f"{shelf}/<slug>.md", "_index.md"],
                "auto — check section is the gate"))
        put("_templates/record.md",
            "# Record\n\nStatus: new\n\n## Summary\n\n## Evidence\n")
        put("_index.md", "# Index (generated)\n\n(empty)\n")
        os.makedirs(_inside(root, "_archive"), exist_ok=True)
    return {"root": root, "name": name, "form": form,
            "created": created}


# ----------------------------------------------------------- restructure

def _classify(root, rel, seen_hashes):
    base = os.path.basename(rel)
    parts = rel.split(os.sep)
    if _SECRET_NAME.search(base):
        return "keep-out", None  # never moved, never read
    if base in _CATALOG and len(parts) == 1:
        return "catalog", None
    if base == "CONTEXT.md" and len(parts) == 2 and _STAGE_DIR.match(parts[0]):
        return "contract", None
    if parts[0] in _FACTORY_DIRS:
        return "factory", None
    if "output" in parts:
        return "product", None
    ext = os.path.splitext(base)[1].lower()
    full = os.path.join(root, rel)
    if ext in _DEAD_EXT or (os.path.isfile(full)
                            and os.path.getsize(full) == 0):
        return "dead", f"_archive/{rel}"
    if os.path.isfile(full) and not os.path.islink(full):
        digest = _sha(full)
        if digest in seen_hashes:
            return "dead", f"_archive/{rel}"
        seen_hashes[digest] = rel
    if ext in (".xlsx", ".pptx", ".docx", ".csv", ".pdf"):
        return "product", f"01_intake/input/{base}"
    if ext == ".md" and len(parts) == 1:
        return "factory", f"_shared/{base}"
    return "product", None


def audit(root):
    """Classify every file; propose (never perform) a migration map."""
    root = _root(root)
    if not os.path.isdir(root):
        raise StageError("audit target is not a directory")
    files, seen = [], {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for fn in sorted(filenames):
            rel = os.path.relpath(os.path.join(dirpath, fn), root)
            role, dest = _classify(root, rel, seen)
            files.append({"path": rel, "role": role, "proposed": dest})
    counts = {}
    for f in files:
        counts[f["role"]] = counts.get(f["role"], 0) + 1
    return {"root": root, "counts": counts, "files": files,
            "moves": [f for f in files if f["proposed"]]}


def apply_map(root, migration, approved_by):
    """Perform approved moves only. No deletes; collisions refuse."""
    if not approved_by or not str(approved_by).strip():
        raise StageError("restructure needs a named human approval")
    root = _root(root)
    moves = migration.get("moves", [])
    plan = []
    for m in moves:
        src_rel, dst_rel = m["path"], m["proposed"]
        if _SECRET_NAME.search(os.path.basename(src_rel)):
            raise StageError(f"keep-out file in map: {src_rel}")
        src, dst = _inside(root, src_rel), _inside(root, dst_rel)
        if os.path.islink(src):
            raise StageError(f"refusing to move symlink: {src_rel}")
        if not os.path.isfile(src):
            raise StageError(f"missing source: {src_rel}")
        if os.path.lexists(dst):
            raise StageError(f"collision, refusing: {dst_rel}")
        plan.append((src_rel, dst_rel, src, dst))
    done = []
    for src_rel, dst_rel, src, dst in plan:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(src, dst)
        done.append({"from": src_rel, "to": dst_rel})
    manifest = {"approved_by": approved_by, "at": int(time.time()),
                "moves": done}
    _write_new(_inside(root, f"_archive/migration-{manifest['at']}.json"),
               json.dumps(manifest, indent=2))
    return manifest


# -------------------------------------------------------------- validate

def _stages(root):
    out = []
    if os.path.isdir(root):
        for entry in sorted(os.listdir(root)):
            m = _STAGE_DIR.match(entry)
            if m and os.path.isdir(os.path.join(root, entry)):
                out.append((int(m.group(1)), entry))
    return [d for _, d in sorted(out)]


def _parse_contract(text):
    sections, current = {}, None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            sections[current] = []
        elif current:
            sections[current].append(line)
    return {k: "\n".join(v) for k, v in sections.items()}


def _paths_in(text):
    return re.findall(r"`([^`]+)`", text or "")


def validate(root):
    """Walk test: orient, act, report — from the files alone."""
    root = _root(root)
    problems, warnings = [], []
    for entry in ("AGENTS.md", "CONTEXT.md"):
        p = os.path.join(root, entry)
        if not os.path.isfile(p):
            problems.append(f"missing routing file: {entry}")
        elif sum(1 for _ in open(p, encoding="utf-8",
                                 errors="replace")) > 80:
            warnings.append(f"{entry} over 80 lines: catalog is "
                            "carrying content")
    stages = _stages(root)
    nums = [int(d[:2]) for d in stages]
    if nums and nums != list(range(1, len(nums) + 1)):
        problems.append(f"stage numbering not contiguous: {nums}")
    routed = set()
    for d in stages:
        contract = os.path.join(root, d, "CONTEXT.md")
        if not os.path.isfile(contract):
            problems.append(f"{d}: missing CONTEXT.md contract")
            continue
        text = _read(contract)
        sections = _parse_contract(text)
        for s in CONTRACT_SECTIONS:
            if s not in sections or not sections[s].strip():
                problems.append(f"{d}: contract section empty/missing: {s}")
        for ref in _paths_in(sections.get("Inputs", "")):
            if "<" in ref:
                continue
            target = os.path.normpath(os.path.join(root, d, ref)) \
                if ref.startswith("..") else os.path.join(root, ref)
            routed.add(os.path.relpath(target, root))
            if not os.path.exists(target):
                # A prior stage's not-yet-produced output is legal.
                if "/output" not in ref and not ref.endswith("output/"):
                    problems.append(f"{d}: input does not exist: {ref}")
        if not os.path.isdir(os.path.join(root, d, "output")):
            warnings.append(f"{d}: no output/ handoff folder")
    # Drift: working files no contract routes to.
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [x for x in dirnames if x not in _SKIP_DIRS]
        for fn in filenames:
            rel = os.path.relpath(os.path.join(dirpath, fn), root)
            top = rel.split(os.sep)[0]
            if (top.startswith("_") or fn in _CATALOG
                    or _SECRET_NAME.search(fn)):
                continue
            if _STAGE_DIR.match(top) and fn != "CONTEXT.md" \
                    and "output" not in rel.split(os.sep) \
                    and "input" not in rel.split(os.sep):
                warnings.append(f"drift: unrouted file in stage: {rel}")
    return {"root": root, "stages": stages, "problems": problems,
            "warnings": warnings, "ok": not problems}


def route(root, stage, budget=DEFAULT_BUDGET):
    """Minimal context pack for one stage, with a token estimate."""
    root = _root(root)
    stages = _stages(root)
    match = [d for d in stages if d == stage or d[3:] == stage]
    if not match:
        raise StageError(f"unknown stage {stage!r}; have {stages}")
    d = match[0]
    pack = []

    def add(rel, layer):
        full = _inside(root, rel)
        if os.path.isfile(full):
            chars = os.path.getsize(full)
            pack.append({"path": rel, "layer": layer,
                         "tokens_est": max(1, chars // 4)})

    add("AGENTS.md", "L0 routing")
    add("CONTEXT.md", "L1 routing")
    add(f"{d}/CONTEXT.md", "L2 contract")
    text = _read(os.path.join(root, d, "CONTEXT.md"))
    sections = _parse_contract(text)
    for line in sections.get("Inputs", "").splitlines():
        refs = _paths_in(line)
        if not refs:
            continue
        ref = refs[0]
        rel = os.path.normpath(os.path.join(d, ref)) \
            if ref.startswith("..") else ref
        layer = ("L3 reference" if "reference" in line.lower()
                 else "L4 working")
        if os.path.isdir(_inside(root, rel)):
            for fn in sorted(os.listdir(_inside(root, rel))):
                add(os.path.join(rel, fn), layer)
        else:
            add(rel, layer)
    total = sum(p["tokens_est"] for p in pack)
    return {"stage": d, "pack": pack, "tokens_est": total,
            "budget": budget, "over_budget": total > budget}


# ----------------------------------------------------------------- gates

def _stage_outputs(root, d):
    text = _read(os.path.join(root, d, "CONTEXT.md"))
    sections = _parse_contract(text)
    return [p for p in _paths_in(sections.get("Outputs", ""))
            if "<" not in p], sections


def approve(root, stage, by):
    """Record human approval pinned to current output hashes."""
    if not by or not str(by).strip():
        raise StageError("approval needs a named human")
    root = _root(root)
    d = route(root, stage)["stage"]
    outputs, _ = _stage_outputs(root, d)
    hashes = {}
    for rel in outputs:
        full = _inside(root, rel)
        if not os.path.isfile(full) or os.path.getsize(full) == 0:
            raise StageError(f"cannot approve, output missing/empty: {rel}")
        hashes[rel] = _sha(full)
    record = {"stage": d, "approved_by": by, "at": int(time.time()),
              "output_hashes": hashes}
    path = _inside(root, f"{d}/output/.gate-approval.json")
    if os.path.lexists(path):
        os.remove(path)
    _write_new(path, json.dumps(record, indent=2))
    return record


def advance(root, stage):
    """May work move past this stage? Outputs, drift, human gate."""
    root = _root(root)
    d = route(root, stage)["stage"]
    outputs, sections = _stage_outputs(root, d)
    blockers = []
    newest_out = None
    for rel in outputs:
        full = _inside(root, rel)
        if not os.path.isfile(full) or os.path.getsize(full) == 0:
            blockers.append(f"output missing/empty: {rel}")
        else:
            newest_out = max(newest_out or 0, os.path.getmtime(full))
    # Drift: an input newer than the output means the output is stale.
    for ref in _paths_in(sections.get("Inputs", "")):
        rel = os.path.normpath(os.path.join(d, ref)) \
            if ref.startswith("..") else ref
        full = _inside(root, rel)
        targets = ([os.path.join(full, f) for f in os.listdir(full)]
                   if os.path.isdir(full) else [full])
        for t in targets:
            if newest_out and os.path.isfile(t) \
                    and os.path.getmtime(t) > newest_out + 1:
                blockers.append(
                    f"stale: input {os.path.relpath(t, root)} changed "
                    "after output was written")
    if "human" in sections.get("Gate", "").lower():
        rec_path = _inside(root, f"{d}/output/.gate-approval.json")
        if not os.path.isfile(rec_path):
            blockers.append("human gate: no approval record "
                            "(run approve --by NAME)")
        else:
            rec = json.loads(_read(rec_path))
            for rel, digest in rec.get("output_hashes", {}).items():
                full = _inside(root, rel)
                if not os.path.isfile(full) or _sha(full) != digest:
                    blockers.append(
                        f"human gate: output changed since approval: {rel}")
    return {"stage": d, "can_advance": not blockers,
            "blockers": blockers}


# ------------------------------------------------------------------ html

def render_html(title, report):
    rows = ""
    if "files" in report:
        rows = "".join(
            f"<tr><td>{html.escape(f['path'])}</td>"
            f"<td>{html.escape(f['role'])}</td>"
            f"<td>{html.escape(f['proposed'] or '—')}</td></tr>"
            for f in report["files"])
        body = (f"<p>{html.escape(json.dumps(report['counts']))}</p>"
                f"<table><tr><th>File</th><th>Role</th>"
                f"<th>Proposed</th></tr>{rows}</table>")
    else:
        items = "".join(f"<li>{html.escape(p)}</li>"
                        for p in report.get("problems", []))
        warns = "".join(f"<li>{html.escape(w)}</li>"
                        for w in report.get("warnings", []))
        body = (f"<p>Stages: {html.escape(', '.join(report.get('stages', [])))}"
                f" · Walk test: {'PASS' if report.get('ok') else 'FAIL'}</p>"
                f"<h2>Problems</h2><ul>{items or '<li>none</li>'}</ul>"
                f"<h2>Warnings</h2><ul>{warns or '<li>none</li>'}</ul>")
    return ("<!doctype html><meta charset=utf-8>"
            f"<title>{html.escape(title)}</title>"
            "<style>body{font-family:system-ui;background:#10231a;"
            "color:#f3ead2;padding:24px}table{border-collapse:collapse}"
            "td,th{border:1px solid #c9a227;padding:6px 10px}"
            "h1{color:#c9a227}</style>"
            f"<h1>{html.escape(title)}</h1>{body}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="stagefolders")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build"); b.add_argument("root")
    b.add_argument("--name", required=True)
    b.add_argument("--stages", default="intake,draft,review")
    b.add_argument("--form", default="pipeline", choices=FORMS)
    b.add_argument("--human-gates", default="")
    a = sub.add_parser("audit"); a.add_argument("root")
    a.add_argument("--json", action="store_true")
    a.add_argument("--html")
    ap_ = sub.add_parser("apply"); ap_.add_argument("root")
    ap_.add_argument("--map", required=True)
    ap_.add_argument("--approved-by", required=True)
    v = sub.add_parser("validate"); v.add_argument("root")
    v.add_argument("--json", action="store_true"); v.add_argument("--html")
    r = sub.add_parser("route"); r.add_argument("root")
    r.add_argument("stage"); r.add_argument("--budget", type=int,
                                           default=DEFAULT_BUDGET)
    g = sub.add_parser("approve"); g.add_argument("root")
    g.add_argument("stage"); g.add_argument("--by", required=True)
    adv = sub.add_parser("advance"); adv.add_argument("root")
    adv.add_argument("stage")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "build":
            gates = {s.strip(): "human" for s in
                     args.human_gates.split(",") if s.strip()}
            out = build(args.root, args.name,
                        args.stages.split(","), args.form, gates)
        elif args.cmd == "audit":
            out = audit(args.root)
            if args.html:
                open(args.html, "w", encoding="utf-8").write(
                    render_html("Restructure audit", out))
        elif args.cmd == "apply":
            out = apply_map(args.root,
                            json.loads(_read(args.map)),
                            args.approved_by)
        elif args.cmd == "validate":
            out = validate(args.root)
            if args.html:
                open(args.html, "w", encoding="utf-8").write(
                    render_html("Walk test", out))
        elif args.cmd == "route":
            out = route(args.root, args.stage, args.budget)
        elif args.cmd == "approve":
            out = approve(args.root, args.stage, args.by)
        else:
            out = advance(args.root, args.stage)
    except StageError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2))
    if args.cmd == "validate" and not out["ok"]:
        return 1
    if args.cmd == "advance" and not out["can_advance"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
