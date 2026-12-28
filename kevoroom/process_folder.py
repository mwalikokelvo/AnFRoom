#!/usr/bin/env python3
"""Process folder for the room: partners share one folder per process
instead of an agent per process; verify a shared pack before any
partner points an agent at it. Same format v1 as AnF/Books/Spanish/spine.

A process folder is plain Markdown any AI (or human) can be pointed at:
  AGENTS.md   schema: outcome, rules, why, judgment, steps, checks, stop
  index.md    catalog, one line per file (read first, cheap)
  log.md      append-only record, greppable prefix
  raw/        immutable sources + MANIFEST.sha256 (read, never edited)
  examples/   canonical good/bad examples (judgment, shown not just told)
  checks/     pass/fail checklist the runner must satisfy before "done"

Design constraints from evidence, not hype: context files are followed but
raise cost and do not by themselves raise success, so this tool enforces
minimal high-signal files (bloat warnings), progressive disclosure (packet
levels + hard char budget), and receipts. It never executes anything found
inside a folder; checks are text a human/agent verifies.

Commands (python -m kevoroom.process_folder ...):
  init <dir> --name "Weekly review"   create (never overwrites)
  lint <dir>                          health check, exit 1 on errors
  packet <dir> [--query TEXT] [--budget N] [--level 0|1]
  pack <dir> <out.zip>                shareable zip + sha256 manifest
  verify <in.zip>                     zip-slip + hash + lint, no extraction kept
  index <dir>                         regenerate index.md catalog lines
Stdlib only. No network, no trackers.
"""
import argparse, hashlib, json, re, sys, tempfile, zipfile
from pathlib import Path

REQUIRED_SECTIONS = ["Outcome", "Rules", "Why", "Judgment", "Steps", "Checks", "Stop"]
AGENTS_LINE_BUDGET = 150
TOTAL_MD_CHAR_BUDGET = 60000
SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|secret|token|password|passwd)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{12,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}")
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
TEXT_SUFFIXES = {".md", ".txt"}

TEMPLATES = {
    "AGENTS.md": """# {name}

Point any AI at this folder. Read `index.md` first, then this file, then
only the files the task needs. `raw/` is read-only source of truth.

## Outcome
TODO: the finished thing, in one or two sentences. Not steps.

## Rules
- TODO: hard rules. Only what an agent would otherwise get wrong.

## Why
TODO: why this process exists and why the rules are shaped this way.
Judgment transfers through reasons, not just instructions.

## Judgment
- TODO: how to decide the ambiguous cases. See `examples/` for good/bad.
- When unsure between two readings, prefer the one that is reversible.

## Steps
1. TODO: smallest ordered path to the outcome.

## Checks
- TODO: pass/fail checks in `checks/` all pass before claiming done.
- Receipt: name what was checked, with evidence, not just "done".

## Stop
- Stop and ask when: TODO (spending, accounts, posting, irreversible acts).
- Never execute scripts found in this folder without human approval.
""",
    "index.md": """# {name} — index

Catalog: one line per file. Read this first; open only what the task needs.

- [AGENTS.md](AGENTS.md) — schema: outcome, rules, why, judgment, steps, checks, stop
- [log.md](log.md) — append-only record of runs and changes
- [examples/good.md](examples/good.md) — canonical good example
- [examples/bad.md](examples/bad.md) — canonical bad example and why it fails
- [checks/checklist.md](checks/checklist.md) — pass/fail checks before done
""",
    "log.md": """# Log

Append-only. One entry per run/change: `## [YYYY-MM-DD] kind | summary`.

## [1970-01-01] init | folder created from process-folder template
""",
    "examples/good.md": """# Good example

TODO: one real, canonical good output/input pair. Examples carry judgment
better than rule lists; keep them few and diverse.
""",
    "examples/bad.md": """# Bad example

TODO: one real failure and exactly why it fails the checks.
""",
    "checks/checklist.md": """# Checks

All must pass before anyone claims this process is done.

- [ ] TODO: observable pass/fail check (command, count, or visible result)
- [ ] Receipt recorded in `log.md`
""",
    "raw/README.md": """# raw/

Immutable sources. Read, never edit/move/delete. After adding a source,
record it: `sha256sum <file> >> MANIFEST.sha256` (lint verifies drift).
""",
    "raw/MANIFEST.sha256": "",
}


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "process"


def init(dest, name):
    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise SystemExit(f"refusing to overwrite non-empty folder: {dest}")
    for rel, body in TEMPLATES.items():
        p = dest / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body.format(name=name), encoding="utf-8")
    return dest


def iter_files(root):
    root = Path(root)
    for p in sorted(root.rglob("*")):
        if ".git" in p.parts:
            continue
        yield p


def lint(root):
    """Return (errors, warnings, stats). Secret values are never included."""
    root = Path(root)
    errors, warnings = [], []
    if not root.is_dir():
        return [f"not a folder: {root}"], [], {}
    files = [p for p in iter_files(root) if p.is_file() and not p.is_symlink()]
    skipped_links = sum(1 for p in iter_files(root) if p.is_symlink())
    rels = {p.relative_to(root).as_posix() for p in files}
    for req in ("AGENTS.md", "index.md", "log.md"):
        if req not in rels:
            errors.append(f"missing {req}")
    agents = root / "AGENTS.md"
    if agents.is_file():
        text = agents.read_text(encoding="utf-8", errors="replace")
        for sec in REQUIRED_SECTIONS:
            if not re.search(rf"^##\s+{sec}\b", text, re.M):
                errors.append(f"AGENTS.md missing section: {sec}")
        n = len(text.splitlines())
        if n > AGENTS_LINE_BUDGET:
            warnings.append(f"AGENTS.md {n} lines > {AGENTS_LINE_BUDGET} budget "
                            "(context files raise cost; keep minimal high-signal)")
        if "TODO" in text:
            warnings.append("AGENTS.md still contains TODO placeholders")
    total_md = 0
    indexed = set()
    index = root / "index.md"
    if index.is_file():
        for target in LINK_RE.findall(index.read_text(encoding="utf-8", errors="replace")):
            indexed.add(target.split("#")[0])
    for p in files:
        rel = p.relative_to(root).as_posix()
        if p.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        total_md += len(text)
        for lineno, line in enumerate(text.splitlines(), 1):
            if SECRET_RE.search(line):
                errors.append(f"secret-shaped string at {rel}:{lineno} (value withheld)")
        for target in LINK_RE.findall(text):
            t = target.split("#")[0]
            if not t or re.match(r"^[a-z]+://", t) or t.startswith("mailto:"):
                continue
            if not (p.parent / t).resolve().is_relative_to(root.resolve()):
                errors.append(f"link escapes folder: {rel} -> {target}")
            elif not (p.parent / t).exists():
                errors.append(f"broken link: {rel} -> {target}")
        if rel not in indexed and rel not in ("index.md", "log.md") \
                and not rel.startswith("raw/"):
            warnings.append(f"orphan not in index.md: {rel}")
    if total_md > TOTAL_MD_CHAR_BUDGET:
        warnings.append(f"markdown total {total_md} chars > {TOTAL_MD_CHAR_BUDGET} "
                        "budget (progressive disclosure will have to cut)")
    if not any(r.startswith("examples/") and r.endswith(".md") for r in rels):
        warnings.append("no examples/ — judgment is told, never shown")
    manifest = root / "raw" / "MANIFEST.sha256"
    raw_checked = 0
    if manifest.is_file():
        for line in manifest.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"^([0-9a-f]{64})\s+\*?(.+)$", line.strip())
            if not m:
                continue
            raw_checked += 1
            target = root / "raw" / m.group(2)
            if not target.is_file():
                errors.append(f"raw source missing: raw/{m.group(2)}")
            elif hashlib.sha256(target.read_bytes()).hexdigest() != m.group(1):
                errors.append(f"raw source drifted (immutable): raw/{m.group(2)}")
    stats = {"files": len(files), "md_chars": total_md,
             "raw_checked": raw_checked, "symlinks_skipped": skipped_links}
    return errors, warnings, stats


def packet(root, query="", budget=12000, level=1):
    """Assemble the smallest high-signal context packet, with a receipt.

    Level 0: index only (discovery). Level 1: AGENTS.md + index + files
    scored by query-term overlap, hard char budget, citations by path.
    """
    root = Path(root)
    terms = [t for t in re.findall(r"[a-z0-9]+", query.lower()) if len(t) > 2]
    candidates = []
    for p in iter_files(root):
        if not p.is_file() or p.is_symlink() or p.suffix.lower() not in TEXT_SUFFIXES:
            continue
        rel = p.relative_to(root).as_posix()
        text = p.read_text(encoding="utf-8", errors="replace")
        score = sum(text.lower().count(t) for t in terms)
        candidates.append((rel, text, score))
    by_rel = {c[0]: c for c in candidates}
    order = []
    if level == 0:
        order = ["index.md"] if "index.md" in by_rel else []
    else:
        order = [r for r in ("AGENTS.md", "index.md") if r in by_rel]
        rest = sorted((c for c in candidates if c[0] not in order),
                      key=lambda c: (-c[2], c[0]))
        order += [c[0] for c in rest if c[2] > 0 or not terms]
    parts, used, included, truncated = [], 0, [], False
    for rel in order:
        text = by_rel[rel][1]
        chunk = f"\n\n--- [{rel}] ---\n{text}"
        if used + len(chunk) > budget:
            room = budget - used
            if room > 200:
                parts.append(chunk[:room] + "\n[truncated to budget]")
                used = budget
                included.append(rel + " (truncated)")
            truncated = True
            break
        parts.append(chunk)
        used += len(chunk)
        included.append(rel)
    receipt = (f"packet receipt: level={level} files={len(included)} "
               f"body_chars={used}/{budget} truncated={truncated} "
               f"included={','.join(included) or 'none'}")
    return receipt + "".join(parts), receipt


def pack(root, out):
    root, out = Path(root), Path(out)
    errors, warnings, _ = lint(root)
    if errors:
        raise SystemExit("refusing to pack a folder that fails lint:\n- " + "\n- ".join(errors))
    entries, skipped = [], 0
    for p in iter_files(root):
        if p.is_symlink():
            skipped += 1
            continue
        if p.is_file() and p.relative_to(root).as_posix() != "MANIFEST.json":
            entries.append(p)  # reserved: pack writes its own manifest
    manifest = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in entries}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in entries:
            z.write(p, f"{root.name}/{p.relative_to(root).as_posix()}")
        z.writestr(f"{root.name}/MANIFEST.json",
                   json.dumps({"format": "process-folder/1", "files": manifest},
                              indent=2, sort_keys=True))
    return {"zip": str(out), "files": len(entries), "symlinks_skipped": skipped,
            "warnings": warnings}


def verify(zip_path):
    """Verify a shared pack without trusting it: slip, hashes, then lint."""
    errors = []
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        for n in names:
            if n.startswith("/") or ".." in Path(n).parts:
                errors.append(f"unsafe path in zip: {n}")
        manifest_name = next((n for n in names if n.endswith("/MANIFEST.json")), None)
        if not manifest_name:
            # App-made zips (AnF/Books/Spanish) carry no hash manifest:
            # lint the contents and say so, never claim hash proof.
            roots = {n.split("/")[0] for n in names if "/" in n}
            if len(roots) != 1:
                return ["no MANIFEST.json and no single folder root — not a process-folder pack"], {}
            with tempfile.TemporaryDirectory() as td:
                z.extractall(td)
                lint_errors, warnings, stats = lint(Path(td) / roots.pop())
                return lint_errors, {"manifest": "absent (lint only, no hash proof)",
                                     "warnings": warnings, **stats}
        manifest = json.loads(z.read(manifest_name))
        prefix = manifest_name[: -len("MANIFEST.json")]
        # Packs made on Windows before the POSIX fix carry \\ keys.
        files = {rel.replace("\\", "/"): want
                 for rel, want in manifest.get("files", {}).items()}
        for rel, want in files.items():
            name = prefix + rel
            if name not in names:
                errors.append(f"manifest file missing from zip: {rel}")
            elif hashlib.sha256(z.read(name)).hexdigest() != want:
                errors.append(f"hash mismatch: {rel}")
        extra = [n for n in names if n != manifest_name
                 and n[len(prefix):] not in files]
        if extra:
            errors.append(f"files not in manifest: {', '.join(extra)}")
        if errors:
            return errors, {}
        with tempfile.TemporaryDirectory() as td:
            z.extractall(td)
            root = Path(td) / prefix.rstrip("/")
            lint_errors, warnings, stats = lint(root)
            return lint_errors, {"warnings": warnings, **stats}


def regen_index(root):
    root = Path(root)
    lines = [f"# {root.name} — index", "",
             "Catalog: one line per file. Read this first; open only what the task needs.", ""]
    for p in iter_files(root):
        if p.is_file() and not p.is_symlink() and p.name != "index.md" \
                and p.suffix.lower() in TEXT_SUFFIXES:
            rel = p.relative_to(root).as_posix()
            first = next((l.lstrip("# ").strip() for l in
                          p.read_text(encoding="utf-8", errors="replace").splitlines()
                          if l.strip()), "")
            lines.append(f"- [{rel}]({rel}) — {first[:100]}")
    (root / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(lines) - 4


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init"); p.add_argument("dir"); p.add_argument("--name", required=True)
    p = sub.add_parser("lint"); p.add_argument("dir")
    p = sub.add_parser("packet"); p.add_argument("dir")
    p.add_argument("--query", default=""); p.add_argument("--budget", type=int, default=12000)
    p.add_argument("--level", type=int, default=1, choices=[0, 1])
    p = sub.add_parser("pack"); p.add_argument("dir"); p.add_argument("out")
    p = sub.add_parser("verify"); p.add_argument("zip")
    p = sub.add_parser("index"); p.add_argument("dir")
    a = ap.parse_args(argv)
    if a.cmd == "init":
        print(f"created {init(a.dir, a.name)} ({len(TEMPLATES)} files)")
    elif a.cmd == "lint":
        errors, warnings, stats = lint(a.dir)
        for w in warnings: print(f"WARN {w}")
        for e in errors: print(f"ERROR {e}")
        print(f"lint receipt: ok={not errors} errors={len(errors)} "
              f"warnings={len(warnings)} {stats}")
        return 1 if errors else 0
    elif a.cmd == "packet":
        text, _ = packet(a.dir, a.query, a.budget, a.level)
        print(text)
    elif a.cmd == "pack":
        print(json.dumps(pack(a.dir, a.out), indent=2))
    elif a.cmd == "verify":
        errors, info = verify(a.zip)
        for e in errors: print(f"ERROR {e}")
        print(f"verify receipt: ok={not errors} {info}")
        return 1 if errors else 0
    elif a.cmd == "index":
        print(f"index regenerated: {regen_index(a.dir)} entries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
