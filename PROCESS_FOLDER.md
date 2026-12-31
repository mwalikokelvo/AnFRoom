# Process folders in the room

One shareable folder per process, instead of an agent per process.
Partners share a folder (or its `.zip`); anyone can point their AI at
it and it does the process — rules, why and judgment travel in plain
Markdown, no account, no tracker.

Format v1 (same across AnF, AnFBooks, AnFSpanish and the spine):
`AGENTS.md` (Outcome/Rules/Why/Judgment/Steps/Checks/Stop), `index.md`
catalog, `log.md` append-only, `raw/` immutable sources with sha256
manifest, `examples/` good/bad, `checks/` pass/fail.

## Commands

```bash
python -m kevoroom.process_folder init <dir> --name "Weekly review"
python -m kevoroom.process_folder lint <dir>
python -m kevoroom.process_folder packet <dir> --query "what the AI is about to do"
python -m kevoroom.process_folder pack <dir> <out.zip>
python -m kevoroom.process_folder verify <in.zip>
python -m kevoroom.process_folder index <dir>
```

`verify` is the room gate for a shared pack: zip-slip paths rejected,
hash manifest checked when present (app-made zips without one are
linted only and the receipt says so — no hash proof claimed), then
lint (missing sections, broken/escaping links, secret-shaped strings
with values withheld, bloat budget). Nothing inside a folder is ever
executed; checks are verified by the runner, not auto-run.

Honest scope: a folder does not run itself, and folders replace
per-process config — not tools, permissions, execution or evals.
Context files raise cost, so lint enforces a minimal high-signal
budget and `packet` is progressive (index-only level 0, budgeted
level 1 with receipt). Device behaviour UNVERIFIED.
