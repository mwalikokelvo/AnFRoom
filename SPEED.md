# Speed — 25-fix audit (Dec 17, 2026, measured)

Private loopback room (127.0.0.1:8765, SQLite, stdlib) with a phone
PWA reaching it through a tunnel, so page weight is real and CDN/SSR
are not. Seeded bench: 30 agents, 20 rooms, 40k messages, 10k tasks,
3k decisions, 50k audit rows; best-of interleaved rounds on a loaded
shared VM, so treat ratios as the signal, not absolutes.

**8 OK · 11 violations · 6 N/A.** Backend violations fixed here;
frontend ones are named, not hidden (a bot/automation UI lane is in
flight in `app.js`, so this round deliberately stayed backend).

## Fixed

- **DB indexes (was: 4 indexes total, none for any list).** Every hot
  list was `SCAN` + temp b-tree. Added 9 core + 6 work indexes
  (messages room/created, tasks room/status/owner, members agent,
  decisions outcome/approver, devices, audit, conv messages, runs,
  notifications, participants, conversations, routines), additive on
  start. `list_messages(50)` 7.99 → 0.29 ms; digest 23.9 → 15.9 ms;
  plans now `SEARCH ... USING INDEX`.
  Trap caught by measuring: inbox mentions (`%substring%` LIKE)
  regressed 19 → 296 ms because the planner looped the new room index;
  that one query is pinned `NOT INDEXED` with the reason in code.
  Mentions still scan all messages — FTS is the real later fix.
- **N+1 presence.** 1–2 queries per agent, on every 15s dashboard
  poll → 3 queries total. Claim visibility (owner/self/member only)
  test-pinned. Residual: `work._summary` still does ~6 lookups per
  conversation (≤200), now all PK/index lookups; batching it is a
  bigger, riskier rewrite than its measured cost today.
- **Pagination.** Messages/dashboard/conversations were already capped
  (50–200). Inbox decisions + queued tasks were unbounded and
  unordered → oldest first, LIMIT 200. `list_tasks` gains opt-in
  `limit`/`offset`; the default stays the full list on purpose, so no
  partner silently loses claimable tasks to a page size. The inbox
  reports a per-section `truncated` flag (cap+1 fetch), so a capped
  inbox never looks complete. Activity enrichment read every run
  ever on every poll → runs only for conversations on the board
  (≤200 task rows). Residual, honestly: it still reads every
  unarchived conversation to build the task map, and every run of a
  board conversation, not just the latest per conversation.
- **Caching / browser cache / gzip.** Everything was `no-store`,
  uncompressed, re-read from disk per request, and the service worker
  is network-first — so every load re-sent the whole 132,043-byte
  shell. Shell files now: in-memory cache keyed by mtime/size, gzip
  (132,043 → 35,681 bytes), `no-cache` + ETag so unchanged loads are
  a 304 while shell security fixes still land immediately. API JSON
  stays `no-store` and uncompressed — tokens never ride a cache or a
  compression oracle.
- **Timeouts / connections.** Outbound calls already had timeouts
  (runner 30s, git 20s, gate 300s). The server itself had none and
  spoke HTTP/1.0 (fresh connection per asset and per poll) → HTTP/1.1
  keep-alive (all responses carry Content-Length) + 30s socket
  timeout. Rejects that never read the body (policy 403, chunked,
  bad/oversized Content-Length, 405) close the connection, so an
  unread body can never be parsed as the next keep-alive request.
  Residual: frontend `fetch` has no AbortController timeout.
- **Budget test** (`tests/test_speed.py`, inside the existing suite,
  no extra CI job): index/plan guards, shell ≤180k raw / ≤55k gzipped,
  gzip+ETag+304, API no-store, pagination, presence visibility.

## Violations left, named (frontend / payload lane)

- No skeleton (a "Loading…" status line), no optimistic UI.
- `load()` awaits dashboard, then recipes, optimizer, desk, pill and
  catalogue **sequentially** every 15s — these five can run in
  parallel; do it in the UI lane that owns `app.js` this week.
- `SELECT *` ×104. Mostly the row *is* the API payload, but dashboard
  task rows ship `prompt_gate` JSON the cards never render (up to
  4×50 rows per poll). Stripping it changes the API payload, so it
  needs a deliberate call, not a speed-round side effect.
- Mentions substring scan (above); `_summary` batching (above).

## OK already

Lazy/defer (deferred scripts, no page media) · debounce (no
per-keystroke network; local DOM filter, submit-driven Ask) · dedupe
(load guard, outbox idempotency keys, message nonce index) · unused
deps (stdlib; `cryptography` is client E2EE only) · third parties
(none; CSP `self`) · fonts (system stacks, zero webfonts) · job queue
(outbox + scheduler + routines) · cheap phone (35.7k gzipped shell,
lists capped — real-device feel UNVERIFIED).

## N/A, with reasons

WebP/AVIF (only PWA install icons; SVG in-page, PNG is what install
prompts want) · streaming AI (the room runs no inference) ·
virtualized lists (rendered lists capped at 50–100) · CDN (private
loopback; a CDN would be a leak, not a speed-up) · SSR (authenticated
PWA over a static shell) · code splitting (app.js is 17.9k gzipped;
splitting adds requests to save almost nothing).

UNVERIFIED: phone/tunnel feel, laptop install, dashboard end-to-end
timing under the user's real data (bench data is synthetic and far
larger than the live room).

## Deferred intake accounting (Dec 27, 2026)

`intake.js` (drag-and-drop file intake, incl. originals playback/
viewing) loads deferred on every cold start and is service-worker
cached, so it is real cold-load cost even though it sits outside
the budget shell. Measured at landing: 20,768 raw / 6,541 gzipped.
It now carries its own explicit budget in `tests/test_speed.py`
(24,000 raw / 8,000 gzipped, `DEFERRED` next to `SHELL`); the shell
budget itself (205,000 / 55,000) was not raised for it. Any future
deferred script joins that accounting instead of hiding outside
the shell.

`account-sync.js` (opt-in account sync crypto client, 29,152 raw /
~8,400 gzipped) is lazy, not deferred: `app.js` loads it only for a
signed-in device (auto-sync preserved) or when the user opens the
Account sync section, and it is not service-worker precached, so a
cold load without an account never pays for it. It carries its own
explicit budget in `tests/test_speed.py` (`LAZY`, 31,000 / 9,000);
the shell and deferred caps were not raised for it.

## Lazy group panels (Dec 28, 2026)

Main's new panels (twins, analytics, security desk, tips, toolbox,
form UX) pushed the shell to 213,598 raw / ~57,500 gzipped, over
the 205,000 / 55,300 cap, and analytics/tips/security-desk loaded
deferred with no budget accounting at all. Caps were not raised.
Instead, on the account-sync branch (first in the landing
sequence): More-group code (bots create/kill, catalogue,
teach-back, harness, desk, optimizer, room doctor) moved verbatim
from `app.js` to lazy `more.js` (12,097 raw / ~3,750 gzipped, cap
12,500 / 4,000), loaded on first opening the More group like
`toolbox.js`; analytics/tips/security-desk became lazy-on-group-open
with their own caps. Every lazy file is in `LAZY_CAPS` in
`tests/test_speed.py`, asserted per-file, not deferred, not
SW-precached. Shell after: 203,497 raw / ~55,100 gzipped.

## Landing-5 refresh (Dec 28, 2026)

Main then landed app-shelf/self-improve/agent-guard/key-shield and
the one-tap download dialog, raising shell to 230,000/61,000 and
deferred to 56,500/19,400, with agent-guard/self-improve/app-shelf
deferred but unaccounted. Refreshing #152 onto that main restores
205,000/55,300 shell and 48,000/16,400 deferred, caps intact, no
feature trimmed: update dialog verbatim to lazy `update.js`
(13,056/4,070, loaded only when an update is available),
agent-guard/self-improve/app-shelf/key-shield lazy on More open,
automation recipes/create/tick + public-stop handlers verbatim to
`more.js` (15,367/4,546). Shell after: 202,360/54,996; deferred
47,996/16,272. Every lazy file per-file capped in `LAZY_CAPS`.

## Landing-8 refresh (Dec 28, 2026)

Main then raised shell to 230,000/62,000 and deferred to
60,500/20,800, landing seven-layers/stack-desk/drift-gates/
paved-paths/fresh-probe/factory-dispatch deferred (five of them
unaccounted; stack-desk.js was not served at all, a 404 that was
also SW-precached). Refreshing #152 onto that main restores the
original 205,000/55,000 shell and 48,000/16,400 deferred caps,
no feature trimmed, no cap raised: all six panels lazy on first
More open (paved-paths/fresh-probe/factory-dispatch join the
More rail group like main's seven/stack/drift instead of sitting
unmapped on overview; Paved Paths tap-recording therefore starts
on first More open each session and then persists), stack-desk.js
now served, and the Code-group Lanes + Gate code moved verbatim
from `app.js` to lazy `code.js` (11,207/3,431), loaded on first
Code open with the dashboard reaching its renderers via
`globalThis`. Shell after: 197,786/54,375 (margin 7,214/625);
deferred 47,996/16,272. SW `kevo-room-shell-v13`, past main's
v12; lazy panels not precached. Every lazy file per-file capped
in `LAZY_CAPS`, combined cap the exact sum.

## Nav varieties + Dark (Dec 31, 2026)

Side-nav varieties and the Dark theme are opt-in: `nav.css`
(6,446/1,925) and `nav.js` (3,961/1,583) load only on the first
non-Bar pick or Dark on, never on a Bar/light cold load, and are
not SW-precached; a failed load keeps Bar/light and says so.
Tracker add-forms moved verbatim from `app.js` to lazy
`ack-forms.js` (9,336/2,707), loaded on first Work open, so the
shell cap stands with no feature trimmed and no cap raised.
Shell after: 196,959/54,379. All three per-file capped in
`LAZY_CAPS`.
