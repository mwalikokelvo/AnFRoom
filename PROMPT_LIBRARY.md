# Prompt/recipe library with swap-ins

Reusable prompts whose variable parts are swap-ins: `{{topic}}`
required, `{{tone:plain}}` with a default. Owner creates/edits/deletes;
any active member lists, reads, fills, exports. Code:
`kevoroom/prompt_library.py`; UI highlights swap-ins with `<mark>` and
renders one input per swap-in.

What actually works (tested): CRUD with slug/secret/malformed-swap-in
validation at write time; fill substitutes for real and errors loudly on
missing required swap-ins, unknown values, or secret-shaped values,
with a receipt naming input-filled vs default-filled; JSON export
round-trips through import (existing slugs skipped, never overwritten);
markdown export for copy/paste; two generic starter prompts on demand.
Distinct from the marketplace (signed installable units) and automation
recipes (trigger/action pairs): this is fill-and-copy text.

Honest limits: the library stores and fills text only — it sends
nothing anywhere. Clipboard copy happens in the browser; if blocked,
the filled text stays visible/selected for manual copy.
