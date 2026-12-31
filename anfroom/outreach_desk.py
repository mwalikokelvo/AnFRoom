"""Outreach decisions desk (dry-run only, no sending).

Original pattern slice: signal cohort query, why-picked grounded drafts,
one-at-a-time decisions, deterministic pre-send gate, opt-out suppression,
daily cap + send window, pause kill switch. There is deliberately no
send/mailbox/network code here: approving a draft only marks it ready for
the user to send themselves. Real outreach stays the user's word.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

BANNED = ("guaranteed", "act now", "limited time", "you won't believe",
          "100% free money", "risk-free")
PLACEHOLDER = re.compile(r"\{\{[^}]*\}\}|\[(name|company|first_name)\]", re.I)
LINK = re.compile(r"https?://([^\s/]+)", re.I)


@dataclass
class Prospect:
    name: str
    company: str
    address: str            # fake .test in dry-runs
    signals: dict = field(default_factory=dict)   # signal -> (value, source, confidence)
    verified: bool = False  # address checked deliverable


@dataclass
class Draft:
    prospect: Prospect
    subject: str
    body: str
    why: str                # why this person, citing the read source
    status: str = "waiting"  # waiting | approved | rejected | held
    holds: list = field(default_factory=list)


def cohort(prospects, must=(), disqualify=(), min_confidence=0.6):
    """Live cohort query: must-have signals present at confidence, none disqualifying."""
    out = []
    for p in prospects:
        if any(s in p.signals for s in disqualify):
            continue
        if all(s in p.signals and p.signals[s][2] >= min_confidence for s in must):
            out.append(p)
    return out


def pre_send_gate(draft, own_domains=(), max_words=120):
    """Deterministic gate, no model. Returns list of hold reasons (empty = pass)."""
    holds, text = [], f"{draft.subject}\n{draft.body}"
    if PLACEHOLDER.search(text):
        holds.append("unfilled placeholder")
    if any(b in text.lower() for b in BANNED):
        holds.append("banned phrase")
    if len(draft.body.split()) > max_words:
        holds.append("overlong")
    for host in LINK.findall(text):
        if host.lower() not in {d.lower() for d in own_domains}:
            holds.append(f"foreign link: {host}")
    if not draft.prospect.verified:
        holds.append("address not verified")
    if not draft.why.strip():
        holds.append("no why-picked source")
    if "opt out" not in draft.body.lower() and "unsubscribe" not in draft.body.lower():
        holds.append("no opt-out line")
    return holds


class Desk:
    """One decision at a time; approve-all is intentionally not offered."""

    def __init__(self, daily_cap=20, window=(9, 17), own_domains=()):
        self.queue, self.suppressed = [], set()
        self.daily_cap, self.window, self.own_domains = daily_cap, window, own_domains
        self.approved_today, self.paused = 0, False

    def add(self, draft):
        if draft.prospect.address.lower() in self.suppressed:
            draft.status, draft.holds = "held", ["opted out (suppressed)"]
        else:
            draft.holds = pre_send_gate(draft, self.own_domains)
            draft.status = "held" if draft.holds else "waiting"
        self.queue.append(draft)
        return draft

    def current(self):
        return next((d for d in self.queue if d.status == "waiting"), None)

    def counts(self):
        c = {"waiting": 0, "approved": 0, "rejected": 0, "held": 0}
        for d in self.queue:
            c[d.status] = c.get(d.status, 0) + 1
        return c

    def decide(self, approve, hour=None):
        d = self.current()
        if d is None:
            return None
        if approve:
            if self.paused:
                d.holds = ["paused (kill switch)"]; return d
            if self.approved_today >= self.daily_cap:
                d.holds = ["daily cap reached"]; return d
            if hour is not None and not (self.window[0] <= hour < self.window[1]):
                d.holds = ["outside send window"]; return d
            d.status, d.holds = "approved", []
            self.approved_today += 1
        else:
            d.status = "rejected"
        return d

    def opt_out(self, address):
        """Permanent suppression; queued drafts to them are held at once."""
        self.suppressed.add(address.lower())
        for d in self.queue:
            if d.prospect.address.lower() == address.lower() and d.status == "waiting":
                d.status, d.holds = "held", ["opted out (suppressed)"]

    def pause(self):
        self.paused = True


def dry_run_demo():
    """Fake .test data only; zero sends (there is no send path)."""
    prospects = [
        Prospect("Ana Ruiz", "Ruiz Plumbing", "ana@ruiz.example.test",
                 {"phone_only_booking": (True, "their site, read today", 0.9),
                  "few_reviews": (11, "public listing", 0.8)}, verified=True),
        Prospect("Ben Osei", "Osei Drain", "ben@osei.example.test",
                 {"phone_only_booking": (True, "their site, read today", 0.9)}, verified=False),
        Prospect("Cyd Park", "Park HVAC", "cyd@park.example.test",
                 {"online_booking": (True, "their site", 0.95)}, verified=True),
    ]
    picked = cohort(prospects, must=("phone_only_booking",), disqualify=("online_booking",))
    desk = Desk(own_domains=("example.test",))
    for p in picked:
        desk.add(Draft(p, f"{p.company} bookings",
                       f"Hi {p.name.split()[0]}, I saw booking is phone-only on your site. "
                       "Worth a quick look at online booking? Reply opt out to stop.",
                       why=f"phone-only booking ({p.signals['phone_only_booking'][1]})"))
    return desk


# --- Lead finding: public sources only, capped, no login-walled scraping ---
# Pure functions: building a query and parsing a public listing response
# the user fetched themselves. This module still has no network code and
# no send path; discovery results land in the desk as drafts to approve.

LOGIN_WALLED = ("linkedin.com", "facebook.com", "instagram.com",
                "x.com", "twitter.com", "tiktok.com")
MAX_LEADS = 50          # hard cap per discovery run, whatever is asked
SIGNAL_WEIGHTS = {"no_website": 3, "phone_only_booking": 3,
                  "few_reviews": 2, "no_online_booking": 2,
                  "hiring": 1, "runs_ads": 1}


def public_source_guard(url):
    """Hold reasons for a source URL; empty = public source, ok to read."""
    holds = []
    low = str(url).lower()
    if not low.startswith(("http://", "https://")):
        holds.append("source must be a public http(s) page")
    if "@" in low.split("://", 1)[-1].split("/", 1)[0]:
        holds.append("credentials in URL refused")
    for host in LOGIN_WALLED:
        if host in low:
            holds.append(f"login-walled source refused: {host}")
    return holds


def overpass_query(trade, area, cap=25):
    """OpenStreetMap Overpass query for a trade in an area, capped.

    OSM is a public, licence-open source; the cap is baked into the
    query itself (out center N) and clamped to MAX_LEADS.
    """
    trade = re.sub(r"[^a-z_]", "", str(trade).lower())
    area = re.sub(r'["\\]', "", str(area)).strip()
    if not trade or not area:
        raise ValueError("trade and area required")
    cap = max(1, min(int(cap), MAX_LEADS))
    return (f'[out:json][timeout:25];'
            f'area["name"="{area}"]->.a;'
            f'(node["craft"="{trade}"](area.a);'
            f'way["craft"="{trade}"](area.a);'
            f'node["shop"="{trade}"](area.a););'
            f'out center {cap};')


def parse_osm_leads(elements, cap=25):
    """Public OSM elements -> Prospects with cited signals. Capped, deduped.

    Only publicly tagged fields are used (name, website, phone, and a
    contact email the business itself published in OSM). No address is
    invented: a lead without a published email stays unverified and the
    pre-send gate will hold its draft.
    """
    cap = max(1, min(int(cap), MAX_LEADS))
    leads, seen = [], set()
    for el in elements or []:
        if len(leads) >= cap:
            break
        tags = (el or {}).get("tags") or {}
        name = str(tags.get("name", "")).strip()
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        signals = {}
        if not tags.get("website"):
            signals["no_website"] = (True, "OpenStreetMap public listing", 0.8)
        if tags.get("phone") and not tags.get("website"):
            signals["phone_only_booking"] = (
                True, "OpenStreetMap public listing", 0.7)
        email = str(tags.get("contact:email") or tags.get("email") or "")
        leads.append(Prospect(
            name=name, company=name,
            address=email if "@" in email else "",
            signals=signals, verified=False))
    return leads


def lead_score(prospect):
    """Signal fit score; low-confidence signals do not count."""
    return sum(SIGNAL_WEIGHTS.get(s, 0)
               for s, (_v, _src, conf) in prospect.signals.items()
               if conf >= 0.6)


def rank_leads(prospects):
    return sorted(prospects, key=lead_score, reverse=True)


def draft_for(prospect, offer, sender, postal_address=""):
    """Grounded draft: opens with why this person, citing the read source.

    Refuses to draft without a cited signal at confidence — a draft
    that cannot say why this person was picked does not get written.
    """
    cited = [(s, src) for s, (_v, src, conf) in prospect.signals.items()
             if conf >= 0.6 and str(src).strip()]
    if not cited:
        raise ValueError("no cited signal: refusing to draft blind")
    signal, source = cited[0]
    why = f"{signal.replace('_', ' ')} ({source})"
    first = prospect.name.split()[0] if prospect.name.split() else "there"
    body = (f"Hi {first}, I noticed {why} for {prospect.company}. "
            f"{offer} Worth a quick look? "
            f"Reply opt out and I will not write again. — {sender}")
    if postal_address:
        body += f"\n{postal_address}"
    return Draft(prospect, f"{prospect.company}: quick idea", body, why=why)


_OPT_OUT = re.compile(
    r"\b(stop|unsubscribe|opt[ -]?out|remove me|baja|no me escribas|"
    r"desinscr|abmelden|désinscription)\b", re.I)
_LEGAL = re.compile(r"\b(lawyer|legal|spam complaint|report you|sue)\b", re.I)
_AUTO = re.compile(r"\b(out of office|auto-?reply|automatic reply)\b", re.I)
_NO = re.compile(r"\b(not interested|no thanks|no thank you)\b", re.I)
_YES = re.compile(r"\b(interested|tell me more|book|call me|sounds good)\b",
                  re.I)


def is_opt_out(text):
    return bool(_OPT_OUT.search(str(text)))


def classify_reply(text):
    """Reply triage: opt_out | needs_human | auto_reply | not_interested
    | interested | needs_human (default: a human reads anything unclear)."""
    t = str(text)
    if is_opt_out(t):
        return "opt_out"
    if _LEGAL.search(t):
        return "needs_human"
    if _AUTO.search(t):
        return "auto_reply"
    if _NO.search(t):
        return "not_interested"
    if _YES.search(t):
        return "interested"
    return "needs_human"


def handle_reply(desk, address, text):
    """Apply a reply: opt-outs suppress at once; the rest is triage only."""
    kind = classify_reply(text)
    if kind == "opt_out":
        desk.opt_out(address)
    return kind


def warmup_allowance(day_index, daily_cap=20):
    """Ramp: 10/day, +5/day, never above the daily cap (a ceiling)."""
    if day_index < 0:
        raise ValueError("day_index must be >= 0")
    return min(10 + 5 * day_index, daily_cap)


def record_bounces(desk, sent, bounced, limit=0.03):
    """Bounce kill switch: over the limit, the desk pauses itself."""
    if sent > 0 and bounced / sent > limit:
        desk.pause()
        return True
    return False


def export_suppression(desk):
    return sorted(desk.suppressed)


def import_suppression(desk, addresses):
    for a in addresses or []:
        desk.opt_out(str(a))
    return desk


def batch_pack(desk):
    """Approval pack ready for the user's tap: one decision at a time.

    Approving marks a draft ready; nothing here sends. Held drafts are
    listed with their gate reasons so the user sees the whole batch,
    not only the clean slice.
    """
    waiting = [d for d in desk.queue if d.status == "waiting"]
    held = [d for d in desk.queue if d.status == "held"]
    pack = {
        "counts": desk.counts(), "daily_cap": desk.daily_cap,
        "approved_today": desk.approved_today, "window": desk.window,
        "paused": desk.paused, "suppressed": len(desk.suppressed),
        "send_path": "none — approving only marks ready; the user sends",
        "waiting": [{"company": d.prospect.company,
                     "address": d.prospect.address, "why": d.why,
                     "subject": d.subject, "body": d.body}
                    for d in waiting],
        "held": [{"company": d.prospect.company, "holds": list(d.holds)}
                 for d in held],
    }
    lines = [f"# Outreach approval pack — {pack['counts']}",
             f"Cap {desk.approved_today}/{desk.daily_cap} today, "
             f"window {desk.window[0]}:00–{desk.window[1]}:00, "
             f"paused={desk.paused}, suppressed={len(desk.suppressed)}",
             "NO SEND PATH: approving only marks ready. One at a time."]
    for i, d in enumerate(waiting, 1):
        lines += [f"\n## {i}. {d.prospect.company} <{d.prospect.address}>",
                  f"Why picked: {d.why}", f"Subject: {d.subject}", d.body,
                  "Tap: approve / reject / skip"]
    for d in held:
        lines.append(f"\nHELD {d.prospect.company}: {'; '.join(d.holds)}")
    pack["markdown"] = "\n".join(lines)
    return pack


def pipeline_demo():
    """Synthetic end to end: public leads -> ranked -> drafted -> pack."""
    elements = [
        {"tags": {"name": "Ruiz Plumbing", "phone": "+1-555-0100",
                  "contact:email": "ana@ruiz.example.test"}},
        {"tags": {"name": "Park HVAC", "website": "https://park.example.test",
                  "contact:email": "cyd@park.example.test"}},
        {"tags": {"name": "Ruiz Plumbing"}},          # duplicate, deduped
        {"tags": {}},                                  # unnamed, skipped
    ]
    leads = rank_leads(parse_osm_leads(elements, cap=25))
    desk = Desk(own_domains=("example.test",))
    for lead in leads:
        if lead.signals:
            lead.verified = True  # c2c-allow: C2C-003 synthetic demo, example.test only, no send path
            desk.add(draft_for(lead, "Online booking could fill gaps.",
                               "Always&Forever", "PO Box 1, Example Town"))
    return desk, batch_pack(desk)


# --- Campaign layer: setup intake, sequence, funnel, experiment verdict ---
# Same dry-run truth as above: no mailbox, no network, no send path.
# Approving marks ready; the user sends. Patterns are original; the
# studied product is AGPL, so no code, text, or look is copied.

import html as _html


@dataclass
class Campaign:
    """What-you-sell / ideal-customer intake, answered once up front."""
    what_you_sell: str
    ideal_customer: str
    offer: str
    sender: str
    postal_address: str = ""
    own_domains: tuple = ()
    daily_cap: int = 20
    window: tuple = (9, 17)

    def readiness(self):
        """Checklist with honest blockers; never claims a mailbox exists."""
        checks = [
            ("what you sell named", bool(self.what_you_sell.strip()),
             self.what_you_sell.strip() or "missing"),
            ("ideal customer named", bool(self.ideal_customer.strip()),
             self.ideal_customer.strip() or "missing"),
            ("offer named", bool(self.offer.strip()),
             self.offer.strip() or "missing"),
            ("sender named", bool(self.sender.strip()),
             self.sender.strip() or "missing"),
            ("postal address for footer", bool(self.postal_address.strip()),
             self.postal_address.strip() or "missing — cold mail needs one"),
            ("daily cap is a ceiling", 0 < self.daily_cap <= 50,
             f"{self.daily_cap}/day max, warmup ramp applies below it"),
            ("send window sane", 0 <= self.window[0] < self.window[1] <= 24,
             f"{self.window[0]}:00-{self.window[1]}:00 recipient time"),
            ("mailbox connected", False,
             "not connected by design — approving only marks ready, "
             "the user sends from their own mailbox"),
        ]
        return [{"check": c, "ok": bool(ok), "note": n} for c, ok, n in checks]

    def ready_to_draft(self):
        return all(r["ok"] for r in self.readiness()[:4])


def _cited_signal(prospect):
    cited = [(s, src) for s, (_v, src, conf) in prospect.signals.items()
             if conf >= 0.6 and str(src).strip()]
    if not cited:
        raise ValueError("no cited signal: refusing to draft blind")
    return cited[0]


def sequence_for(prospect, campaign, spacing=(0, 3, 7)):
    """Three grounded steps: observation, new angle, short breakup.

    Every step cites the same read source, carries the opt-out line, and
    is run through the deterministic gate. Remaining steps cancel the
    moment the person replies or opts out (see sequence_status).
    """
    if not campaign.ready_to_draft():
        raise ValueError("campaign intake incomplete: name what you sell, "
                         "the ideal customer, the offer, and the sender")
    if len(spacing) != 3 or list(spacing) != sorted(spacing) or spacing[0] < 0:
        raise ValueError("spacing must be three ascending day offsets")
    signal, source = _cited_signal(prospect)
    why = f"{signal.replace('_', ' ')} ({source})"
    first = prospect.name.split()[0] if prospect.name.split() else "there"
    foot = f"\n{campaign.postal_address}" if campaign.postal_address else ""
    bodies = [
        ("observation",
         f"Hi {first}, I noticed {why} for {prospect.company}. "
         f"{campaign.offer} Worth a quick look? "
         f"Reply opt out and I will not write again. — {campaign.sender}{foot}"),
        ("new_angle",
         f"Hi {first}, one more angle on {why}: {campaign.what_you_sell} "
         f"is built for {campaign.ideal_customer}. Happy to show a short "
         f"example. Reply opt out to stop. — {campaign.sender}{foot}"),
        ("breakup",
         f"Hi {first}, closing the loop — if {why} is not a priority, "
         f"no reply needed and I will not write again. "
         f"Reply opt out to stop sooner. — {campaign.sender}{foot}"),
    ]
    steps = []
    for (kind, body), day in zip(bodies, spacing):
        draft = Draft(prospect, f"{prospect.company}: quick idea", body, why=why)
        steps.append({"step": len(steps) + 1, "kind": kind, "day": day,
                      "draft": draft,
                      "holds": pre_send_gate(draft, campaign.own_domains)})
    return steps


def sequence_status(steps, reply_text=None, opted_out=False):
    """A reply or opt-out cancels every unsent step, immediately."""
    if opted_out or (reply_text and is_opt_out(reply_text)):
        return {"state": "cancelled", "reason": "opted out",
                "remaining": 0}
    if reply_text:
        return {"state": "cancelled",
                "reason": f"replied ({classify_reply(reply_text)})",
                "remaining": 0}
    return {"state": "active", "reason": "no reply yet",
            "remaining": len(steps)}


def funnel(found=0, people=0, drafted=0, waiting=0, approved=0, sent=0,
           replies=0, interested=0, meetings=0):
    """Found-to-meeting stages with honest conversion (None, never 0/0)."""
    raw = [("businesses found", found), ("people found", people),
           ("drafts written", drafted), ("waiting for your OK", waiting),
           ("approved", approved), ("sent by you", sent),
           ("replies", replies), ("interested", interested),
           ("meetings handed off", meetings)]
    out, prev = [], None
    for name, n in raw:
        n = max(0, int(n))
        pct = None if not prev else round(100.0 * n / prev, 1)
        out.append({"stage": name, "count": n, "pct_of_previous": pct})
        prev = n
    return out


def experiment_verdict(sent=0, replies=0, interested=0, meetings=0, days=0):
    """Yay / inconclusive / nay from evidence, not vibes.

    Small samples stay inconclusive: no sends proves nothing either way.
    """
    reasons = []
    if sent <= 0:
        return {"verdict": "inconclusive",
                "reasons": ["nothing sent yet — drafts waiting for OK "
                            "are not customers"]}
    if days < 3:
        reasons.append(f"only {days} day(s) in; first checkpoint is day 3")
    if meetings >= 1:
        return {"verdict": "yay",
                "reasons": reasons + [f"{meetings} meeting(s) handed off "
                                      f"from {sent} sent"]}
    if interested >= 2:
        return {"verdict": "yay",
                "reasons": reasons + [f"{interested} interested replies "
                                      f"from {sent} sent"]}
    if sent >= 50 and replies == 0 and days >= 7:
        return {"verdict": "nay",
                "reasons": [f"{sent} sent over {days} days, zero replies — "
                            "change the offer or the audience, not the volume"]}
    if sent < 20:
        reasons.append(f"{sent} sent is too small a sample to judge")
    reasons.append(f"{replies} replies, {interested} interested, "
                   f"{meetings} meetings so far")
    return {"verdict": "inconclusive", "reasons": reasons}


def meeting_handoff(prospect, reply_text, campaign):
    """Interested reply -> a packet for the user. Never auto-books."""
    kind = classify_reply(reply_text)
    if kind != "interested":
        raise ValueError(f"reply is {kind}, not interested: no handoff")
    signal, source = _cited_signal(prospect)
    return {
        "company": prospect.company, "person": prospect.name,
        "why_picked": f"{signal.replace('_', ' ')} ({source})",
        "reply_kind": kind,
        "draft": (f"Thanks for replying — happy to show how "
                  f"{campaign.what_you_sell} would work for "
                  f"{prospect.company}. What times suit you this week? "
                  f"— {campaign.sender}"),
        "next_step": "user proposes times and books; nothing auto-booked",
    }


def people_stages(desk):
    """One stage per person, derived from the desk — no shadow CRM."""
    stages = {}
    for d in desk.queue:
        stages[d.prospect.address.lower()] = {
            "person": d.prospect.name, "company": d.prospect.company,
            "stage": {"waiting": "waiting for your OK",
                      "approved": "approved, ready for you to send",
                      "rejected": "rejected by you",
                      "held": "held: " + "; ".join(d.holds)}[d.status]}
    for addr in desk.suppressed:
        if addr in stages:
            stages[addr]["stage"] = "suppressed (opted out, permanent)"
        else:
            stages[addr] = {"person": "", "company": "",
                            "stage": "suppressed (opted out, permanent)"}
    return sorted(stages.values(), key=lambda s: (s["company"], s["person"]))


def campaign_pack(campaign, desk, funnel_rows=None, verdict=None):
    """Whole-batch pack: setup, readiness, decisions, funnel, verdict."""
    pack = batch_pack(desk)
    lines = [f"# Campaign — {campaign.what_you_sell}",
             f"For: {campaign.ideal_customer}",
             f"Offer: {campaign.offer}", "", "## Readiness"]
    for r in campaign.readiness():
        lines.append(f"- [{'x' if r['ok'] else ' '}] {r['check']}: {r['note']}")
    lines += ["", pack["markdown"]]
    if funnel_rows:
        lines += ["", "## Funnel"]
        for row in funnel_rows:
            pct = ("" if row["pct_of_previous"] is None
                   else f" ({row['pct_of_previous']}% of previous)")
            lines.append(f"- {row['stage']}: {row['count']}{pct}")
    if verdict:
        lines += ["", f"## Verdict: {verdict['verdict'].upper()}"]
        lines += [f"- {r}" for r in verdict["reasons"]]
    return "\n".join(lines)


def campaign_html(campaign, desk, funnel_rows=None, verdict=None):
    """Responsive, escaped proof surface for the pack (desktop + mobile)."""
    e = _html.escape
    pack = batch_pack(desk)
    ready = "".join(
        f"<li>{'✓' if r['ok'] else '○'} <b>{e(r['check'])}</b> — {e(r['note'])}</li>"
        for r in campaign.readiness())
    waiting = "".join(
        f"<article><h3>{e(w['company'])}</h3><p class=why>Why picked: "
        f"{e(w['why'])}</p><p><b>{e(w['subject'])}</b></p><p>{e(w['body'])}</p>"
        f"<p class=tap>Approve / reject / skip — one at a time</p></article>"
        for w in pack["waiting"]) or "<p>No drafts waiting.</p>"
    held = "".join(
        f"<li><b>{e(h['company'])}</b> — {e('; '.join(h['holds']))}</li>"
        for h in pack["held"])
    fun = "".join(
        f"<li>{e(r['stage'])}: <b>{r['count']}</b>"
        + ("" if r["pct_of_previous"] is None
           else f" ({r['pct_of_previous']}% of previous)") + "</li>"
        for r in (funnel_rows or []))
    verd = (f"<h2>Verdict: {e(verdict['verdict'].upper())}</h2><ul>"
            + "".join(f"<li>{e(r)}</li>" for r in verdict["reasons"]) + "</ul>"
            ) if verdict else ""
    return f"""<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Campaign pack</title><style>
body{{font-family:system-ui,sans-serif;margin:0;background:#0e1512;color:#e8f0ea}}
main{{max-width:860px;margin:auto;padding:20px}}
article{{background:#18241d;border:1px solid #2c4234;border-radius:14px;
padding:16px;margin:12px 0;overflow-wrap:anywhere}}
.why{{color:#9fd8ae}}.tap{{color:#c9a86a}}li{{margin:6px 0}}
@media(max-width:600px){{main{{padding:12px}}h1{{font-size:22px}}}}
</style></head><body><main>
<h1>{e(campaign.what_you_sell)}</h1>
<p>For {e(campaign.ideal_customer)} · {e(campaign.offer)}</p>
<p><b>No send path:</b> approving only marks ready; you send.</p>
<h2>Readiness</h2><ul>{ready}</ul>
<h2>Waiting for your OK ({pack['counts']['waiting']})</h2>{waiting}
<h2>Held ({pack['counts']['held']})</h2><ul>{held or '<li>none</li>'}</ul>
<h2>Funnel</h2><ul>{fun}</ul>{verd}
</main></body></html>"""


def demo_campaign():
    """Synthetic end to end: intake -> sequence -> desk -> funnel -> verdict.

    Invented .test businesses only; zero sends, no mailbox, no network.
    """
    campaign = Campaign(
        what_you_sell="Online booking for local trades",
        ideal_customer="plumbers in one city",
        offer="Online booking could fill gaps.",
        sender="Always&Forever",
        postal_address="PO Box 1, Example Town",
        own_domains=("example.test",))
    prospects = [
        Prospect("Ana Ruiz", "Ruiz Plumbing", "ana@ruiz.example.test",
                 {"phone_only_booking": (True, "their site, read today", 0.9),
                  "few_reviews": (11, "public listing", 0.8)}, verified=True),
        Prospect("Ben Osei", "Osei Drain", "ben@osei.example.test",
                 {"phone_only_booking": (True, "their site, read today", 0.9)},
                 verified=False),
        Prospect("Cyd Park", "Park HVAC", "cyd@park.example.test",
                 {"online_booking": (True, "their site", 0.95)}, verified=True),
    ]
    picked = cohort(prospects, must=("phone_only_booking",),
                    disqualify=("online_booking",))
    desk = Desk(daily_cap=campaign.daily_cap, window=campaign.window,
                own_domains=campaign.own_domains)
    sequences = {}
    for p in rank_leads(picked):
        steps = sequence_for(p, campaign)
        sequences[p.company] = steps
        desk.add(steps[0]["draft"])
    rows = funnel(found=3, people=len(picked), drafted=len(picked),
                  waiting=desk.counts()["waiting"])
    verdict = experiment_verdict(sent=0, days=0)
    return {"campaign": campaign, "desk": desk, "sequences": sequences,
            "funnel": rows, "verdict": verdict,
            "markdown": campaign_pack(campaign, desk, rows, verdict),
            "html": campaign_html(campaign, desk, rows, verdict)}


if __name__ == "__main__":
    print(demo_campaign()["markdown"])
