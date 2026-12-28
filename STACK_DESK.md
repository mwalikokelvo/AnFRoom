# Stack Desk

Good/better/best platform stack (24 picks, 8 categories) claim-checked
against official pricing/docs Dec 28, 2026, judged under house rules:
no-spend, tracker-free, local-first, no premium, nothing locked.

Functioning: `stack_catalog` (24 sourced entries, stale flag after
45 days), `stack_pick` (rule filters), `stack_cost` (egress/storage,
MAU, email caps, events, payment fees, domain renewals),
`stack_plan` (ours-map + Cloudflare consolidation). Panel in the PWA.

Manual, labelled: signups, domain purchase/transfer, payment
accounts, deploys — user taps only; the desk creates no accounts.

Headline verdicts: Cloudflare Pages/Workers + D1/R2/Registrar is the
consolidation home (relay already there); Neon if Postgres is ever
needed; own E2EE auth stays (Better Auth pattern); local analytics
stays (GA/PostHog cloud rejected tracker); Resend only after a domain
is owned; Ko-fi/PayPal tips stay (MoR only if selling; Dodo seller
eligibility by ID country unverified). Vercel Hobby is
personal/non-commercial with a 100 GB cap — static sites move to
Pages. Supabase free pauses quiet projects. Clerk 50k is MRU, not MAU.
