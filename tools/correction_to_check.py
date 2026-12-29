#!/usr/bin/env python3
"""Correction -> check: banned patterns from real corrections.

Reads tools/c2c_bans.json (id/pattern/why/replacement/source per ban),
scans shipped code, and fails naming the rule and its replacement.
C2C-004 is structural: a newly added kevoroom/*.py module must be
referenced from another file or allowlisted with a reason.
Stdlib only. Escape: same line `c2c-allow: <ID> <reason >=10 chars>`,
reviewer sign-off required in the PR; a bare escape fails.
"""
import argparse
import fnmatch
import json
import re
import sys
from pathlib import Path

SELF = {"tools/correction_to_check.py", "tools/c2c_bans.json",
        "tests/test_correction_to_check.py"}
ESCAPE = re.compile(r"c2c-allow:\s*([A-Z0-9,\- ]+?)\s{2,}(\S.{9,})$|"
                    r"c2c-allow:\s*([A-Z0-9,\-]+)\s+(\S.{9,})$")


def escaped(line, rule_id):
    m = ESCAPE.search(line)
    if not m:
        return False
    ids = (m.group(1) or m.group(3)).replace(" ", "").split(",")
    return rule_id in ids


def scan(root, bans, added):
    root = Path(root)
    problems = []
    for ban in bans:
        if not ban.get("pattern"):
            continue
        rx = re.compile(ban["pattern"])
        for scope in ban["scope"]:
            for path in sorted(root.glob(scope)):
                rel = path.relative_to(root).as_posix()
                if rel in SELF or not path.is_file():
                    continue
                for n, line in enumerate(
                        path.read_text(encoding="utf-8",
                                       errors="replace").splitlines(), 1):
                    if rx.search(line) and not escaped(line, ban["id"]):
                        problems.append((ban, rel, n, line.strip()))
    # C2C-004: newly added package modules must be reachable.
    ban4 = next((b for b in bans if b["id"] == "C2C-004"), None)
    if ban4 is not None:
        allow = {a["module"] for a in
                 json.loads((root / "tools/c2c_bans.json")
                            .read_text(encoding="utf-8"))
                 .get("unreachable_allowlist", [])}
        corpus = {}
        for scope in ("kevoroom/**/*.py", "tests/**/*.py",
                      "tools/**/*.py", "guard/**/*.py"):
            for path in root.glob(scope):
                rel = path.relative_to(root).as_posix()
                corpus[rel] = path.read_text(encoding="utf-8",
                                             errors="replace")
        for rel in added:
            if not fnmatch.fnmatch(rel, "kevoroom/*.py"):
                continue
            stem = Path(rel).stem
            if stem in ("__init__", "__main__") or stem in allow:
                continue
            ref = re.compile(r"\b" + re.escape(stem) + r"\b")
            if not any(ref.search(text) for other, text in corpus.items()
                       if other != rel):
                problems.append((ban4, rel, 0,
                                 "new module referenced nowhere else"))
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--added", nargs="*", default=[],
                    help="added file paths (C2C-004), repo-relative")
    args = ap.parse_args(argv)
    root = Path(args.root)
    bans = json.loads((root / "tools/c2c_bans.json")
                      .read_text(encoding="utf-8"))["bans"]
    problems = scan(root, bans, args.added)
    for ban, rel, n, line in problems:
        print(f"FAIL {ban['id']} {ban['name']} {rel}:{n}: {line}")
        print(f"  why: {ban['why']}")
        print(f"  use instead: {ban['replacement']}")
        print(f"  source: {ban['source']}")
    if problems:
        print(f"correction-to-check: {len(problems)} violation(s)")
        return 1
    print(f"correction-to-check: OK ({len(bans)} bans, "
          f"{len(args.added)} added file(s) checked for reachability)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
