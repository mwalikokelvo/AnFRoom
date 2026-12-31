"""Folder-as-agent: plain files an agent can pick up cold, plus a real lint.

A folder agent is just files: ``AGENTS.md`` carries an injected,
marker-delimited block (purpose, rules, navigation map) that any agent
reads first; ``MAP.md`` is the navigation map; each shelf folder has a
``CONTEXT.md`` saying what belongs there. This module actually does the
work: it generates that template (preview or written to disk, never
overwriting), injects/refreshes the AGENTS.md block idempotently, and
lints an existing folder — missing AGENTS.md, missing injection block,
broken relative markdown links, and secret-shaped strings are real
findings with file/line receipts. Secret values are never echoed.

Honest limits: lint reads text files up to a size cap and skips binary /
oversize / symlinked files (counted in the receipt, never silently
passed). It does not run anything in the folder and does not judge
whether the prose is good — that stays a human/agent read.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

from .core import SECRET_RE

BEGIN = "<!-- folder-agent:begin -->"
END = "<!-- folder-agent:end -->"
DEFAULT_SHELVES = ("inbox", "work", "notes", "archive")
_MAX_FILE_BYTES = 256 * 1024
_MAX_FILES = 2000
_TEXT_EXT = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".py",
             ".js", ".ts", ".html", ".css", ".sh", ".cfg", ".ini", ""}
_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,79}$")
_SHELF_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")


def _clean_name(name):
    if not isinstance(name, str) or not _NAME_RE.match(name.strip()):
        raise ValueError("name must be 1-80 chars: letters, digits, space, _ . -")
    if ".." in name:
        raise ValueError("name must not contain '..'")
    return name.strip()


def _clean_shelves(shelves):
    shelves = list(DEFAULT_SHELVES if shelves is None else shelves)
    if not shelves or len(shelves) > 12:
        raise ValueError("shelves must be 1-12 folder names")
    out = []
    for shelf in shelves:
        if not isinstance(shelf, str) or not _SHELF_RE.match(shelf):
            raise ValueError(f"bad shelf name {shelf!r}: lowercase slug only")
        if shelf not in out:
            out.append(shelf)
    return out


def agents_block(name, purpose, shelves):
    """The injected AGENTS.md block: purpose, rules, navigation map."""
    rows = "\n".join(
        f"- [{s}/]({s}/CONTEXT.md) — shelf; read its CONTEXT.md first."
        for s in shelves)
    return f"""{BEGIN}
# Folder agent: {name}

Purpose: {purpose}

Read this first, every session. This folder is the agent: plain files,
no hidden state. If it is not written here or in the map, it does not
exist for the next agent.

## Rules
- Start at [MAP.md](MAP.md); follow the navigation map, do not guess paths.
- Write work into the shelf it belongs to; update that shelf's CONTEXT.md
  when its contents change meaning.
- Never store secrets, tokens, or passwords in this folder.
- Leave a receipt: what changed, where, and how it was checked.

## Navigation map
- [MAP.md](MAP.md) — where everything lives.
- [CONTEXT.md](CONTEXT.md) — current state and open threads.
{rows}
{END}
"""


def _clean_purpose(name, purpose):
    purpose = (purpose or "Describe the one job of this folder.").strip()
    if len(purpose) > 500 or "\n" in purpose:
        raise ValueError("purpose must be one line, max 500 chars")
    if SECRET_RE.search(purpose) or SECRET_RE.search(name):
        raise ValueError("secret-like string blocked; never put secrets in a folder agent")
    return purpose


def template_files(name, purpose="", shelves=None):
    """Return {relative_path: content} for a new folder agent. Pure."""
    name = _clean_name(name)
    purpose = _clean_purpose(name, purpose)
    shelves = _clean_shelves(shelves)
    map_rows = "\n".join(
        f"| [{s}/]({s}/CONTEXT.md) | shelf |" for s in shelves)
    files = {
        "AGENTS.md": agents_block(name, purpose, shelves),
        "MAP.md": f"""# Map — {name}

| Path | What it is |
|---|---|
| [AGENTS.md](AGENTS.md) | injected instructions; read first |
| [CONTEXT.md](CONTEXT.md) | current state and open threads |
{map_rows}
""",
        "CONTEXT.md": f"""# Context — {name}

Purpose: {purpose}

## Current state
- Created from the folder-agent template; nothing done yet.

## Open threads
- (none)
""",
        "README.md": f"""# {name}

{purpose}

This is a folder agent: plain files an agent picks up cold.
Start at [AGENTS.md](AGENTS.md), then [MAP.md](MAP.md).
""",
    }
    for shelf in shelves:
        files[f"{shelf}/CONTEXT.md"] = f"""# {shelf}/

What belongs here: describe it in one line, then keep this file true.

Back to [MAP.md](../MAP.md).
"""
    return files


def inject_agents(existing_text, name, purpose="", shelves=None):
    """Insert or replace the marker block in AGENTS.md text. Idempotent."""
    if not isinstance(existing_text, str):
        raise ValueError("existing_text must be a string")
    name = _clean_name(name)
    block = agents_block(name, _clean_purpose(name, purpose),
                         _clean_shelves(shelves))
    start, end = existing_text.find(BEGIN), existing_text.find(END)
    if start != -1 and end != -1 and end > start:
        tail = existing_text[end + len(END):]
        return existing_text[:start] + block.rstrip("\n") + tail
    if start != -1 or end != -1:
        raise ValueError("AGENTS.md has a half-open folder-agent block; fix markers first")
    sep = "" if not existing_text or existing_text.endswith("\n\n") else "\n"
    return existing_text + sep + block


def write_template(root, name, purpose="", shelves=None):
    """Write the template under root. Refuses overwrite and symlink roots."""
    if not isinstance(root, str) or not root.strip():
        raise ValueError("root path required")
    root = os.path.abspath(os.path.expanduser(root))
    if os.path.islink(root):
        raise ValueError("refusing to write through a symlinked root")
    files = template_files(name, purpose, shelves)
    existing = [rel for rel in files if os.path.exists(os.path.join(root, rel))]
    if existing:
        raise ValueError(f"refusing to overwrite existing files: {', '.join(sorted(existing))}")
    # A pre-existing symlinked shelf dir would redirect writes outside
    # root even though root itself is not a symlink.
    for rel in files:
        parent = os.path.dirname(os.path.join(root, rel))
        while parent != root and parent.startswith(root):
            if os.path.islink(parent):
                raise ValueError("refusing to write through a symlinked shelf folder")
            parent = os.path.dirname(parent)
    written = []
    for rel, content in sorted(files.items()):
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "x", encoding="utf-8") as fh:
            fh.write(content)
        written.append(rel)
    receipt = lint_folder(root)
    return {"root": root, "written": written, "lint": receipt,
            "ok": receipt["ok"]}


def _iter_files(root):
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in (".git", "__pycache__", "node_modules"))
        for fname in sorted(filenames):
            count += 1
            if count > _MAX_FILES:
                return
            yield os.path.relpath(os.path.join(dirpath, fname), root)


def lint_folder(root):
    """Validate a folder agent. Returns a receipt; never echoes secrets."""
    if not isinstance(root, str) or not root.strip():
        raise ValueError("root path required")
    root = os.path.abspath(os.path.expanduser(root))
    errors, warnings = [], []
    checks = {"files_seen": 0, "text_scanned": 0, "skipped_binary_or_big": 0,
              "skipped_symlink": 0, "links_checked": 0, "broken_links": 0,
              "secret_hits": 0}
    if not os.path.isdir(root):
        return {"root": root, "ok": False,
                "errors": [{"kind": "missing_folder", "path": ".",
                            "detail": "folder does not exist"}],
                "warnings": [], "checks": checks}
    agents_path = os.path.join(root, "AGENTS.md")
    if not os.path.isfile(agents_path):
        errors.append({"kind": "missing_agents_md", "path": "AGENTS.md",
                       "detail": "no AGENTS.md; an agent cannot pick this folder up cold"})
    if not os.path.isfile(os.path.join(root, "MAP.md")):
        warnings.append({"kind": "missing_map", "path": "MAP.md",
                         "detail": "no navigation map"})
    for rel in _iter_files(root):
        checks["files_seen"] += 1
        path = os.path.join(root, rel)
        if os.path.islink(path):
            checks["skipped_symlink"] += 1
            warnings.append({"kind": "symlink_skipped", "path": rel,
                             "detail": "symlink not followed or scanned"})
            continue
        ext = os.path.splitext(rel)[1].lower()
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        if ext not in _TEXT_EXT or size > _MAX_FILE_BYTES:
            checks["skipped_binary_or_big"] += 1
            continue
        try:
            with open(path, encoding="utf-8", errors="strict") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError):
            checks["skipped_binary_or_big"] += 1
            continue
        checks["text_scanned"] += 1
        for lineno, line in enumerate(text.splitlines(), 1):
            if SECRET_RE.search(line):
                checks["secret_hits"] += 1
                errors.append({"kind": "secret_like", "path": rel,
                               "line": lineno,
                               "detail": "secret-shaped string (value not shown); remove and rotate it"})
        if rel == "AGENTS.md":
            if BEGIN not in text or END not in text:
                errors.append({"kind": "missing_injection_block", "path": rel,
                               "detail": "AGENTS.md has no folder-agent block; inject one"})
            elif "MAP.md" not in text:
                warnings.append({"kind": "block_without_map", "path": rel,
                                 "detail": "injected block does not point at MAP.md"})
        if ext == ".md":
            for target in _LINK_RE.findall(text):
                if target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                checks["links_checked"] += 1
                clean = target.split("#", 1)[0]
                if not clean:
                    continue
                dest = os.path.normpath(os.path.join(os.path.dirname(path), clean))
                if os.path.commonpath([root, dest]) != root:
                    checks["broken_links"] += 1
                    errors.append({"kind": "link_escapes_folder", "path": rel,
                                   "detail": f"link {target!r} points outside the folder"})
                elif not os.path.exists(dest):
                    checks["broken_links"] += 1
                    errors.append({"kind": "broken_link", "path": rel,
                                   "detail": f"link {target!r} does not exist"})
    if checks["files_seen"] >= _MAX_FILES:
        warnings.append({"kind": "scan_capped", "path": ".",
                         "detail": f"scan stopped at {_MAX_FILES} files; rest unchecked"})
    return {"root": root, "ok": not errors, "errors": errors,
            "warnings": warnings, "checks": checks}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="kevoroom.folder_agent")
    sub = parser.add_subparsers(dest="cmd", required=True)
    lint = sub.add_parser("lint"); lint.add_argument("root")
    new = sub.add_parser("new"); new.add_argument("root")
    new.add_argument("--name", required=True); new.add_argument("--purpose", default="")
    args = parser.parse_args(argv)
    if args.cmd == "lint":
        receipt = lint_folder(args.root)
    else:
        receipt = write_template(args.root, args.name, args.purpose)
    print(json.dumps(receipt, indent=2))
    return 0 if receipt.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
