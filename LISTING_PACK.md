# Listing pack (local only) — draft, valuation method, marketplace copy

A side project nobody can find might as well not exist — and a listing
nobody can trust is worse. Studied Dec 25, 2026 from a public video
(Michelle Lawson): hackathon/class/vibe-coded apps may have buyers,
but buyers cannot find you unless listed. The video said "three main
places" and named two — SideProjectors (easiest, side projects) and
TrustMRR (revenue read from the payment provider, so buyers see real
numbers). The third was never named in the video; Dec 26 we identified
**Acquire.com** as the third main venue from Dec 2026 comparisons of
each venue's own pages. That identification is ours, labelled as such
in the code — not attributed to the video. Microns and Flippa are
included as adjacent venues so the set is complete, not trimmed.

Adopted original slice: `listing_draft` (API/MCP, and the web UI's
More -> Project pack section since Dec 27) builds the whole
pack locally — draft (showcase / co-founder / handover-note intents),
readiness checklist naming gaps, valuation **method**, per-venue fit
check + copy block for all five venues, source-labelled metrics
receipt, screenshot shot list, Markdown export, escaped HTML preview
(`render_preview_html`). `listing_repo_metrics` counts real files,
test files and lines from a local repo folder, labelled `local_count`.

## Valuation method (never a set price)

- Provider-verified revenue: illustrative 24–48x monthly revenue band.
  Growth, retention and low owner-dependence move the real multiple;
  churn and key-person risk discount it.
- Profit multiple: same band on monthly profit after hosting, fees
  and a fair wage for owner hours.
- Unverified revenue gets **no** multiple until a provider verifies it.
- Pre-revenue: no revenue multiple. Value rests on users, waitlist,
  code quality, brand/domain and rebuild cost (build hours x a rate
  band the user supplies — a ceiling argument, not a floor).
- Fences baked in: an asking price is not a closed sale; fees, escrow,
  tax and handover time come out of any price; short revenue history
  (Microns 5+ months, brokers 12) narrows venues and multiples.

## Venues (fees as read Dec 2026 — re-check before listing)

| Venue | Source | Takes | List cost | Sale fee | Verification |
|---|---|---|---|---|---|
| SideProjectors | named in video | any side project, pre-revenue/alpha OK if accurate | free basic | none published; escrow is yours | manual review; self-reported numbers; listings are public |
| TrustMRR | named in video | revenue from connected provider | from $29 one-time | 3% split + half escrow | provider-verified revenue |
| Acquire.com | third identified by us Dec 26 | operating/revenue startups, few pre-revenue SaaS exceptions | $25–$100/mo by band | 8%/7%/6% by band, escrow paid by venue | vetted buyers, synced metrics, curation checks multiple |
| Microns | adjacent | micro-SaaS $1k–$1M, 5+ months, paying customers | free | 10%/8%/6% by band | verified buyers |
| Flippa | adjacent | apps/sites/businesses; broker wants 12mo financials | from $29 | 10% under $500k | financials vetted above $50k broker route |

"List on both because it doesn't hurt" is half-true: SideProjectors
listings are public with no payment protection, and TrustMRR does not
fit a pre-revenue project at all. The fit check says so per venue.

## Metrics receipt example (real data, Dec 26, 2026)

Local counts from this repo folder via `listing_repo_metrics`,
labelled `local_count`, as of 2026-12-26: 251 files, 72 test files,
about 59k lines of code/docs counted. GitHub API the same day (public
repo facts, self-reported here): KevoRoom created 2026-12-12, 0
stars, 0 forks, latest release v0.1.1. No revenue, no users claimed —
none invented. A pre-revenue pack like this fits SideProjectors
showcase/co-founder today and no revenue venue; that is the honest
answer the fit check returns.

## Hard limits, matching MARKETPLACE.md

- No price, currency, commission, escrow, public-visibility or
  post/publish fields — rejected, not ignored. Nothing here posts,
  signs up, spends, or sets a price. Posting and pricing stay human
  decisions outside this app, on the user's tap only.
- A metric labelled `provider_verified` must name the provider and a
  real, non-future ISO as-of date, and renders as user-attributed
  (no provider receipt is checked locally); `revenue_verified` without such a metric is rejected.
  Numbers are never invented or upgraded.
- Secret-looking strings are rejected from every field.

UNVERIFIED: real-device preview use; venue fees after Dec 2026;
no external listing was created.
