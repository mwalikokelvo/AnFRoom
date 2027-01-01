"""Errand bots that ACT: link inbox/watches, refunds, timed stop/cancel.

User rule Dec 20: automation can act, preapprove once per errand type,
no approval drip. Kept hard: truthful facts only, stop/cancel/pause
only (never buy/upgrade), caps, unknown outcome never blindly retried,
done only when the service itself proves it. External sends/clicks are
adapters the runner supplies (browser/email/cron) -- this core decides,
records, and executes through them instead of only queueing digests.
"""
import copy, hashlib, json, re, threading, time
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse

TRACKING = {"igsh","igshid","utm_source","utm_medium","utm_campaign",
            "si","feature","cnvx","bqrl"}
LANES = ("link", "refund", "timed")

def clean_url(u):
    p = urlparse(u.strip())
    if p.scheme not in ("http", "https") or not p.netloc:
        raise ValueError("need http(s) link")
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
         if k.lower() not in TRACKING]
    host = p.hostname or ""
    if ":" in host: host = f"[{host}]"  # userinfo never stored
    netloc = host + (f":{p.port}" if p.port else "")
    path = p.path or "/"
    if any(k in host for k in ("instagram", "tiktok", "youtube", "youtu.be", "github")):
        path = path.rstrip("/") or "/"  # these treat /x and /x/ as one
    return urlunparse((p.scheme, netloc, path, p.params, urlencode(q), p.fragment))

def source_kind(u):
    h = urlparse(u).netloc.lower()
    for k, v in [("instagram","instagram"),("tiktok","tiktok"),
                 ("youtube","youtube"),("youtu.be","youtube"),
                 ("github","github")]:
        if k in h: return v
    return "web"

class Store:
    def __init__(self, path):
        self.p = Path(path)
        raw = self.p.read_bytes() if self.p.exists() else None
        self.d = json.loads(raw) if raw else {}
        self.d.setdefault("cards", []); self.d.setdefault("preapprovals", {})
        self._seen = hashlib.sha256(raw).hexdigest() if raw else None
        self._depth = 0; self._rlock = threading.RLock()
    def _disk(self):
        return hashlib.sha256(self.p.read_bytes()).hexdigest() if self.p.exists() else None
    def refresh(self):  # another runner wrote since we loaded: take its truth
        if self._disk() != self._seen and self.p.exists():
            self.d = json.loads(self.p.read_text()); self._seen = self._disk()
    @contextmanager
    def locked(self, blocking=True):
        """Interprocess lock + fresh read; reentrant per thread.

        Every mutation and the runner go through here, so a stale
        instance can neither delete another writer's cards nor send
        a card another runner already claimed. The OS lock dies with
        its process: a crash leaves no stale lock.
        """
        if not self._rlock.acquire(blocking=blocking):  # another thread owns it
            yield False; return
        if self._depth:  # same thread, nested
            self._depth += 1
            try: yield True
            finally: self._depth -= 1; self._rlock.release()
            return
        self.p.parent.mkdir(parents=True, exist_ok=True)
        f = open(self.p.with_suffix(self.p.suffix + ".lock"), "a+b")
        try:
            try:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
            except ImportError:
                import msvcrt; f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
        except OSError:
            f.close(); self._rlock.release(); yield False; return
        self._depth = 1; self.refresh()
        try: yield True
        finally: self._depth = 0; f.close(); self._rlock.release()
    def save(self):
        self.p.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.p.with_suffix(self.p.suffix + ".tmp")
        tmp.write_text(json.dumps(self.d, indent=2)); tmp.replace(self.p)
        self._seen = self._disk()
    def add(self, card):
        for c in self.d["cards"]:
            if c["key"] == card["key"] and c["status"] not in ("done","cancelled"):
                return c, False
        base, n = card["id"], 2
        while any(c["id"] == card["id"] for c in self.d["cards"]):
            card["id"] = f"{base}-{n}"; n += 1
        self.d["cards"].append(card); self.save(); return card, True
    def get(self, i): return next(c for c in self.d["cards"] if c["id"] == i)

def _serialized(fn):
    @wraps(fn)
    def w(store, *a, **k):
        with store.locked() as held:
            if not held: raise RuntimeError("errand store locked; retry")
            card = a[0] if a else k.get("c")
            if isinstance(card, dict) and "id" in card:
                try:
                    fresh = store.get(card["id"])  # fresh card, not stale
                    if a: a = (fresh,) + a[1:]
                    else: k["c"] = fresh
                except StopIteration: pass
            return fn(store, *a, **k)
    return w

@_serialized
def preapprove(store, lane, by="user"):
    """One yes per errand type; that lane then runs alone. Revocable."""
    if lane not in LANES: raise ValueError(f"lane must be one of {LANES}")
    store.d["preapprovals"][lane] = {"by": by, "at": int(time.time())}
    for c in store.d["cards"]:  # the lane yes covers cards already waiting
        if c["lane"] == lane and c["status"] in (
                "awaiting_approval", "awaiting_preapproval") and not (
                # escalation wording is never auto-approved unseen
                lane == "refund" and c.get("sends", 0) >= 2):
            c["status"] = "approved"; c["approved_by"] = "preapproval:" + lane
            if lane == "refund" and not c.get("next_check"):
                c["next_check"] = int(time.time())
    store.save(); return store.d["preapprovals"][lane]

@_serialized
def revoke_preapproval(store, lane):
    store.d["preapprovals"].pop(lane, None); store.save()

def _card(store, lane, key, title, **kw):
    c = {"id": hashlib.sha256(key.encode()).hexdigest()[:12], "key": key,
         "lane": lane, "title": title, "status": "new",
         "created": int(time.time()), "history": [], "facts": {}, **kw}
    if lane in store.d["preapprovals"]:
        c["status"] = "approved"; c["approved_by"] = "preapproval:" + lane
    return c

@_serialized
def link_card(store, url=None, file=None, why="", watch=None, interval_h=24):
    if not url and not file: raise ValueError("link or file")
    file = str(file) if file else None
    u = clean_url(url) if url else None
    key = "link:" + (u or hashlib.sha256(Path(file).read_bytes()).hexdigest())
    c = _card(store, "link", key, why or (u or Path(file).name), url=u,
        file=file, why=why, source=source_kind(u) if u else "file",
        route="dissect_file" if file else
              ("public_fetch_then_ask_file_if_walled"
               if source_kind(u) in ("instagram","tiktok") else "fetch"),
        watch=watch, interval_h=interval_h,
        next_check=int(time.time()),  # run once now; watches then recur
        last_value=None)
    c, new = store.add(c)
    if watch and not new:  # one watch per link; latest request wins, never dropped
        c["watch"] = watch; c["interval_h"] = interval_h
        c["next_check"] = c.get("next_check") or int(time.time()); store.save()
    return c, new

def due(store, now=None):
    now = now or int(time.time())
    return [c for c in store.d["cards"]
            if c.get("next_check") and c["next_check"] <= now
            and c["status"] not in ("done","cancelled","unknown","in_flight",
                                    "awaiting_approval","awaiting_preapproval")]

@_serialized
def record_check(store, c, value, now=None):
    now = now or int(time.time()); value = copy.deepcopy(value)
    changed = c.get("last_value") not in (None, value)
    c["history"].append({"at": now, "value": value, "changed": changed})
    c["last_value"] = value
    if c.get("watch"):
        c["next_check"] = now + c.get("interval_h", 24)*3600
        c["status"] = "watching"
    else:
        c["next_check"] = None; c["status"] = "done"
    store.save(); return changed

@_serialized
def refund_card(store, merchant, what_happened, evidence,
                ask="refund or replacement", order_ref=""):
    if not all([merchant, what_happened, evidence]):
        raise ValueError("merchant, true facts, evidence required - nothing invented")
    c = _card(store, "refund", f"refund:{merchant}:{order_ref or what_happened}",
        f"{merchant} refund",
        facts={"merchant": merchant, "what_happened": what_happened,
               "evidence": evidence, "ask": ask, "order_ref": order_ref},
        sends=0, max_sends=3, next_check=None)
    c["draft"] = refund_draft(c)
    if c["status"] == "approved":
        c["next_check"] = int(time.time())  # preapproved: acts now
    else:
        c["status"] = "awaiting_approval"
    return store.add(c)

def refund_draft(c):
    f = c["facts"]
    return (f"Subject: Help with my order{f' {f['order_ref']}' if f['order_ref'] else ''}"
            f" - {f['merchant']}\n\nHello, {f['what_happened']} "
            f"Evidence attached: {f['evidence']}. Could you please make "
            f"this right with a {f['ask']}? Thank you.")

@_serialized
def approve(store, c, by="user"):
    if c["lane"] == "refund" and c.get("sends", 0) >= c.get("max_sends", 3):
        raise PermissionError("follow-up cap reached; human decides")
    c["status"] = "approved"; c["approved_by"] = by
    if c["lane"] == "refund" and not c.get("next_check"):
        c["next_check"] = int(time.time())
    store.save(); return c

@_serialized
def mark_sent(store, c, receipt, now=None):
    if c["status"] not in ("approved", "waiting_reply", "in_flight"):
        raise PermissionError("no send without approval or preapproval")
    if c["sends"] >= c["max_sends"]:
        raise PermissionError("follow-up cap reached; human decides")
    now = now or int(time.time()); c["sends"] += 1
    c["status"] = "waiting_reply"
    c["history"].append({"at": now, "sent": receipt})
    c["next_check"] = now + 3*86400 if c["sends"] < c["max_sends"] else None
    store.save(); return c

@_serialized
def timed_card(store, service, action, at, verify_text, account_hint=""):
    if action not in ("stop", "cancel", "pause"):
        raise ValueError("stop/cancel/pause only; never buy/upgrade")
    if not (verify_text or "").strip():
        raise ValueError("verify_text required: the service's own proof")
    c = _card(store, "timed", f"timed:{service}:{account_hint}:{action}:{at}",
        f"{action} {service}",
        facts={"service": service, "action": action,
               "verify_text": verify_text, "account_hint": account_hint},
        next_check=int(at), interval_h=0)
    if c["status"] != "approved": c["status"] = "awaiting_preapproval"
    return store.add(c)

@_serialized
def finish(store, c, observed, now=None):
    """Done only on the service's own unnegated, account-scoped proof.

    Blank expected/observed text, a negated match ("not cancelled"),
    or an observation not naming account_hint (when set) is unknown,
    never done. Adapters must return text that names the account.
    """
    v = c["facts"].get("verify_text", "").strip().lower()
    o = (observed or "").strip().lower()
    hint = c["facts"].get("account_hint", "").strip().lower()
    def unnegated(t):
        i = t.find(v)
        if i < 0: return False
        if re.search(r"(\bnot\b|\bno\b|\bnever\b|\bunable\b|\bfailed\b|\bcannot\b|n't)[^.\n]*$",
                     t[max(0, i - 40):i]): return False
        # negation after the proof ("Cancelled? No, still charging",
        # "Stopping failed") is not proof either
        return not re.search(r"^[^.\n]{0,40}\b(failed|false|still|not|no)\b",
                             t[i + len(v):i + len(v) + 48])
    # with an account, proof must sit in that account's own segment,
    # so "a@x: Active. b@x: Cancelled" never completes a@x
    ok = bool(v and o and (any(hint in seg and unnegated(seg)
                               for seg in re.split(r"\n|;\s*|\.\s+", o))
                           if hint else unnegated(o)))
    observed = observed or ""
    c["status"] = "done" if ok else "unknown"; c["next_check"] = None
    c["history"].append({"at": now or int(time.time()),
                         "observed": observed[:300], "verified": ok})
    store.save(); return ok

def run_due(store, adapters, now=None):
    """One runner at a time, across processes; a second gets []."""
    with store.locked(blocking=False) as held:
        return _run_due(store, adapters, now) if held else []

def _run_due(store, adapters, now=None):
    """ACT on every due approved errand through runner adapters.

    adapters: {"link": fn(card)->value, "refund": fn(card)->receipt,
               "timed": fn(card)->observed_text}
    An adapter raising or returning nothing = unknown, never retried
    blind; a missing adapter leaves the card due and named.
    """
    now = now or int(time.time()); results = []
    for c in list(due(store, now)):
        fn = adapters.get(c["lane"])
        if fn is None:
            results.append((c["id"], "no_adapter")); continue
        if c["lane"] == "refund" and c["status"] == "waiting_reply":
            # reply timeout: next follow-up needs approval (or live
            # preapproval under the escalation cap), never a blind resend
            c["draft"] = followup_draft(c)
            if "refund" in store.d["preapprovals"] and c.get("sends", 0) < 2:
                c["status"] = "approved"; c["approved_by"] = "preapproval:refund"
            else:
                c["status"] = "awaiting_approval"; c["next_check"] = None
                store.save(); results.append((c["id"], "awaiting_approval"))
                continue
        by = c.get("approved_by", "")
        if by.startswith("preapproval:") and \
                by.split(":", 1)[1] not in store.d["preapprovals"]:
            c["status"] = "awaiting_approval"; store.save()
            results.append((c["id"], "revoked")); continue
        if c["lane"] == "refund" and c.get("sends", 0) >= c.get("max_sends", 3):
            c["next_check"] = None; store.save()
            results.append((c["id"], "capped")); continue
        if c["lane"] in ("refund", "timed"):  # side effects: persist first
            c["status"] = "in_flight"; c["next_check"] = None
            c["history"].append({"at": now, "in_flight": True}); store.save()
        try:
            out = fn(c)
        except Exception as e:  # outcome unknown: stop, do not resend
            c["history"].append({"at": now, "error": str(e)[:300]})
            if c["lane"] == "link" and c.get("watch"):  # read-only: blip, retry
                c["status"] = "watching"
                c["next_check"] = now + c.get("interval_h", 24)*3600
                store.save(); results.append((c["id"], "check_failed")); continue
            c["status"] = "unknown"; c["next_check"] = None
            store.save(); results.append((c["id"], "unknown")); continue
        if c["lane"] == "link":
            if out is None or out == "":  # fetched nothing is not a check
                if c.get("watch"):
                    c["status"] = "watching"
                    c["next_check"] = now + c.get("interval_h", 24)*3600
                    store.save(); results.append((c["id"], "check_failed"))
                else:
                    c["status"] = "unknown"; c["next_check"] = None; store.save()
                    results.append((c["id"], "unknown"))
            else:
                results.append((c["id"], "changed" if record_check(store, c, out, now) else "checked"))
        elif c["lane"] == "refund":
            if not out:
                c["status"] = "unknown"; c["next_check"] = None; store.save()
                results.append((c["id"], "unknown"))
            else:
                mark_sent(store, c, out, now); results.append((c["id"], "sent"))
        else:
            results.append((c["id"], "done" if finish(store, c, out or "", now) else "unknown"))
    return results

# --- adopted Dec 31: address watch, refund replies, session stopper ---
# Patterns only, original code. No platform scraping (terms bar bots):
# clues come from text the owner can see and pastes. No account login
# automation: timed actions run through owner-granted adapters, and
# stopping a session without unplugging can still incur idle fees.

_ADDR = re.compile(
    r"\b\d{1,6}\s+(?:[A-Z][a-zA-Z.'-]+\s+){0,4}"
    r"(?:St|Street|Ave|Avenue|Rd|Road|Dr|Drive|Ln|Lane|Ct|Court|Blvd|"
    r"Boulevard|Way|Pl|Place|Ter|Terrace|Cir|Circle|Hwy|Highway)\b\.?")
_PRICE = re.compile(r"\$\s?([\d,]+(?:\.\d+)?)\s*([kKmM])?\b")

def _money(m):
    v = float(m.group(1).replace(",", ""))
    return v * {"k": 1e3, "m": 1e6}.get((m.group(2) or "").lower(), 1)

def listing_clues(text):
    """Address candidates + prices + beds/baths/sqft from pasted text."""
    t = text or ""
    beds = re.search(r"(\d+(?:\.\d+)?)\s*(?:bed|bd|br)\b", t, re.I)
    baths = re.search(r"(\d+(?:\.\d+)?)\s*(?:bath|ba)\b", t, re.I)
    sqft = re.search(r"([\d,]+)\s*(?:sq\.?\s?ft|sqft|square feet)\b", t, re.I)
    return {
        "addresses": list(dict.fromkeys(
            a.strip() for a in _ADDR.findall(t))),
        "prices": sorted({int(_money(m)) for m in _PRICE.finditer(t)}),
        "beds": float(beds.group(1)) if beds else None,
        "baths": float(baths.group(1)) if baths else None,
        "sqft": int(sqft.group(1).replace(",", "")) if sqft else None,
    }

def address_queries(clues, area=""):
    """Public search queries to identify a listing; never a scrape."""
    qs = [f'"{a}" {area} listing price'.strip() for a in clues["addresses"]]
    if not qs and (clues["beds"] or clues["prices"]):
        bits = [area]
        if clues["beds"]: bits.append(f"{clues['beds']:g} bed")
        if clues["baths"]: bits.append(f"{clues['baths']:g} bath")
        if clues["sqft"]: bits.append(f"{clues['sqft']} sqft")
        if clues["prices"]: bits.append(f"${max(clues['prices']):,}")
        qs.append(" ".join(b for b in bits if b) + " home for sale")
    return qs

@_serialized
def address_watch_card(store, url, pasted_text, area="", interval_h=24):
    """Link-to-address watch: clues + queries now, list-vs-sold later."""
    if interval_h <= 0: raise ValueError("interval_h must be positive")
    clues = listing_clues(pasted_text)
    c, new = link_card(store, url=url, why="address watch",
                       watch="list_vs_sold", interval_h=interval_h)
    # pasted-text only: never schedule a fetch of the platform link
    c["route"] = "pasted_text_only"; c["next_check"] = None
    c["status"] = "watching"
    c["facts"].update({"clues": clues, "area": area,
                       "queries": address_queries(clues, area),
                       "list_price": max(clues["prices"], default=None),
                       "list_price_guessed": not re.search(r"\b(listed|list price|asking)\b", pasted_text or "", re.I),
                       "sold_price": None})
    store.save(); return c, new

@_serialized
def record_sale(store, c, sold_price, now=None):
    """Close a price watch with the list-vs-sold delta as the receipt."""
    if c["lane"] != "link" or c.get("watch") != "list_vs_sold":
        raise ValueError("price-watch cards only")
    if c["status"] != "watching": raise ValueError("sale only on a watching card")
    if not sold_price or sold_price <= 0:
        raise ValueError("sold price must be a positive amount")
    c["facts"]["sold_price"] = int(sold_price)
    lp = c["facts"].get("list_price")
    delta = int(sold_price) - lp if lp else None
    c["history"].append({"at": now or int(time.time()),
                         "sold_price": int(sold_price), "delta": delta})
    c["status"] = "done"; c["next_check"] = None; store.save()
    return {"list_price": lp, "list_price_guessed":
            bool(c["facts"].get("list_price_guessed")),
            "sold_price": int(sold_price), "delta": delta,
            "delta_pct": round(100 * delta / lp, 1) if lp and delta is not None else None}

def followup_draft(c):
    """Next refund follow-up, firmer each round, facts unchanged."""
    f, n = c["facts"], c.get("sends", 0)
    tone = ["Following up on my message below.",
            "Following up again — this is still unresolved.",
            "Final follow-up before I ask my bank / a regulator to help."]
    return (f"Subject: Re: Help with my order"
            f"{' ' + f['order_ref'] if f['order_ref'] else ''} - {f['merchant']}\n\n"
            f"Hello, {tone[min(n, 2)]} {f['what_happened']} "
            f"Evidence attached: {f['evidence']}. Could you please make "
            f"this right with a {f['ask']}? Thank you.")

@_serialized
def record_reply(store, c, reply_text, now=None):
    """Record a merchant reply; close only on their own confirmation.

    A voucher/code or explicit refund confirmation closes the case and
    is saved as the receipt. Anything else schedules the next follow-up
    draft, which still needs approval/preapproval before it sends.
    """
    if c["lane"] != "refund": raise ValueError("refund cards only")
    if c["status"] != "waiting_reply":
        raise ValueError("reply only after a send, never on a closed case")
    t = (reply_text or "").strip()
    if not t: raise ValueError("empty reply is not a reply")
    now = now or int(time.time())
    codes = re.findall(r"\b[A-Z0-9]{4,}-[A-Z0-9]{4,}(?:-[A-Z0-9]+)?\b", t)
    denied = bool(re.search(
        r"\b(denied|declined|cannot|can't|unable|not eligible|no (?:refund|replacement|voucher|credit|free)|"
        r"not (?:offer|provide|issue)|won't|will not|not yet|in error|reversed|pending|under review|mistake|mistakenly|accidental(?:ly)?|erroneous(?:ly)?|inadvertent(?:ly)?|unintentional(?:ly)?|wrongly|by accident|"
        r"not|never)\b|n't|\?\s*(?:no|not)\b|\bif\b[^.]{0,60}\bwould\b", t, re.I))
    # a question is not a confirmation ("Have you been refunded?")
    interrogative = any("?" in seg for seg in re.split(r"(?<=[.!])\s+", t)
                        if re.search(r"refund|voucher|credit|replacement|made it right|free meal", seg, re.I))
    confirmed = not denied and not interrogative and bool(re.search(
        r"\b(refunded|refund (?:issued|sent|processed|approved)|"
        r"vouchers? (?:sent|issued|attached|enclosed)|free meal vouchers?|"
        r"credit (?:issued|applied)|replacement (?:sent|shipped)|"
        r"made it right)\b", t, re.I))
    c["history"].append({"at": now, "reply": t[:500], "codes": codes})
    if confirmed:
        c["status"] = "done"; c["next_check"] = None
        c["facts"]["resolution"] = {"codes": codes, "at": now}
    elif c.get("sends", 0) >= c.get("max_sends", 3):
        c["status"] = "unknown"; c["next_check"] = None  # cap: human decides
    else:
        c["draft"] = followup_draft(c)
        # escalation wording (bank/regulator) is never auto-sent unseen
        if "refund" in store.d["preapprovals"] and c.get("sends", 0) < 2:
            c["status"] = "approved"; c["approved_by"] = "preapproval:refund"
            c["next_check"] = now
        else:
            c["status"] = "awaiting_approval"; c["next_check"] = None
    store.save(); return confirmed

@_serialized
def session_stop_card(store, service, started_at, free_minutes,
                      verify_text, rate_per_hour=None, buffer_min=5,
                      account_hint=""):
    """Stop a timed session before its free window ends.

    started_at/free_minutes define the cliff; the stop fires buffer_min
    early. Warning kept on the card: stopping in-app without unplugging
    or leaving can still incur idle/occupancy fees — check site rules.
    """
    if free_minutes <= 0: raise ValueError("free_minutes must be positive")
    if buffer_min < 0 or buffer_min >= free_minutes:
        raise ValueError("buffer must be smaller than the free window")
    if rate_per_hour is not None and rate_per_hour < 0:
        raise ValueError("rate_per_hour cannot be negative")
    if int(started_at) > int(time.time()) + 60:
        raise ValueError("started_at is in the future")
    if int(started_at) + free_minutes * 60 <= int(time.time()):
        raise ValueError("free window already over; stop it yourself now")
    stop_at = int(started_at) + int((free_minutes - buffer_min) * 60)
    c, new = timed_card(store, service, "stop", stop_at, verify_text,
                        account_hint=account_hint)
    if not new and c["status"] in ("unknown", "cancelled", "done"):
        # same session re-registered: revive instead of a stale dead card
        c["status"] = ("approved" if "timed" in store.d["preapprovals"]
                       else "awaiting_preapproval")
        c["next_check"] = stop_at
    c["facts"].update({
        "started_at": int(started_at), "free_minutes": free_minutes,
        "buffer_min": buffer_min, "rate_per_hour": rate_per_hour,
        "stop_at": stop_at,
        "warning": "Stopping in-app may still incur idle/occupancy fees "
                   "if you stay plugged in or parked; check site rules."})
    store.save(); return c, new

def session_receipt(c, stopped_at):
    """Cost avoided by stopping at stopped_at vs running past the cliff."""
    f = c["facts"]; cliff = f["started_at"] + f["free_minutes"] * 60
    over_h = max(0, stopped_at - cliff) / 3600
    rate = f.get("rate_per_hour")
    return {"stop_at": f["stop_at"], "cliff_at": cliff,
            "stopped_at": int(stopped_at),
            "minutes_early": round((cliff - stopped_at) / 60, 1),
            # unknown rate is unknown cost, never a false $0; idle fees
            # after an in-app stop are not included either way
            "overage_cost": round(over_h * rate, 2) if rate is not None else None,
            "idle_fees_included": False}
