# Live board

One-glance status map on Overview, primary and expanded; reading
notes folded inside the section (declutter rule). Design variety
in house glass green/gold/teal, original implementation.

Data: the existing owner dashboard payload only — counts,
activity rows, partner presence, generated_at, global_paused.
No new API, no stored state, no invented figures. Four districts
(Waiting / Working / Blocked / Done), one dot per real activity
row in its true district (stable hash placement inside it;
position carries no meaning), partner markers along the bottom
(teal online, gold stale, rose paused, grey offline; owner excluded), layer toggles, zoom,
tap/keyboard dot detail with a jump to the matching section,
segmented share bar (dashboard totals, same as hero chips),
activity-row hour bars (last 12 hours) and a newest-rows feed.
Denominators differ by design and are disclosed in the UI fold:
dots/hours/feed use task/decision rows from the up-to-100
urgency-sorted activity rows sent (at most 24 dots per district,
14 partner markers, owner excluded); Done today is a total,
Done shown is done rows among those sent.

Limits, stated in the UI fold: the dashboard sends up to 100
activity rows; at most 24 dots per district. Signed-out and
empty states say so plainly.

Files: `anfroom/static/live-board.js` + `live-board.css`, loaded on first signed-in
dashboard (never signed-out cold load), own caps in `tests/test_speed.py`, not
service-worker precached, shell budget unchanged.
Proof: `tests/test_live_board.py` (wiring, no fake figures,
48px/keyboard, node-run pure helpers) plus desktop/mobile
screenshots from a synthetic seeded room in the PR proof pack.
Device judgement UNVERIFIED until the user sees it on a phone.
