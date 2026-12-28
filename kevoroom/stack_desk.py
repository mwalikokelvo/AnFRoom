"""Stack Desk: good/better/best platform picks under house rules.

Original implementation. Figures checked against official pricing/docs
Dec 28, 2026; source + checked date travel with every entry and stale
figures (>45 days) are flagged, never presented as current. Functioning
here: category picker filtered by house rules (no-spend, tracker-free,
local-first, no-card, no-pause), cost calculator (egress/storage, MAU,
emails, events, payment fees, domain renewals), ours-map and a
Cloudflare consolidation plan with user-tap steps named. Manual,
labelled, never faked: signups, domain purchase/transfer, payment
accounts, deploys. Nothing here calls a provider or creates an account.
"""
import math
from datetime import date as _date

CHECKED = "2026-12-28"
LABEL = ("Stack Desk — picker and cost math run here on figures "
         "checked 2026-12-28; signups, domains, payments and deploys "
         "are user taps, never done by the desk")

# verdict: adopt | consider | skip, under no-spend/tracker-free/local-first
# flags: free_permanent, card_free (True/False/None=unverified),
# tracker (loads third-party tracking by default), local_first, pauses
CATALOG = [
 # deployment
 dict(cat="deployment", tier="good", name="AWS Amplify", verdict="skip",
      free="Basic $0: 25 apps, 1M CDN requests, 100 GB transfer",
      paid="Pro $20/mo", source="https://aws.amazon.com/amplify/pricing",
      note="Backend pauses after 7 idle days; legacy hosting free 12 mo only; connected AWS services bill separately.",
      free_permanent=False, card_free=None, tracker=False, local_first=False, pauses=True),
 dict(cat="deployment", tier="better", name="Vercel", verdict="consider",
      free="Hobby $0: 100 GB transfer, 1M invocations, 1 seat",
      paid="Pro $20/mo", source="https://vercel.com/pricing",
      note="Personal/non-commercial only — tip-linked sites risk breach; over cap = unavailable, cannot buy extra. Ours: an-f + anf-spanish here, storage meter hit 100% Dec 23.",
      free_permanent=True, card_free=None, tracker=False, local_first=False, pauses=False),
 dict(cat="deployment", tier="best", name="Cloudflare Pages/Workers", verdict="adopt",
      free="Pages static free+unlimited, 500 builds/mo; Workers 100k req/day, 10 ms CPU",
      paid="Workers Paid $5/mo", source="https://developers.cloudflare.com/pages/platform/limits",
      note="No bandwidth/egress meter. Ours: KevoRoom relay Worker already runs here. Static sites belong here, not Vercel.",
      free_permanent=True, card_free=None, tracker=False, local_first=False, pauses=False),
 # database
 dict(cat="database", tier="good", name="AWS RDS", verdict="skip",
      free="No permanent free DB; $100+$100 credits, Free plan closes within 6 months",
      paid="Pay-as-you-go after credits", source="https://aws.amazon.com/rds/free",
      note="Credits, not a free tier; idle instance burns them 24/7; account closes when credits end.",
      free_permanent=False, card_free=False, tracker=False, local_first=False, pauses=False),
 dict(cat="database", tier="better", name="Neon", verdict="adopt",
      free="$0 no card, no time limit: 100 CU-hrs/project/mo, 1 GB/project, 5 GB egress",
      paid="Launch pay-as-you-use $0.106/CU-hr, no minimum", source="https://neon.com/pricing",
      note="Scales to zero, wakes on query, never pause-deletes. Best hosted Postgres under no-spend — only if Postgres is ever needed; D1/SQLite covers ours today.",
      free_permanent=True, card_free=True, tracker=False, local_first=False, pauses=False),
 dict(cat="database", tier="best", name="Supabase", verdict="consider",
      free="$0: 2 active projects, 500 MB DB, 50k MAU, 5 GB egress, 1 GB storage",
      paid="Pro from $25/mo/org", source="https://supabase.com/pricing",
      note="Free projects pause after 1 week low activity; no auto backups; 2-project cap tight for 4 apps. DB+login+storage bundle is real but pause hurts quiet private apps.",
      free_permanent=True, card_free=None, tracker=False, local_first=False, pauses=True),
 # domains
 dict(cat="domains", tier="good", name="GoDaddy", verdict="skip",
      free="No free tier; $0.01 .com only with 3-year purchase",
      paid=".com renewal $23.19/yr incl ICANN", source="https://www.godaddy.com/resources/skills/how-much-domain-name-cost",
      note="Renewal markup is the product; worst renewal checked.",
      free_permanent=False, card_free=False, tracker=False, local_first=False, pauses=False),
 dict(cat="domains", tier="better", name="Namecheap", verdict="consider",
      free="No free tier; privacy free for life",
      paid=".com renewal $20.18/yr incl ICANN", source="https://www.namecheap.com/domains/",
      note="Renewal still above first year; ~$3/yr cheaper than GoDaddy.",
      free_permanent=False, card_free=False, tracker=False, local_first=False, pauses=False),
 dict(cat="domains", tier="best", name="Cloudflare Registrar", verdict="adopt",
      free="No free domains; WHOIS redaction + DNS included",
      paid="Registry + ICANN at cost, no markup", source="https://www.cloudflare.com/pg/registrar-domain-registration/",
      note="At-cost claim true. Must use Cloudflare nameservers; 400+ TLDs; 60-day locks. Any domain is recurring spend = user tap.",
      free_permanent=False, card_free=False, tracker=False, local_first=False, pauses=False),
 # storage
 dict(cat="storage", tier="good", name="AWS S3", verdict="skip",
      free="No permanent free storage; 100 GB/mo data-out free aggregated",
      paid="$0.023/GB-mo; egress $0.09/GB after 100 GB", source="https://aws.amazon.com/s3/pricing/",
      note="Egress is the bill: 1 TB out about $83, ~3.5x storage cost.",
      free_permanent=False, card_free=False, tracker=False, local_first=False, pauses=False),
 dict(cat="storage", tier="better", name="Backblaze B2", verdict="consider",
      free="First 10 GB always free; egress free to 3x stored, unlimited via CDN partners",
      paid="$6.95/TB-mo; egress over 3x $0.01/GB", source="https://www.backblaze.com/blog/backblaze-pricing-and-product-updates/",
      note="Good backup target; free egress capped at 3x stored unless via partner CDN incl Cloudflare.",
      free_permanent=True, card_free=None, tracker=False, local_first=False, pauses=False),
 dict(cat="storage", tier="best", name="Cloudflare R2", verdict="adopt",
      free="10 GB-mo + 1M write + 10M read ops monthly, egress $0",
      paid="Storage $0.015/GB-mo (rises $0.0185 Jan 1 2027); ops billed after free",
      source="https://developers.cloudflare.com/r2/pricing/",
      note="Zero-egress claim true both classes. Operations are the bill: Class A $4.50/M, Class B $0.36/M after free. Release/pack hosting candidate.",
      free_permanent=True, card_free=None, tracker=False, local_first=False, pauses=False),
 # logins
 dict(cat="logins", tier="good", name="Auth0", verdict="skip",
      free="$0 to 25,000 MAU, no card; 1-day logs",
      paid="Essentials $35/mo but only to 500 MAU", source="https://auth0.com/pricing",
      note="Paid tiers recount from 500 MAU — upgrade trap. Hosted identity, not local-first.",
      free_permanent=True, card_free=True, tracker=False, local_first=False, pauses=False),
 dict(cat="logins", tier="better", name="Better Auth", verdict="adopt",
      free="MIT self-host $0, no MAU limit, users in your own DB",
      paid="Optional infra Pro $20/mo", source="https://better-auth.com/pricing",
      note="Only local-first pick; cost is ops/patching. Ours already: own one-account E2EE sync, ciphertext-only server — pattern matches, no migration owed.",
      free_permanent=True, card_free=True, tracker=False, local_first=True, pauses=False),
 dict(cat="logins", tier="best", name="Clerk", verdict="consider",
      free="Hobby $0 no card: 50,000 MRU/app (retained users, not MAU)",
      paid="Pro $20/mo annual, then $0.02/MRU", source="https://clerk.com/pricing",
      note="50k claim true but MRU = returns 24h+ after signup. Prebuilt screens real; identity hosted with them, against local-first.",
      free_permanent=True, card_free=True, tracker=False, local_first=False, pauses=False),
 # analytics
 dict(cat="analytics", tier="good", name="Google Analytics", verdict="skip",
      free="$0 to 10M hits/mo",
      paid="Analytics 360 contract only", source="https://support.google.com/analytics/answer/7124332",
      note="_ga cookies 2-year expiry, consent pings to Google. Fails tracker-free outright.",
      free_permanent=True, card_free=True, tracker=True, local_first=False, pauses=False),
 dict(cat="analytics", tier="better", name="Umami", verdict="consider",
      free="Cloud Hobby $0: 100k events/mo, 1 website, 6-mo retention; self-host MIT $0",
      paid="Pro $20/mo", source="https://umami.is/pricing",
      note="Cloud: cookieless but data leaves device, collection pauses at 100k cap, 1-site cap vs 4 apps. Self-host MIT avoids both; ours is local consent-first analytics already.",
      free_permanent=True, card_free=None, tracker=True, local_first=False, pauses=True),
 dict(cat="analytics", tier="best", name="PostHog", verdict="skip",
      free="$0 no card: 1M events, 5k recordings, 1 project",
      paid="Events from $0.00005, replay from $0.005", source="https://posthog.com/pricing",
      note="Replay/autocapture capture DOM/text by default — conflicts tracker-free; self-host unsupported/heavy. Local analytics (#193) already covers ours.",
      free_permanent=True, card_free=True, tracker=True, local_first=False, pauses=False),
 # email
 dict(cat="email", tier="good", name="Mailchimp", verdict="skip",
      free="$0: 250 contacts, 500 sends/mo, branding forced",
      paid="Essentials from $13/mo", source="https://mailchimp.com/pricing/marketing/compare-plans/",
      note="Newsletter toy; sending pauses past contact/send cap; not transactional app email.",
      free_permanent=True, card_free=None, tracker=False, local_first=False, pauses=True),
 dict(cat="email", tier="better", name="Mailgun", verdict="consider",
      free="$0 no card: 100/day, 1 domain, 1-day logs",
      paid="Basic $15/mo", source="https://www.mailgun.com/pricing/",
      note="Daily cap + 1-day logs hurt debugging; needs verified domain.",
      free_permanent=True, card_free=True, tracker=False, local_first=False, pauses=False),
 dict(cat="email", tier="best", name="Resend", verdict="consider",
      free="$0: 3,000/mo, 100/day cap, 3 domains, no card",
      paid="Pro $20/mo 50k/mo", source="https://resend.com/pricing",
      note="3k claim true with daily cap. Real recipients need own verified domain — blocked until user owns one; then best free sender.",
      free_permanent=True, card_free=True, tracker=False, local_first=False, pauses=False),
 # payments
 dict(cat="payments", tier="good", name="Paddle", verdict="consider",
      free="No monthly fee; pay per sale",
      paid="MoR 5% + 50c all-in incl tax", source="https://www.paddle.com/pricing",
      note="Clean MoR if ever selling; under-$10 bespoke. Not for tips — Ko-fi/PayPal stays.",
      free_permanent=False, card_free=False, tracker=False, local_first=False, pauses=False),
 dict(cat="payments", tier="better", name="Stripe", verdict="skip",
      free="No monthly fee; pay per payment",
      paid="2.9% + 30c; Tax +0.5% calc only; Managed Payments MoR +3.5%",
      source="https://stripe.com/payments/pricing",
      note="Cheapest headline, tax registration/filing/remit stays on you; +1.5% international, +1% conversion. Admin burden vs Ko-fi tips.",
      free_permanent=False, card_free=False, tracker=False, local_first=False, pauses=False),
 dict(cat="payments", tier="best", name="Dodo Payments", verdict="consider",
      free="No monthly/setup fee; pay per sale",
      paid="MoR 4% + 40c domestic, +1.5% intl; typical global sub 6% + 40c",
      source="https://docs.dodopayments.com/features/mor-introduction",
      note="Tax handled 190+ jurisdictions claimed. Eligibility is by ID-issuing country and the accepted list is finite — verify eligibility before building anything. Payout bi-monthly, $100 threshold default.",
      free_permanent=False, card_free=False, tracker=False, local_first=False, pauses=False),
]

OURS = [
 dict(area="deployment", ours="Cloudflare relay Worker (live) + Vercel an-f/anf-spanish (storage meter 100% Dec 23) + GitHub releases",
      move="Static sites to Cloudflare Pages (unlimited static, no meter); Vercel personal-only or retire"),
 dict(area="database", ours="Cloudflare D1 (relay) + local SQLite/IndexedDB in apps; account-sync server ciphertext-only",
      move="Stay D1/local; Neon only if Postgres ever truly needed; no Supabase pause risk"),
 dict(area="domains", ours="No domain confirmed owned (anfbooks.com ownership unanswered); workers.dev relay",
      move="If user buys one: Cloudflare Registrar at cost, user tap, recurring spend named"),
 dict(area="storage", ours="GitHub release assets (one-click in-app downloads); local/USB packs",
      move="R2 candidate for release/pack mirror — zero egress; enable = user tap"),
 dict(area="logins", ours="Own one-account E2EE sync (PBKDF2, recovery key, passkey); no hosted identity",
      move="Keep; Better Auth pattern validates direction; Clerk/Auth0 would move identity off-device"),
 dict(area="analytics", ours="Local-only consent-first analytics, default off, revoke wipes; tracker gate in CI",
      move="Keep; no GA/PostHog/Umami cloud; Cloudflare Web Analytics only proxied first-party + opt-in"),
 dict(area="email", ours="Apps Gmail + forwarding; no transactional sender",
      move="Resend free after a domain is owned+verified; until then no user email promised"),
 dict(area="payments", ours="Ko-fi tip jar, PayPal connected, $5 min, nothing locked",
      move="Keep for tips; Paddle/Dodo only if selling a product, Dodo eligibility verified first"),
]

PLAN = [
 dict(step="Move static sites (an-f, anf-spanish) Vercel -> Cloudflare Pages", tap="user deploy tap",
      why="Unlimited static/no bandwidth meter vs 100 GB Hobby cap + non-commercial bar + storage meter full"),
 dict(step="Keep relay on Workers + D1; add R2 bucket for release/pack mirror", tap="user enable tap",
      why="Zero egress downloads; one account; D1 free 5M reads/100k writes daily already covers relay"),
 dict(step="Analytics stays local; optional Cloudflare Web Analytics proxied first-party", tap="user opt-in tap",
      why="Cookieless/no fingerprint, but beacon is third-party unless proxied; local default wins"),
 dict(step="Buy/transfer one domain at Cloudflare Registrar only if user wants email/identity", tap="user spend tap",
      why="At-cost renewal; unlocks Resend verified sending + custom domain; recurring cost named yearly"),
 dict(step="Resend free tier after domain verified", tap="user signup tap",
      why="3,000/mo, 100/day — enough for account mail; no card"),
 dict(step="Payments unchanged: Ko-fi/PayPal tips; MoR only on a future product sale", tap="user decision",
      why="Apps free/nothing locked; Dodo eligibility unverified for ID country; Paddle under-$10 bespoke"),
]

def _today(today=None):
    return today or _date.today().isoformat()

def _stale(today=None):
    try:
        y, m, d = (int(x) for x in str(_today(today)).split("-"))
        cy, cm, cd = (int(x) for x in CHECKED.split("-"))
        return (_date(y, m, d) - _date(cy, cm, cd)).days
    except Exception:
        return 9999  # unparseable date = treat figures as stale

def catalog(today=None):
    age = _stale(today)
    rows = [dict(r, checked_at=CHECKED, stale=age > 45) for r in CATALOG]
    return {"label": LABEL, "checked_at": CHECKED, "age_days": age,
            "stale": age > 45, "count": len(rows), "entries": rows,
            "ours": OURS, "plan": PLAN}

def pick(spec=None):
    if spec is not None and not isinstance(spec, dict):
        raise ValueError("spec must be an object")
    spec = spec or {}
    rules = {k: bool(spec.get(k)) for k in
             ("no_spend", "tracker_free", "local_first", "no_card", "no_pause")}
    # All-unchecked is honoured as-is: no silent default substitution.
    out = {}
    for r in CATALOG:
        reasons = []
        if rules["no_spend"] and not r["free_permanent"]:
            reasons.append("no permanent free tier")
        if rules["tracker_free"] and r["tracker"]:
            reasons.append("tracker by default")
        if rules["local_first"] and not r["local_first"]:
            reasons.append("not local-first")
        if rules["no_card"] and r["card_free"] is not True:
            reasons.append("card required or unverified")
        if rules["no_pause"] and r["pauses"]:
            reasons.append("pauses/sleeps on free tier")
        if r["verdict"] == "skip":
            reasons.append("house verdict: skip")
        verdict_rank = {"adopt": 0, "consider": 1, "skip": 2}[r["verdict"]]
        out.setdefault(r["cat"], []).append(
            dict(name=r["name"], tier=r["tier"], verdict=r["verdict"],
                 passes=not reasons, blocked_by=reasons, note=r["note"],
                 _rank=(bool(reasons), verdict_rank)))
    for cat in out:
        out[cat].sort(key=lambda x: x.pop("_rank"))
    return {"label": LABEL, "rules": rules, "checked_at": CHECKED, "stale": _stale() > 45,
            "categories": out,
            "manual": "Signup/domain/payment/deploy steps are user taps; desk creates no accounts."}

def _num(spec, key, default, lo, hi):
    raw = (spec or {}).get(key, default)
    if isinstance(raw, bool):
        raise ValueError(f"{key} must be a number")
    try:
        v = float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{key} must be a number")
    if not math.isfinite(v) or v < lo or v > hi:
        raise ValueError(f"{key} must be between {lo} and {hi}")
    return v

def _r2(v):
    return math.floor(float(v) * 100 + 0.5) / 100  # half-up, matches TS

def cost(spec=None, today=None):
    if spec is not None and not isinstance(spec, dict):
        raise ValueError("spec must be an object")
    s = spec or {}
    stored = _num(s, "stored_gb", 10, 0, 1e6)
    egress = _num(s, "egress_gb_month", 100, 0, 1e7)
    reads_m = _num(s, "read_ops_millions", 10, 0, 1e6)
    writes_m = _num(s, "write_ops_millions", 1, 0, 1e6)
    mau = int(_num(s, "mau", 1000, 0, 1e9))
    emails = _num(s, "emails_month", 3000, 0, 1e9)
    emails_day = _num(s, "emails_day_peak", 100, 0, 1e9)
    events = _num(s, "events_month", 100000, 0, 1e12)
    price = _num(s, "sale_price", 5, 0, 1e6)
    sales = int(_num(s, "sales_month", 20, 0, 1e9))
    intl = s.get("international", False)
    if not isinstance(intl, bool):
        raise ValueError("international must be a boolean")
    storage = {
        "s3": _r2(stored * 0.023 + max(0.0, egress - 100) * 0.09),
        "b2": _r2(max(0.0, stored - 10) * 6.95 / 1000 +
                  max(0.0, egress - 3 * stored) * 0.01),
        "r2": _r2(max(0.0, stored - 10) * (0.0185 if _today(today) >= "2027-01-01" else 0.015) +
                  max(0.0, writes_m - 1) * 4.50 +
                  max(0.0, reads_m - 10) * 0.36),
        "note": "R2 egress $0; B2 egress free to 3x stored; S3 egress $0.09/GB after 100 GB free aggregated. R2 storage rate rises Jan 1 2027.",
    }
    logins = {
        "auth0_free_fits": mau <= 25000,
        "clerk_free_fits": mau <= 50000,
        "clerk_overage_usd": _r2((20 + max(0.0, mau - 50000) * 0.02) if mau > 50000 else 0),
        "supabase_free_fits": mau <= 50000,
        "better_auth_selfhost_usd": 0,
        "note": "Clerk counts MRU (retained), not MAU — input MAU is an upper bound. Auth0 paid recounts from 500 MAU.",
    }
    email = {
        "resend_free_fits": emails <= 3000 and emails_day <= 100 and emails_day <= max(emails, 0),
        "mailgun_free_fits": emails_day <= 100 and emails <= 3000 and emails_day <= max(emails, 0),
        "mailchimp_free_fits": emails <= 500,
        "note": "Resend/Mailgun real sending needs own verified domain; Resend 100/day cap even inside 3,000/mo.",
    }
    analytics = {
        "umami_cloud_free_fits": events <= 100000,
        "posthog_free_fits": events <= 1000000,
        "ga_free_fits": events <= 10000000,
        "house_verdict": "local analytics default; cloud analytics tracker-flagged regardless of fit",
    }
    def fee(pct, fixed):
        return _r2(sales * _r2(price * pct + fixed))  # per-transaction rounding
    payments = {
        "paddle_usd": fee(0.05, 0.50),
        "stripe_usd": fee(0.029 + (0.015 if intl else 0), 0.30),
        "stripe_managed_mor_usd": fee(0.029 + 0.035 + (0.015 if intl else 0), 0.30),
        "dodo_usd": fee(0.04 + (0.015 if intl else 0), 0.40),
        "gross_usd": _r2(price * sales),
        "note": "Tips stay Ko-fi/PayPal; MoR only if selling. Dodo eligibility by ID country unverified — verify first. Paddle under-$10 bespoke.",
    }
    domains = {"godaddy_renewal_yr": 23.19, "namecheap_renewal_yr": 20.18,
               "cloudflare_registrar": "registry + ICANN at cost, no markup (exact .com total at checkout, user tap)",
               "three_year_renewals": {"godaddy": _r2(23.19 * 3),
                                       "namecheap": _r2(20.18 * 3)}}
    return {"label": LABEL, "checked_at": CHECKED, "stale": _stale(today) > 45,
            "inputs": dict(stored_gb=stored, egress_gb_month=egress,
                           read_ops_millions=reads_m, write_ops_millions=writes_m, mau=mau,
                           emails_month=emails, emails_day_peak=emails_day,
                           events_month=events, sale_price=price,
                           sales_month=sales, international=intl),
            "storage_monthly_usd": storage, "logins": logins,
            "email": email, "analytics": analytics,
            "payments_monthly_fees_usd": payments, "domains": domains}

def plan():
    return {"label": LABEL, "checked_at": CHECKED, "stale": _stale() > 45, "ours": OURS,
            "consolidation": PLAN,
            "accounts_after": "Cloudflare (deploy/D1/R2/registrar/analytics-optional) + GitHub (code/releases) + Ko-fi/PayPal (tips); Resend only after domain; Neon only if Postgres needed",
            "manual": "Every step needing signup, spend, domain, payment account or deploy is a user tap; nothing created by the desk."}

def owner_call(actor, fn, spec=None):
    """Dispatch entry: owner only — ours-map/plan are internal."""
    if not actor or actor.get("role") != "owner":
        raise PermissionError("owner only")
    if fn == "catalog":
        return catalog()
    if fn == "pick":
        return pick(spec)
    if fn == "cost":
        return cost(spec)
    if fn == "plan":
        return plan()
    raise ValueError("unknown stack desk call")
