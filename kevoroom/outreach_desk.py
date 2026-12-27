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
            lead.verified = True    # demo only: pretend address checked
            desk.add(draft_for(lead, "Online booking could fill gaps.",
                               "Always&Forever", "PO Box 1, Example Town"))
    return desk, batch_pack(desk)
