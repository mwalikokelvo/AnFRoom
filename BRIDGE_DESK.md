# Bridge Desk — legacy app with no API

Paste a legacy schema (`CREATE TABLE`…) or an inspector evidence JSON in
the Bridge Desk panel: it previews the typed contract (read-only by
default, sensitive columns flagged and excluded, declared relations with
confidence + evidence) and exports a gated-write checklist (markdown
download, stamped NOT READY with missing items named until every item is
checked).

Honest scope: this desk is a preview/planner. It opens no database,
executes no SQL, and writes nothing. The functioning bridge — REST on
localhost, MCP over stdio, CLI, one core, read-only by default, writes
refused unless `--allow-writes` plus an approval token matching the
approval token file, with pre-write backup and hash-chained audit
receipt — is the bridge-builder tool (skill: `bridge-builder`).

Code: `kevoroom/bridge_desk.py` (pure, text-only parsing),
owner-gated core methods `bridge_preview` / `bridge_checklist` /
`bridge_export`, panel in `static/index.html` + `static/app.js`.
Tests: `tests/test_bridge_desk.py`. Device panel UNVERIFIED.
