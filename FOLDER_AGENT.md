# Folder-as-agent

Plain files an agent picks up cold: `AGENTS.md` with a marker-delimited
injection block (purpose, rules, navigation map), `MAP.md`, `CONTEXT.md`,
and shelf folders (`inbox/ work/ notes/ archive/` by default), each with
its own `CONTEXT.md`. Code: `kevoroom/folder_agent.py`.

What actually works (tested in `tests/test_folder_allowlist_prompts.py`):
- Template generation, preview or written to disk; refuses to overwrite
  existing files or write through a symlinked root.
- Injection into an existing `AGENTS.md` is idempotent: re-injecting
  replaces the block, keeps the rest, never duplicates markers.
- Lint validates a real folder and returns a receipt: missing
  `AGENTS.md`, missing injection block, broken relative markdown links,
  links escaping the folder, and secret-shaped strings (file + line,
  value never shown) are errors; missing `MAP.md` and skipped
  symlinks/binary/oversize files are named warnings/counts.

Honest limits (manual/planner parts):
- The path must be on the computer running the room; the UI cannot reach
  a phone or another machine's folder. Nothing in the folder is executed.
- Lint checks structure and secrets, not whether the prose is good.
- Existing classifier `folder_shapes.py` still answers "which shape is
  this tree"; this module creates and validates folder agents.
