#!/usr/bin/env python3
"""Correction -> check: release notes stay short and plain.

A release body is for the person downloading, not a wall of detail:
Download first (per platform, install over the existing copy), at most
8 bullets, limits in at most 2 lines, full detail in a linked
FULL-CHANGELOG asset, signed AnF. Bodies over 2500 characters or
carrying verifier jargon fail, naming the replacement to use instead.
Stdlib only. Usage: release_notes_check.py NOTES.md [MORE.md ...]
"""
import re
import sys
from pathlib import Path

MAX_CHARS = 2500
MAX_BULLETS = 8
MAX_LIMIT_LINES = 2

# Banned jargon -> plain replacement to write instead.
JARGON = {
    r"\bverifier\b": "check",
    r"\bsmoke test\b": "basic start-up check",
    r"\bcontents proof\b": "file check",
    r"\bad-hoc signed\b": "signed for testing",
    r"\bnotarized\b": "approved by Apple",
    r"\bACP\b": "agent connection",
    r"\bscaffold\b": "starter folders",
    r"\bregistry\b": "list",
    r"\bCI\b": "automated tests",
    r"\bSHA-256 verification\b": "file check against SHA256SUMS.txt",
}


def check(text):
    problems = []
    if len(text) > MAX_CHARS:
        problems.append(
            f"body is {len(text)} chars, over {MAX_CHARS}: move detail "
            "into a FULL-CHANGELOG asset and link it instead")
    bullets = [ln for ln in text.splitlines() if ln.startswith("- ")]
    if len(bullets) > MAX_BULLETS:
        problems.append(
            f"{len(bullets)} bullets, over {MAX_BULLETS}: keep the top "
            "changes here, put the rest in the FULL-CHANGELOG asset")
    download = text.find("## Download")
    whats_new = text.find("## What's new")
    if download < 0 or (0 <= whats_new < download):
        problems.append(
            "Download section must come first, before What's new, "
            "with per-platform install-over-existing steps")
    if "FULL-CHANGELOG" not in text:
        problems.append(
            "link the FULL-CHANGELOG asset so full detail stays one "
            "click away instead of in the body")
    limits = re.search(r"## Limits\n(.*?)(?:\n## |\n— |\Z)", text, re.S)
    if not limits:
        problems.append("add a Limits section (2 lines at most), "
                        "naming what is UNVERIFIED")
    else:
        lines = [ln for ln in limits.group(1).splitlines() if ln.strip()]
        if len(lines) > MAX_LIMIT_LINES:
            problems.append(
                f"Limits is {len(lines)} lines, over {MAX_LIMIT_LINES}: "
                "state the limits plainly, detail goes in the changelog")
    if not text.rstrip().endswith("— AnF"):
        problems.append("sign the notes with the AnF signature line")
    for pattern, replacement in JARGON.items():
        m = re.search(pattern, text, re.I)
        if m:
            problems.append(
                f"jargon {m.group(0)!r}: write {replacement!r} instead")
    return problems


def main(argv=None):
    paths = argv if argv is not None else sys.argv[1:]
    if not paths:
        print("usage: release_notes_check.py NOTES.md [MORE.md ...]")
        return 2
    failed = 0
    for path in paths:
        problems = check(Path(path).read_text(encoding="utf-8"))
        for problem in problems:
            print(f"FAIL {path}: {problem}")
            failed += 1
    if failed:
        print(f"release-notes-check: {failed} violation(s)")
        return 1
    print(f"release-notes-check: OK ({len(paths)} file(s), "
          f"max {MAX_CHARS} chars, max {MAX_BULLETS} bullets)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
