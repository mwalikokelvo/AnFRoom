# Stage folders — folder structure as agent architecture

Studied Dec 28, 2026 (video + primary repo, MIT; patterns only, no
code/text/look copied, everything below original). The idea: numbered
stage folders carry sequencing, small routing files carry context
scoping, plain files carry state — one agent reading the right files
at the right moment instead of orchestration code. Our existing
`folder_shapes.py` classifies a tree; this adds the doing half.

## What exists (`kevoroom/stagefolders.py`, stdlib only)

- **Build mode** — `build <root> --name X --stages intake,draft,review
  [--form pipeline|record_library|knowledge_bundle|context_map|umbrella]
  [--human-gates review]`. Scaffolds `AGENTS.md` (routing table),
  root `CONTEXT.md`, numbered stages each with a contract and
  `output/` handoff, `_shared/` (factory: stable rules),
  `_templates/`, `_tools/`, `_archive/`. Refuses non-empty targets,
  duplicate/traversal stage names, overwrites.
- **Stage contracts** — every stage `CONTEXT.md`: Inputs split
  Working (this run) vs Reference (every run) as exact paths,
  Process, Outputs, Check, Gate (auto|human).
- **Restructure mode** — `audit <root>` classifies every file
  catalog / contract / factory / product / dead / keep-out and
  proposes a migration map; it moves nothing. `apply --map … 
  --approved-by NAME` performs only approved moves, never deletes
  (dead → `_archive/`), refuses secrets, symlinks, escapes,
  collisions, and writes a migration manifest. Excel/PowerPoint/
  docs land in `01_intake/input/`; loose root markdown in `_shared/`.
- **Validator (walk test)** — `validate <root>`: routing files exist
  and stay small, stage numbering contiguous, every contract section
  present, declared inputs exist (prior-stage output excepted),
  unrouted in-stage files flagged as drift.
- **Context router** — `route <root> <stage>`: minimal pack
  (L0 entry, L1 root, L2 contract, L3 reference, L4 working) with a
  token estimate and budget flag. Nothing else is loaded.
- **Gates + drift** — `advance <root> <stage>` blocks on
  missing/empty outputs, inputs newer than outputs (stale), and
  human gates without an approval record. `approve --by NAME` pins
  approval to output SHA-256 hashes; changing an output after
  approval re-blocks. This is the folder-level twin of Factory
  review rounds (`FACTORY.md`): Factory gates jobs in the room,
  stage folders gate work on disk; both refuse stale evidence.

## Honest limits

- Token counts are a chars/4 estimate, not a tokenizer.
- Restructure classification is heuristic (extension/location/hash);
  the human approves the map before anything moves — by design.
- Device/installed-app behaviour UNVERIFIED; this is a CLI/core
  slice proven by tests and a local end-to-end run.
