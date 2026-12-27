"""Local listing pack: draft, valuation method, marketplace copy.

Pattern studied Dec 25, 2026 (public side-project marketplaces): a
project nobody can find might as well not exist, and a listing nobody
can trust is worse. Marketplaces solve discovery with an intent
(showcase / co-founder / sale), a one-line pitch, an honest
what-works / what-does-not split, a what-transfers list, and numbers
whose source is visible (self-reported vs read from the payment
provider).

This module builds the whole pack locally: the draft, a valuation
*method* (ranges from the user's own inputs, never a set price),
per-marketplace copy and fit checks for SideProjectors, TrustMRR and
Acquire.com (plus Microns and Flippa as adjacent venues), a
source-labelled metrics receipt, and a screenshot shot list.

Hard limits, matching MARKETPLACE.md: nothing is posted, priced,
signed up for, or sold here. Price/public/for-sale fields are
rejected, not ignored. Posting anywhere, and any price, stay human
decisions made outside this app.
"""
import datetime
import html
import os
import re

INTENTS = ("showcase", "co_founder", "handover_note")
_FORBIDDEN = {"price", "currency", "asking_price", "public", "visibility",
              "for_sale", "commission", "escrow", "post", "publish"}
_SECRETISH = re.compile(r"(sk-[A-Za-z0-9]|ghp_|github_pat_|AKIA|-----BEGIN|"
                        r"password\s*[:=]|api[_-]?key\s*[:=])", re.I)

# Venue facts read from public comparisons of each venue's own pages,
# Dec 2026 (see LISTING_PACK.md). Fees change: re-check before listing.
MARKETPLACES = (
    {
        "id": "sideprojectors", "name": "SideProjectors",
        "source": "named in the studied video",
        "takes": "side projects of any kind, pre-revenue and unfinished "
                 "alpha allowed if described accurately",
        "intents": ["sell", "co-founder", "showcase"],
        "listing_cost": "free basic submission; paid visibility extras",
        "sale_fee": "none published; payment/escrow agreed with buyer",
        "verification": "manual review before approval; numbers "
                        "self-reported",
        "needs": ["pitch", "description", "works", "does_not_work",
                  "transfers", "stack", "screenshots"],
        "warnings": ["listings are public - there is no private listing",
                     "it does not take payment or hold funds; escrow and "
                     "due diligence are yours"],
    },
    {
        "id": "trustmrr", "name": "TrustMRR",
        "source": "named in the studied video",
        "takes": "startups with revenue read from a connected payment "
                 "provider (Stripe, Lemon Squeezy, Paddle, RevenueCat, "
                 "Shopify)",
        "intents": ["sell"],
        "listing_cost": "from $29 one-time (tiers $29/$199/$499)",
        "sale_fee": "3% closing fee split buyer/seller, plus half the "
                    "escrow fee each",
        "verification": "revenue provider-verified, not screenshots",
        "needs": ["provider_verified_revenue", "pitch", "description",
                  "works", "transfers", "stack", "screenshots"],
        "warnings": ["a pre-revenue project does not fit - there is no "
                     "revenue to verify",
                     "asking prices shown are not closed sales"],
    },
    {
        "id": "acquire", "name": "Acquire.com",
        "source": "third main venue identified Dec 26, 2026 - the video "
                  "said three places and named two; this identification "
                  "is ours, not the video's",
        "takes": "operating, revenue-generating startups; a few "
                 "pre-revenue SaaS exceptions, price multiple checked "
                 "by its curation team",
        "intents": ["sell"],
        "listing_cost": "$25/$50/$100 a month by asking-price band",
        "sale_fee": "8% under $250k, 7% to $1M, 6% above; escrow paid "
                    "by the venue",
        "verification": "vetted buyer identity/funds; synced metrics",
        "needs": ["provider_verified_revenue", "pitch", "description",
                  "works", "does_not_work", "transfers", "stack",
                  "screenshots", "handover"],
        "warnings": ["monthly fee runs while listed, sold or not",
                     "curation can reject an unjustified multiple"],
    },
    {
        "id": "microns", "name": "Microns",
        "source": "adjacent venue, same Dec 2026 comparisons",
        "takes": "micro-SaaS $1k-$1M, at least 5 months old, paying "
                 "customers; no pre-revenue",
        "intents": ["sell"],
        "listing_cost": "free",
        "sale_fee": "10% from $1k, 8% from $10k, 6% from $100k",
        "verification": "buyers verified; venue handles agreement/invoice",
        "needs": ["provider_verified_revenue", "pitch", "description",
                  "transfers", "screenshots"],
        "warnings": ["paying customers and 5+ months are hard gates"],
    },
    {
        "id": "flippa", "name": "Flippa",
        "source": "adjacent venue, same Dec 2026 comparisons",
        "takes": "apps, sites and online businesses; broker service "
                 "wants 12 months of financials",
        "intents": ["sell"],
        "listing_cost": "from $29 by asking price",
        "sale_fee": "10% under $500k, falling at higher bands",
        "verification": "financials vetted above $50k (broker route)",
        "needs": ["pitch", "description", "works", "transfers",
                  "screenshots"],
        "warnings": ["largest exposure, most noise; vet buyers yourself"],
    },
)


def _text(value, field, limit):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} is required")
    value = value.strip()
    if len(value) > limit:
        raise ValueError(f"{field} must be at most {limit} characters")
    if _SECRETISH.search(value):
        raise ValueError(f"{field} looks like it contains a secret; remove it")
    return value


def _lines(value, field):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"{field} must be a list of strings")
    return [_text(v, field, 200) for v in value if v.strip()][:20]


def _iso_date(value, field="as_of date"):
    value = _text(value, field, 20)
    try:
        parsed = datetime.date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a real ISO date (YYYY-MM-DD)")
    if parsed > datetime.date.today():
        raise ValueError(f"{field} cannot be in the future")
    return parsed.isoformat()


def _source_label(m):
    # Local module: nothing here contacts a provider, so a
    # provider_verified label is the user's attribution, not proof
    # this app checked. Say so wherever the number is shown.
    if m["source"] == "provider_verified":
        return (f"provider-verified via {m['provider']} "
                "(user-attributed; no provider receipt checked here)")
    return m["source"].replace("_", " ")


def _metric(m):
    if not isinstance(m, dict):
        raise ValueError("each metric must be an object")
    label = _text(m.get("label"), "metric label", 60)
    value = _text(str(m.get("value", "")), "metric value", 40)
    source = m.get("source", "self_reported")
    if source not in ("self_reported", "provider_verified", "local_count"):
        raise ValueError("metric source must be self_reported, "
                         "provider_verified or local_count")
    as_of = _iso_date(m.get("as_of"), "metric as_of date")
    provider = _text(m.get("provider"), "metric provider", 60) \
        if source == "provider_verified" else ""
    return {"label": label, "value": value, "source": source,
            "provider": provider, "as_of": as_of}


def _num(spec, field):
    v = spec.get(field)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
        raise ValueError(f"{field} must be a non-negative number")
    return float(v)


def build_draft(spec):
    """Validate a listing spec; return draft + readiness + full pack."""
    if not isinstance(spec, dict):
        raise ValueError("spec must be an object")
    bad = _FORBIDDEN & set(spec)
    if bad:
        raise ValueError(
            f"drafts carry no {sorted(bad)[0]}: pricing, sale and public "
            "posting are human decisions outside this app")
    intent = spec.get("intent", "showcase")
    if intent not in INTENTS:
        raise ValueError(f"intent must be one of {INTENTS}")
    draft = {
        "intent": intent,
        "name": _text(spec.get("name"), "name", 50),
        "pitch": _text(spec.get("pitch"), "pitch", 80),
        "description": _text(spec.get("description"), "description", 2000),
        "works": _lines(spec.get("works"), "works"),
        "does_not_work": _lines(spec.get("does_not_work"), "does_not_work"),
        "transfers": _lines(spec.get("transfers"), "transfers"),
        "stack": _lines(spec.get("stack"), "stack"),
        "handover": _lines(spec.get("handover"), "handover"),
        "screenshots": _lines(spec.get("screenshots"), "screenshots"),
        "metrics": [_metric(m) for m in (spec.get("metrics") or [])][:20],
        "demo_url": _text(spec["demo_url"], "demo_url", 300)
                    if spec.get("demo_url") else "",
        # Facts for fit/valuation only; never a price.
        "monthly_revenue": _num(spec, "monthly_revenue"),
        "monthly_profit": _num(spec, "monthly_profit"),
        "revenue_months": _num(spec, "revenue_months"),
        "age_months": _num(spec, "age_months"),
        "build_hours": _num(spec, "build_hours"),
        "hourly_rate_low": _num(spec, "hourly_rate_low"),
        "hourly_rate_high": _num(spec, "hourly_rate_high"),
        "revenue_verified": bool(spec.get("revenue_verified")),
        # Self-attribution only: this app checks no provider receipt.
        "revenue_verified_attribution": (
            "user-attributed; no provider receipt checked here"
            if spec.get("revenue_verified") else ""),
    }
    if draft["demo_url"] and not draft["demo_url"].startswith(
            ("https://", "http://")):
        raise ValueError("demo_url must start with http:// or https://")
    if draft["revenue_verified"]:
        # The verified metric must be the same number being valued:
        # a labelled $1 metric never verifies a claimed $1000/month.
        def _amount(value):
            # Explicit sign/currency: only a plain non-negative USD
            # amount counts. "-1000", "\u20ac1000" and "1000 GBP" must
            # never parse as verified USD revenue.
            m = re.fullmatch(
                r"\s*(?:USD\s*)?\$?\s*"
                r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?"
                r"\s*(?:USD)?\s*", value, re.I)
            if not m:
                return None
            return float(m.group(1).replace(",", "")
                         + ("." + m.group(2) if m.group(2) else ""))
        rev = draft["monthly_revenue"]
        if rev is None or not any(
                m["source"] == "provider_verified" and any(
                    word in m["label"].lower()
                    for word in ("revenue", "mrr", "sales"))
                and _amount(m["value"]) == rev
                for m in draft["metrics"]):
            raise ValueError(
                "revenue_verified needs a provider_verified revenue/MRR "
                "metric naming the provider with the same value as "
                "monthly_revenue; numbers are never upgraded on a "
                "checkbox or a mismatched metric")
    checks = {
        "one_line_pitch": bool(draft["pitch"]),
        "says_what_works": bool(draft["works"]),
        "says_what_does_not": bool(draft["does_not_work"]),
        "says_what_transfers": bool(draft["transfers"]),
        "names_the_stack": bool(draft["stack"]),
        "numbers_carry_source_and_date": all(
            m["as_of"] for m in draft["metrics"]),
        "has_a_demo_link": bool(draft["demo_url"]),
        "has_screenshots": bool(draft["screenshots"]),
        "handover_notes": bool(draft["handover"]),
    }
    draft["readiness"] = {
        "checks": checks,
        "ready": all(checks.values()),
        "missing": [k for k, v in checks.items() if not v],
    }
    draft["valuation"] = valuation(draft)
    draft["marketplaces"] = marketplace_packs(draft)
    draft["screenshot_shot_list"] = screenshot_shot_list(draft)
    draft["metrics_receipt"] = metrics_receipt(draft)
    draft["markdown"] = _markdown(draft)
    return draft


def valuation(draft):
    """Method, not a price: ranges only from the user's own inputs."""
    out = {"methods": [], "fences": [
        "This is a method, not a valuation opinion and not a price. "
        "Any asking price is the user's decision, made outside this app.",
        "An asking price seen on a marketplace is not a closed sale; "
        "only closed sales are comparables.",
        "Fees, escrow, tax and handover time come out of any sale "
        "price - see each venue's fee line.",
    ]}
    rev, profit = draft.get("monthly_revenue"), draft.get("monthly_profit")
    months = draft.get("revenue_months") or 0
    if rev and draft.get("revenue_verified"):
        # Illustrative band only; growth/churn move the real multiple.
        out["methods"].append({
            "method": "revenue multiple (user-attributed "
                      "provider-verified revenue; unchecked here)",
            "basis": f"monthly revenue {rev:g} x 24-48 months "
                         "(user-attributed; unchecked here)",
            "range": [round(rev * 24), round(rev * 48)],
            "note": "band is illustrative; buyers pay for growth, "
                    "retention and low owner-dependence, and discount "
                    "for churn and key-person risk"})
    elif rev:
        out["methods"].append({
            "method": "revenue multiple - NOT usable yet",
            "basis": "revenue claimed but not labelled "
                         "provider-verified by the user",
            "range": None,
            "note": "connect the payment provider (TrustMRR/Acquire "
                    "style) or label the number self-reported; "
                    "unverified revenue is discounted or ignored, and "
                    "even a user-attributed provider-verified label "
                    "is unchecked here until the venue verifies it"})
    if profit:
        out["methods"].append({
            "method": "profit multiple",
            "basis": f"monthly profit {profit:g} x 24-48 months",
            "range": [round(profit * 24), round(profit * 48)],
            "note": "profit after hosting, fees and a fair wage for "
                    "owner hours - profit that ignores owner time "
                    "overstates the multiple"})
    hours = draft.get("build_hours")
    lo, hi = draft.get("hourly_rate_low"), draft.get("hourly_rate_high")
    if hours and lo and hi:
        out["methods"].append({
            "method": "rebuild cost",
            "basis": f"{hours:g} build hours x {lo:g}-{hi:g}/hour",
            "range": [round(hours * lo), round(hours * hi)],
            "note": "what rebuilding would cost a buyer; a ceiling "
                    "argument, not a floor - buyers rarely pay full "
                    "rebuild cost for pre-revenue work"})
    if not rev:
        out["methods"].append({
            "method": "pre-revenue: no revenue multiple",
            "basis": "no revenue supplied",
            "range": None,
            "note": "value rests on users, waitlist, code quality, "
                    "domain/brand and rebuild cost; expect buyers to "
                    "price the risk, not the hours"})
    if months and months < 5:
        out["fences"].append(
            f"only {months:g} months of revenue history: Microns "
            "needs 5+, broker routes want 12 - short history narrows "
            "venues and multiples")
    return out


def _fit(venue, draft):
    missing = []
    for need in venue["needs"]:
        if need == "provider_verified_revenue":
            if not (draft.get("revenue_verified")
                    and draft.get("monthly_revenue")):
                missing.append("provider-verified revenue (the venue "
                               "verifies with the provider; a label "
                               "here is user-attributed, unchecked)")
        elif need == "screenshots":
            if not draft["screenshots"]:
                missing.append("screenshots (see shot list)")
        elif need == "handover":
            if not draft["handover"]:
                missing.append("handover notes")
        elif not draft.get(need):
            missing.append(need.replace("_", " "))
    if venue["id"] == "microns" and (draft.get("age_months") or 0) < 5:
        missing.append("5+ months old with paying customers")
    caveats = []
    if ("provider_verified_revenue" in venue["needs"]
            and draft.get("revenue_verified")):
        caveats.append("revenue is user-attributed provider-verified, "
                       "unchecked here; " + venue["name"] + " must "
                       "verify it with the provider before listing")
    return {"venue": venue["name"], "id": venue["id"],
            "source": venue["source"], "takes": venue["takes"],
            "listing_cost": venue["listing_cost"],
            "sale_fee": venue["sale_fee"],
            "verification": venue["verification"],
            "warnings": venue["warnings"],
            "fits_now": not missing, "missing": missing,
            "caveats": caveats,
            "copy": _copy_block(venue, draft)}


def _copy_block(venue, draft):
    lines = [f"Title: {draft['name']} - {draft['pitch']}", "",
             draft["description"], ""]
    for title, key in (("What works", "works"),
                       ("What does not work yet", "does_not_work"),
                       ("What transfers", "transfers"),
                       ("Stack", "stack"), ("Handover", "handover")):
        if draft[key]:
            lines += [f"{title}:"] + [f"- {v}" for v in draft[key]] + [""]
    if draft["metrics"]:
        lines.append("Numbers (source-labelled):")
        for m in draft["metrics"]:
            src = _source_label(m)
            lines.append(f"- {m['label']}: {m['value']} ({src}, "
                         f"as of {m['as_of']})")
        lines.append("")
    lines.append(f"[{venue['name']} draft copy - review, then post it "
                 "yourself if you choose; nothing was posted.]")
    return "\n".join(lines)


def marketplace_packs(draft):
    return [_fit(v, draft) for v in MARKETPLACES]


def screenshot_shot_list(draft):
    return [
        {"shot": "hero", "size": "desktop 1440x1000 + mobile 390x844",
         "shows": "the main screen doing the one job in the pitch",
         "alt": f"{draft['name']} main screen"},
        {"shot": "core journey", "size": "desktop + mobile",
         "shows": "start to finished result in one frame or a short GIF",
         "alt": f"{draft['name']} core journey"},
        {"shot": "numbers", "size": "desktop",
         "shows": "dashboard/receipt behind every metric claimed, "
                  "provider name and date visible",
         "alt": f"{draft['name']} metrics receipt"},
        {"shot": "honest limits", "size": "desktop + mobile",
         "shows": "settings/privacy/offline state - proof of what "
                  "does not work yet",
         "alt": f"{draft['name']} limits and settings"},
        {"shot": "handover", "size": "desktop",
         "shows": "docs/runbook a stranger could run it from",
         "alt": f"{draft['name']} handover docs"},
    ]


def metrics_receipt(draft):
    lines = [f"Metrics receipt - {draft['name']}", ""]
    if not draft["metrics"]:
        lines.append("No metrics supplied. Nothing invented.")
    for m in draft["metrics"]:
        src = _source_label(m)
        lines.append(f"- {m['label']}: {m['value']} [{src}, "
                     f"as of {m['as_of']}]")
    lines += ["", "Self-reported and local-count numbers are labelled "
              "as such. Provider-verified here means user-attributed "
              "and unchecked in this app; TrustMRR/Acquire-style "
              "venues verify revenue with the provider themselves."]
    return "\n".join(lines)


def repo_metrics(path, as_of):
    """Real local counts from a repo folder, labelled local_count."""
    as_of = _iso_date(as_of)
    if not os.path.isdir(path):
        raise ValueError("repo path is not a folder")
    files = tests = lines = 0
    for root, dirs, names in os.walk(path):
        dirs[:] = [d for d in dirs if d not in
                   (".git", "node_modules", "__pycache__", "dist")]
        for name in names:
            files += 1
            if name.startswith("test_") or name.endswith(".test.ts"):
                tests += 1
            if name.rsplit(".", 1)[-1] in ("py", "ts", "js", "md", "kt",
                                           "rs", "swift"):
                try:
                    with open(os.path.join(root, name),
                              errors="ignore") as fh:
                        lines += sum(1 for _ in fh)
                except OSError:
                    pass
    def m(label, value):
        return {"label": label, "value": str(value),
                "source": "local_count", "provider": "", "as_of": as_of}
    return [m("Files in repo (local count)", files),
            m("Test files (local count)", tests),
            m("Lines of code/docs counted locally", lines)]


def _markdown(d):
    out = [f"# {d['name']} ({d['intent'].replace('_', ' ')})", "",
           d["pitch"], "", d["description"], ""]
    for title, key in (("What works", "works"),
                       ("What does not work yet", "does_not_work"),
                       ("What transfers", "transfers"),
                       ("Stack", "stack"), ("Handover", "handover")):
        if d[key]:
            out += [f"## {title}"] + [f"- {v}" for v in d[key]] + [""]
    out += ["## Numbers", d["metrics_receipt"], "",
            "## Valuation method (not a price)"]
    for meth in d["valuation"]["methods"]:
        rng = (f"range {meth['range'][0]}-{meth['range'][1]}"
               if meth["range"] else "no range - see note")
        out.append(f"- {meth['method']}: {meth['basis']}; {rng}. "
                   f"{meth['note']}")
    out += [f"- Fence: {f}" for f in d["valuation"]["fences"]]
    out += ["", "## Marketplace fit (draft only)"]
    for v in d["marketplaces"]:
        state = "fits now" if v["fits_now"] else \
            "missing: " + ", ".join(v["missing"])
        out.append(f"- {v['venue']} ({v['source']}): {state}. "
                   f"List: {v['listing_cost']}; sale fee: "
                   f"{v['sale_fee']}.")
        out += [f"  Caveat: {c}." for c in v.get("caveats", [])]
    if d["demo_url"]:
        out += ["", f"Demo: {d['demo_url']}"]
    out += ["", "Draft only - not posted, priced, or offered for sale."]
    return "\n".join(out)


def render_preview_html(draft):
    """Standalone preview page for the pack (escaped, no scripts)."""
    e = html.escape
    sections = ""
    for title, key in (("What works", "works"),
                       ("What does not work yet", "does_not_work"),
                       ("What transfers", "transfers"), ("Stack", "stack"),
                       ("Handover", "handover")):
        if draft[key]:
            items = "".join(f"<li>{e(v)}</li>" for v in draft[key])
            sections += f"<h2>{title}</h2><ul>{items}</ul>"
    metrics = ""
    for m in draft["metrics"]:
        badge = e(_source_label(m))
        metrics += (f"<li>{e(m['label'])}: <strong>{e(m['value'])}</strong> "
                    f"<span class='badge'>{badge} · {e(m['as_of'])}</span></li>")
    if metrics:
        sections += f"<h2>Numbers</h2><ul>{metrics}</ul>"
    venues = "".join(
        f"<li><strong>{e(v['venue'])}</strong> - "
        f"{'fits now' if v['fits_now'] else 'missing: ' + e(', '.join(v['missing']))}"
        f"<br><span class='hint'>List: {e(v['listing_cost'])}; "
        f"sale fee: {e(v['sale_fee'])}</span>"
        + "".join(f"<br><span class='hint'>Caveat: {e(c)}.</span>"
                  for c in v.get("caveats", [])) + "</li>"
        for v in draft["marketplaces"])
    sections += f"<h2>Marketplace fit (draft only)</h2><ul>{venues}</ul>"
    missing = draft["readiness"]["missing"]
    state = ("Ready to share" if not missing
             else "Still missing: " + ", ".join(missing))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(draft['name'])} - listing pack</title><style>
body{{font-family:system-ui,sans-serif;margin:0;background:#0d2018;color:#f2ead8}}
main{{max-width:720px;margin:0 auto;padding:32px 20px 56px}}
h1{{margin-bottom:4px}} .pitch{{font-size:1.15rem;color:#d8c690}}
.badge{{background:#1d3a2a;border:1px solid #c9a227;border-radius:999px;
padding:1px 8px;font-size:.8rem}} .hint{{opacity:.8;font-size:.9rem}}
.state{{margin-top:28px;color:#c9a227}}
footer{{opacity:.75;font-size:.9rem;margin-top:8px}}</style></head><body><main>
<h1>{e(draft['name'])}</h1><p class="pitch">{e(draft['pitch'])}</p>
<p>{e(draft['description'])}</p>{sections}
<p class="state">{e(state)}</p>
<footer>Draft only - not posted, priced, or offered for sale.</footer>
</main></body></html>"""
