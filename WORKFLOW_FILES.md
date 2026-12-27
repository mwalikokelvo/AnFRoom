# Workflow as connected files

Start a job as a workflow, not an agent to steer. The route is plain
files any person or model can open cold:

```
AGENTS.md —routes→ 01_intake/CONTEXT.md
01_intake/CONTEXT.md —reads→ 01_intake/request.md
01_intake/CONTEXT.md —reads→ 01_intake/required-information.md
01_intake —writes→ 01_intake/gaps.md
01_intake/gaps.md —routes→ 02_work/CONTEXT.md
02_work —writes→ 02_work/output/result.md
owner —reviews→ 03_review/output/verdict.md
```

## The journey (room UI: "Start a job as connected files")

1. **Reframe.** If the job is named for an agent/bot/assistant, the
   intake says so and proposes the workflow name (verb + outcome).
   Framing check only — no statistic is claimed about your job.
2. **Gap-check before work.** Required information vs what was
   actually provided, deterministically. Missing or filler values
   ("tbd", "later") write `gaps.md` as BLOCKED; stages refuse to run
   and the linked task stays intake-only (`Proposed`, unclaimable
   without its prompt gate — never faked). Fill the gaps in the UI;
   the check re-runs. Inputs freeze once a stage has run.
3. **Stages in order.** Numbered folders, one job each, each contract
   names Reads (working files), Uses (stable reference), the one
   Writes file (an edit surface: change it before the next stage),
   and a Check that can fail without asking a model's opinion
   (`nonempty` or `contains: <text>`). Kind per stage: `script` for
   mechanical work, `model` only where judgement is needed, `human`
   for the owner review gate (owner only, approval required).
4. **Cold-start walk.** `walk` audits the folder from files alone:
   contracts present, gaps state, stage states, resume point. An
   output edited after its check is reported `edited`, never hidden.
5. **Share the folder.** Export/import as zip (traversal and symlink
   entries refused); the same folder runs under any model or person.

## Honest limits

Route, gap-check, stage order and exit checks are deterministic code.
A model stage's output is not — the folder narrows variance, it does
not remove it. Sequential, human-reviewed, repeatable jobs fit;
tight-loop multi-agent collaboration, high concurrency and complex
automated branching do not (that is what frameworks/queues are for).

## API / CLI

Room tools: `workflow_reframe`, `workflow_start`, `workflow_list`,
`workflow_get`, `workflow_fill`, `workflow_advance`. Folders live
under `KEVOROOM_WORKFLOWS_DIR` (default `./workflows`).

```
python -m kevoroom.workflow_files walk <folder>
python -m kevoroom.workflow_files advance <folder> <stage> --output "..."
python -m kevoroom.workflow_files export <folder> <out.zip>
python -m kevoroom.workflow_files import <base> <slug> <in.zip>
```
