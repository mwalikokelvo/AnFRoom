# Local analytics study + adopted slice (Dec 27, 2026)

Primary sources checked Dec 27, 2026 (vendor pricing/docs, not
secondary summaries). Patterns only; no code or look copied, nothing
installed, no account created, no spending, no tracker added.

## What PostHog actually is (claim vs reality)

Free tier is genuinely generous, and it is a meter, not a gift:
every product is free up to a monthly allowance, then usage-based
per unit, allowances reset monthly and are shared across an
organization's projects, no per-seat charge
(https://posthog.com/pricing.md):

| Product | Free / month | Then from |
|---|---|---|
| Product analytics | 1,000,000 events | $0.00005/event (identified $0.000198) |
| Session replay | 5,000 recordings (mobile 2,500) | $0.005/recording |
| Feature flags & experiments | 1,000,000 requests | $0.0001/request |
| Surveys | 1,500 responses | $0.10/response |
| Error tracking | 100,000 exceptions | $0.00037/exception |
| Sources / destinations / logs / AI | 1M rows / 10k triggers / 10 GB / 500 credits | per unit |

Free plan: 1 project, 1-year retention, community support, no card;
usage stops at the limit (extra events dropped, flags return a
quota-limited response). Pay-as-you-go: 6 projects, 2-year
retention. So "free" is true at small scale and a billing ramp
after it — the opposite of a private app's needs, where the data
should never leave at all.

Data leaves the device by design. Cloud US is AWS us-east-1
(Virginia), Cloud EU is eu-central-1 (Frankfurt) with the SDK host
`https://eu.i.posthog.com`; EU new projects don't store IPs by
default and a DPA is available on free
(https://posthog.com/blog/posthog-cloud-eu). Residency is a choice
of which third party holds the data, not whether one does.

Capture defaults are the privacy story:
- Autocapture "tracks every click and pageview automatically"
  (pricing page, product analytics section).
- Session replay records clicks, scrolls, network requests and
  console logs; web masking covers inputs by default, text masking
  is opt-in configuration, and URLs/element attributes can still
  leak what masking hid (https://posthog.com/docs/session-replay/privacy.md,
  https://posthog.com/learn/session-replay/pocket-guide/protecting-user-privacy.md).
- Consent is the integrator's job: opt-out stops new capture
  including replay, but feature flags still load while opted out,
  and already-queued events still send; to send nothing before
  consent you must not even initialise the SDK until consent
  (https://posthog.com/docs/privacy/data-collection,
  https://posthog.com/docs/libraries/electron).
- Flags normally cost a request per evaluation; local evaluation
  exists but needs a secret API key and periodic definition
  downloads (https://posthog.com/docs/feature-flags/local-evaluation.md).
- The MCP server lets an agent query analytics and create/manage
  flags in the cloud project
  (https://posthog.com/docs/feature-flags/surfaces/mcp) — useful,
  and entirely dependent on the data being in their cloud.
- Self-hosting is MIT Docker Compose "hobby" deployment, officially
  unsupported, no tagged releases, no paid support, unlikely to
  scale past a couple hundred thousand events on one machine, and
  paid-plan features are Cloud-only; the vendor itself says "you
  can, but we don't recommend it"
  (https://posthog.com/docs/self-host.md,
  https://posthog.com/docs/self-host/open-source/disclaimer.md,
  https://posthog.com/faq).

Verdict for this app: the shapes (events, funnels, flags, errors,
surveys) are worth having; the delivery model (third-party
capture, autocapture, replay, per-request flag calls, cloud MCP)
is exactly what a private, consent-first, no-spending room must
not import. Especially after the tracking-pixel lesson: a tracker
that loads before consent is a liability, not a feature.

## Adopted here (original, local, functioning)

`kevoroom/local_analytics.py`, wired through core wrappers,
dispatch/`TOOLS` (so the existing MCP surface exposes it), and a
panel that labels consent state. Device UNVERIFIED.

| Shape | Here | Honest limit |
|---|---|---|
| Product analytics | Explicit capture only, after opt-in, into the room's own SQLite; props minimised, surveillance keys refused | No autocapture, no person profiles, no identity stitching |
| Funnels | Ordered step math over local events, consenting subjects, counts only | No cohorts/retention/paths; small-N counts are just counts |
| Feature flags | Local evaluation, deterministic hash bucket, % rollout, variants, owner-managed | No targeting rules/cohorts; evaluation stores/sends nothing |
| Experiments | Variant weights on a flag, deterministic split | No significance testing claimed |
| Error tracking | Local error log grouped by fingerprint, consent-gated | No stack-symbolication service, no replay link |
| Surveys | Local question/answer record, consent-gated | No popup targeting; asking is the app's own UI |
| Session replay | **NOT built, labelled in UI and API** | Deliberate: private room, masking leaks, chosen events suffice |
| MCP | `la_*` tools on the room's existing MCP dispatch | Local only; no cloud project to query |
| Export/delete | Own rows only + SHA-256 receipt; revoke wipes in the same call | Owner cannot export another actor's rows |

Consent contract, test-enforced (`tests/test_local_analytics.py`):
default OFF; pre-consent capture/error/survey dropped with nothing
stored, not even an audit row; revoke deletes events/errors/
surveys immediately; flag evaluation is pure computation with no
row written consent or not; funnel ordering and percentages exact;
rollout stable and monotonic with roughly uniform buckets; and no
network request of any kind — the module imports no networking
code, the panel JS contacts no third party, and every operation
passes with sockets patched to explode.
