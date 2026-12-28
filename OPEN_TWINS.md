# Open twins study + adopted slices (Dec 27, 2026)

Video claim checked against primary sources (GitHub API, licence
files, vendor docs), checked Dec 27, 2026. Patterns only; no code or
look copied, nothing installed, no spending.

## Claim check

- "275k stars": six repos total **283,390 stars** on Dec 27, 2026
  (Twenty 62,842; Bigcapital 4,354; Plane 64,747; Activepieces
  26,340; Handy 44,101; AppFlowy 81,006). Claim was close, now low.
- "FREE": only Handy is wholly free (MIT, no paid tier). The other
  five are open-core: AGPL/dual licences with enterprise carve-outs,
  seat/feature caps, or closed-source servers (AppFlowy's current
  server; Plane Commercial). Free self-host exists for all, with
  limits named per twin below.
- Docker caveat is real: Twenty, Bigcapital (~9 services), Plane
  (13 services), Activepieces (4 containers), AppFlowy (~14
  services) self-host via Docker Compose; Handy is a desktop app,
  no Docker. None is "just install it" except Handy.

## Per twin

| Twin | Licence truth | Self-host limit | Adopted here |
|---|---|---|---|
| HubSpot → Twenty | AGPL-3.0 + app exception + MIT packages + Enterprise carve-out; row permissions/SSO/audit paid $19/user/mo | Docker, ≥2 GB RAM, no seat cap stated free | CRM-lite: contacts, pipeline stages, weighted totals |
| QuickBooks → Bigcapital | AGPL-3.0 core + EE dirs separate agreement | Docker ~9 services; cloud free capped 15 invoices/bills | Ledger-lite: balanced double-entry cents, trial balance |
| Jira → Plane | AGPL-3.0 Community; Commercial closed-source | Commercial Docker free 12 seats/workspace; Community feature-capped | Project board: issues, states, cycles, counts |
| Zapier → Activepieces | MIT core + Enterprise `ee/` carve-out | Community unlimited flows/users/runs; Docker 4 containers | Local flows: allowlist actions only, run receipts |
| Wispr → Handy | MIT (brand assets excluded), no paid tier | Desktop only, local models 31 MB–1.6 GB, first-run download | Dictation desk: cleanup + named-target record; recognition is device's, labelled |
| Notion → AppFlowy | AGPL-3.0 client; current server closed-source commercial | Docker ~14 services; free 1 seat + 3 guests, web-only | Notes blocks + database views filter/sort/group |

## Functioning vs manual (panel labels API-only slices)

Panel functions: add contact/issue/note, dictation cleanup, counts. API functions: pipeline math, balanced-entry refusal, board counts,
flow execution with receipts (allowlist only — never send, spend,
post externally, or run code), transcript cleanup, block database
views. Manual, labelled: ledger is records only, not tax software;
speech recognition is the device's or pasted text; pasting dictation
into another app's field stays manual. Device UNVERIFIED.

Full research: workspace `open-twins-dec27/research-*.md` (three
files, primary sources with URLs and checked dates).
