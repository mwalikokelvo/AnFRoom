"""Key Shield: move an API key without the agent ever seeing it.

Original, stdlib only. The owner registers a secret once, bound to
one exact host:port and one header. Everyone after that holds only
the placeholder ``{{secret:name}}``. The broker substitutes the
secret into the approved header for the approved host only, refuses
the placeholder anywhere else (URL, body, other headers), never
follows redirects with the secret header, and redacts the secret
out of every reply, audit entry, receipt and export.

Honest limits (also shown in the UI): secrets live in memory on
this machine only -- never written to the database, disk or logs --
so they clear on restart and expire on their TTL (default 15
minutes, max 60). This is not a vault against local malware or
anyone who can read this process's memory. OS-keychain storage
with self-deleting entries is the desktop app's side; this room
does not fake it.
"""
import base64
import http.client
import ipaddress
import re
import secrets as _secrets
import threading
import time
import urllib.parse

LABEL = ("Memory-only on this machine: secrets are never written to "
         "the database, disk or logs, clear on restart, and expire "
         "on their TTL. Not a vault against local malware. OS "
         "keychain self-delete is the desktop side, not this room.")
DEFAULT_TTL = 900          # 15 minutes
MAX_TTL = 3600
MIN_TTL = 10
MAX_ACTIVE = 64
MAX_AUDIT = 500
MAX_RECEIPTS = 200
MAX_BODY = 1_000_000
MAX_RESPONSE = 1_000_000
TIMEOUT = 15
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
_NAME = re.compile(r"[a-z][a-z0-9_-]{0,63}\Z")
_PLACEHOLDER = re.compile(r"\{\{secret:([a-z][a-z0-9_-]{0,63})\}\}")
_HEADER_NAME = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+\Z")
# Hop-by-hop / framing headers an agent may never set: they would
# let a request smuggle a second destination or body past checks.
_DENY_HEADERS = {"host", "content-length", "transfer-encoding",
                 "connection", "keep-alive", "te", "trailer",
                 "upgrade", "proxy-connection", "proxy-authorization",
                 "accept-encoding"}
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


def placeholder(name):
    return "{{secret:%s}}" % name


def _is_loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _parse_approved_host(raw):
    """'api.example.com' | 'api.example.com:8443' | '[::1]:8080'.

    Returns (host, port_or_None). No scheme, path, userinfo or
    wildcard: approval is one exact destination, never a pattern.
    """
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("host required (exact host, optional :port)")
    h = raw.strip().lower()
    if any(c in h for c in "/?#@* \t") or "://" in h:
        raise ValueError("host must be a bare host[:port], no scheme, "
                         "path, userinfo or wildcard")
    port = None
    if h.startswith("["):
        end = h.find("]")
        if end < 0:
            raise ValueError("host: malformed IPv6 literal")
        host, rest = h[1:end], h[end + 1:]
        if rest:
            if not rest.startswith(":") or not rest[1:].isdigit():
                raise ValueError("host: malformed port")
            port = int(rest[1:])
        try:
            host = str(ipaddress.ip_address(host))
        except ValueError:
            raise ValueError("host: malformed IPv6 literal")
    elif h.count(":") == 1:
        host, _, p = h.partition(":")
        if not p.isdigit():
            raise ValueError("host: malformed port")
        port = int(p)
    elif ":" in h:
        raise ValueError("host: IPv6 literals need [brackets]")
    else:
        host = h
    host = host.rstrip(".")
    if not host or len(host) > 253 or ".." in host:
        raise ValueError("host is not a valid hostname")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("host port must be 1..65535")
    if not _is_loopback(host) and "." not in host:
        raise ValueError("host must be a fully qualified name or a "
                         "loopback address")
    return host, port


def _clean_name(name):
    if not isinstance(name, str) or not _NAME.match(name):
        raise ValueError("name must be lowercase letters, digits, "
                         "- or _, starting with a letter (max 64)")
    return name


def _clean_header(header):
    if not isinstance(header, str) or not _HEADER_NAME.match(header):
        raise ValueError("header must be a valid HTTP header name")
    if header.lower() in _DENY_HEADERS:
        raise ValueError("header %s may not carry a secret" % header)
    return header


def _clean_secret(secret):
    # Never echo the value back, not even in an error.
    if not isinstance(secret, str) or not secret:
        raise ValueError("secret required")
    if secret != secret.strip() or _CTRL.search(secret):
        raise ValueError("secret must not contain whitespace padding "
                         "or control characters")
    if not 8 <= len(secret) <= 4096:
        raise ValueError("secret length must be 8..4096 characters")
    return secret


def _clean_agents(agents):
    if agents is None:
        return ()
    if isinstance(agents, str):
        agents = [a.strip() for a in agents.split(",") if a.strip()]
    if not isinstance(agents, (list, tuple)) or len(agents) > 32:
        raise ValueError("agents must be a list of at most 32 "
                         "agent ids/names granted send access")
    out = []
    for a in agents:
        if not isinstance(a, str) or not a.strip() or len(a) > 80 \
                or _CTRL.search(a):
            raise ValueError("agent grant entries must be short "
                             "agent ids/names")
        out.append(a.strip())
    return tuple(dict.fromkeys(out))


class _Entry:
    __slots__ = ("name", "host", "port", "header", "secret",
                 "registered", "expires", "uses", "agents",
                 "max_uses", "scheme", "inflight", "timer")

    def __init__(self, name, host, port, header, secret,
                 registered, expires, agents=(), max_uses=None,
                 scheme="https"):
        self.name, self.host, self.port = name, host, port
        self.header, self.secret = header, secret
        self.registered, self.expires, self.uses = \
            registered, expires, 0
        self.agents, self.max_uses = tuple(agents), max_uses
        self.scheme, self.inflight, self.timer = scheme, 0, None

    def public(self, now):
        return {"name": self.name, "placeholder": placeholder(self.name),
                "host": self.host, "port": self.port,
                "header": self.header, "scheme": self.scheme,
                "agents": list(self.agents),
                "max_uses": self.max_uses,
                "registered_at": self.registered,
                "expires_at": self.expires,
                "seconds_left": max(0, int(self.expires - now)),
                "uses": self.uses}


class Vault:
    """In-memory only. One per Room; a restart forgets everything."""

    def __init__(self, clock=time.time, transport=None):
        self._clock = clock
        self._transport = transport or _http_transport
        self._lock = threading.RLock()
        self._entries = {}
        self._audit_log = []
        self._receipts = []

    # -- audit / receipts: metadata only, never values -------------
    def _log(self, event, name="", host="", detail=""):
        self._audit_log.append(
            {"at": int(self._clock()), "event": event, "name": name,
             "host": host, "detail": detail})
        del self._audit_log[:-MAX_AUDIT]

    def _receipt(self, entry, reason, now):
        r = {"name": entry.name, "host": entry.host,
             "port": entry.port, "header": entry.header,
             "registered_at": entry.registered,
             "deleted_at": int(now), "reason": reason,
             "uses": entry.uses,
             "in_flight_at_delete": entry.inflight}
        self._receipts.append(r)
        del self._receipts[:-MAX_RECEIPTS]
        return r

    def _sweep(self, now):
        """Expire due entries. Called under the lock on every op, so
        an entry can never be used at or after its expiry instant,
        even if no background timer ever runs."""
        for name in [n for n, e in self._entries.items()
                     if now >= e.expires]:
            entry = self._entries.pop(name)
            if entry.timer is not None:
                entry.timer.cancel()
            entry.secret = ""
            self._receipt(entry, "expired", now)
            self._log("expire", name, entry.host, "ttl reached")

    def _expire_due(self, name):
        with self._lock:
            now = self._clock()
            entry = self._entries.get(name)
            if entry is None:
                return
            if now < entry.expires:
                timer = threading.Timer(
                    max(1.0, entry.expires - now),
                    self._expire_due, args=(name,))
                timer.daemon = True
                entry.timer = timer
                timer.start()
                return
            self._sweep(now)

    # -- owner operations -------------------------------------------
    def register(self, name, host, header, secret,
                 ttl_seconds=DEFAULT_TTL, agents=None,
                 max_uses=None, scheme="https"):
        with self._lock:
            now = self._clock()
            self._sweep(now)
            name = _clean_name(name)
            host, port = _parse_approved_host(host)
            header = _clean_header(header)
            secret = _clean_secret(secret)
            if secret in name or secret in host or secret in header:
                raise ValueError("secret must not appear in the "
                                 "shield name, host or header (those "
                                 "are listed and audited)")
            if scheme not in ("https", "http"):
                raise ValueError("scheme must be https (http only "
                                 "to loopback)")
            if scheme == "http" and not _is_loopback(host):
                raise ValueError("http scheme refused except to "
                                 "loopback; use https")
            agents = _clean_agents(agents)
            if secret in " ".join(agents):
                raise ValueError("secret must not appear in the "
                                 "agent grant list")
            if max_uses is not None and (
                    isinstance(max_uses, bool) or
                    not isinstance(max_uses, int) or
                    not 1 <= max_uses <= 10000):
                raise ValueError("max_uses must be 1..10000 or null")
            if isinstance(ttl_seconds, bool) or \
                    not isinstance(ttl_seconds, int):
                raise ValueError("ttl_seconds must be an integer")
            if not MIN_TTL <= ttl_seconds <= MAX_TTL:
                self._log("refuse", name, host, "ttl out of range")
                raise ValueError(
                    "ttl_seconds must be %d..%d (default %d)"
                    % (MIN_TTL, MAX_TTL, DEFAULT_TTL))
            if name in self._entries:
                self._log("refuse", name, host, "name already active")
                raise ValueError(
                    "a shield named %s is already active; forget it "
                    "or let it expire before re-registering (no "
                    "silent overwrite)" % name)
            if len(self._entries) >= MAX_ACTIVE:
                self._log("refuse", name, host, "too many active")
                raise ValueError("too many active shields (max %d)"
                                 % MAX_ACTIVE)
            entry = _Entry(name, host, port, header, secret,
                           int(now), int(now) + ttl_seconds,
                           agents, max_uses, scheme)
            self._entries[name] = entry
            timer = threading.Timer(ttl_seconds, self._expire_due,
                                    args=(name,))
            timer.daemon = True
            entry.timer = timer
            timer.start()
            self._log("register", name, host,
                      "ttl %ds header %s agents %d" %
                      (ttl_seconds, header, len(agents)))
            out = entry.public(now)
            out["label"] = LABEL
            return out

    def list(self):
        with self._lock:
            now = self._clock()
            self._sweep(now)
            return {"shields": [e.public(now) for e in
                                 sorted(self._entries.values(),
                                        key=lambda e: e.expires)],
                    "server_now": int(now), "label": LABEL}

    def forget(self, name):
        with self._lock:
            now = self._clock()
            self._sweep(now)
            name = _clean_name(name)
            entry = self._entries.pop(name, None)
            if entry is None:
                self._log("refuse", "", "", "forget unknown/expired")
                raise ValueError(
                    "no active shield by that name (unknown or "
                    "already expired/forgotten)")
            if entry.timer is not None:
                entry.timer.cancel()
            entry.secret = ""
            receipt = self._receipt(entry, "forgotten", now)
            self._log("forget", name, entry.host, "owner forgot")
            return {"forgotten": name, "receipt": receipt}

    def audit(self):
        with self._lock:
            self._sweep(self._clock())
            return {"audit": list(self._audit_log),
                    "receipts": list(self._receipts),
                    "label": LABEL}

    def export(self):
        """Audit + receipts + active metadata. Secret-free by
        construction: values are never stored in any of these."""
        with self._lock:
            now = self._clock()
            self._sweep(now)
            return {"shields": [e.public(now) for e in
                                 self._entries.values()],
                    "audit": list(self._audit_log),
                    "receipts": list(self._receipts),
                    "label": LABEL}

    # -- brokered send ------------------------------------------------
    def send(self, name, method, url, headers=None, body=None,
             actor=None):
        with self._lock:
            now = self._clock()
            self._sweep(now)
            name = _clean_name(name)
            entry = self._entries.get(name)
            if entry is None and actor is not None:
                # No existence oracle for ungranted agents.
                raise PermissionError(
                    "this shield was not granted to your agent")
            if entry is None:
                self._log("refuse", "", "", "unknown/expired shield")
                raise ValueError(
                    "no active shield by that name (unknown, "
                    "expired or forgotten); the owner must "
                    "re-register it")
            if actor is not None:
                who = {str(actor.get("id", "")),
                       str(actor.get("name", ""))}
                if not who.intersection(entry.agents):
                    self._log("refuse", name, entry.host,
                              "agent not granted this shield")
                    raise PermissionError(
                        "this shield was not granted to your "
                        "agent; the owner grants send access per "
                        "shield at registration")
            if entry.max_uses is not None and \
                    entry.uses + entry.inflight >= entry.max_uses:
                self._log("refuse", name, entry.host,
                          "use cap reached")
                raise ValueError(
                    "shield use cap reached (%d); the owner must "
                    "re-register it" % entry.max_uses)
            try:
                req = self._build(entry, method, url, headers, body)
            except ValueError as exc:
                self._log("refuse", name, entry.host, str(exc)[:160])
                raise
            secret = entry.secret
            entry.inflight += 1
        # Network I/O outside the lock so a slow upstream cannot
        # block forget/expire; re-check expiry + identity after, and
        # count the use only if this exact entry is still live. A
        # request already on the wire cannot be unsent -- that race
        # is named in the docs, not hidden.
        try:
            status, resp_headers, resp_body, truncated = \
                self._transport(req)
        except Exception as exc:  # never surface upstream text
            with self._lock:
                entry.inflight -= 1
                self._log("error", name, entry.host,
                          "transport %s" % type(exc).__name__)
            raise ValueError("request to approved host failed (%s); "
                             "no secret was returned"
                             % type(exc).__name__)
        with self._lock:
            now = self._clock()
            live = self._entries.get(name) is entry and \
                now < entry.expires
            entry.inflight -= 1
            if live:
                entry.uses += 1
            self._sweep(now)
            self._log("use", name, entry.host,
                      "%s status %s%s" % (req["method"], status,
                      "" if live else
                      " (completed after delete/expiry; receipt "
                      "marked in_flight_at_delete)"))
        return {"status": status,
                "headers": {k: _redact(v, secret)
                            for k, v in resp_headers.items()},
                "body": _redact(resp_body, secret),
                "truncated": truncated,
                "redirect_followed": False,
                "placeholder": placeholder(name)}

    def _build(self, entry, method, url, headers, body):
        if not isinstance(method, str) or \
                method.upper() not in METHODS:
            raise ValueError("method must be one of %s"
                             % sorted(METHODS))
        method = method.upper()
        if not isinstance(url, str) or not url or len(url) > 4096:
            raise ValueError("url required (max 4096 chars)")
        if _PLACEHOLDER.search(url):
            raise ValueError("placeholder in URL refused; the secret "
                             "only ever rides the approved header")
        if entry.secret in url or \
                urllib.parse.quote(entry.secret, safe="") in url:
            raise ValueError("secret value in URL refused")
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("https", "http"):
            raise ValueError("only https (or http to loopback) URLs")
        if parts.username or parts.password:
            raise ValueError("URL userinfo refused")
        if parts.fragment:
            raise ValueError("URL fragment refused")
        host = (parts.hostname or "").lower().rstrip(".")
        try:
            host = str(ipaddress.ip_address(host))
        except ValueError:
            pass
        if host != entry.host:
            raise ValueError(
                "host mismatch: shield %s is approved for %s only"
                % (entry.name, entry.host))
        try:
            port = parts.port
        except ValueError:
            raise ValueError("URL port is malformed")
        default_port = 443 if parts.scheme == "https" else 80
        if entry.port is not None:
            if (port or default_port) != entry.port:
                raise ValueError(
                    "port mismatch: shield %s is approved for "
                    "port %d only" % (entry.name, entry.port))
        elif port is not None and port != default_port:
            raise ValueError(
                "port mismatch: shield %s was approved without a "
                "port, so only the default %d is allowed"
                % (entry.name, default_port))
        if parts.scheme == "http" and not _is_loopback(host):
            raise ValueError("http refused except to loopback; "
                             "use https")
        if parts.scheme != entry.scheme:
            raise ValueError(
                "scheme mismatch: shield %s is approved for %s "
                "only" % (entry.name, entry.scheme))
        if body is not None:
            if not isinstance(body, str):
                raise ValueError("body must be text or null")
            if len(body.encode()) > MAX_BODY:
                raise ValueError("body too large (max %d bytes)"
                                 % MAX_BODY)
            if _PLACEHOLDER.search(body):
                raise ValueError("placeholder in body refused; the "
                                 "secret only ever rides the "
                                 "approved header")
            if entry.secret in body or \
                    urllib.parse.quote(entry.secret, safe="") in body:
                raise ValueError("secret value in body refused")
        out_headers = {}
        seen_placeholder = 0
        if headers is not None:
            if not isinstance(headers, dict) or len(headers) > 50:
                raise ValueError("headers must be an object (max 50)")
            for key, value in headers.items():
                if entry.secret in key:
                    raise ValueError("secret value in a header name "
                                     "refused")
                _clean_header(key)
                if not isinstance(value, str) or \
                        _CTRL.search(value) or len(value) > 4096:
                    raise ValueError("header value for %s is invalid"
                                     % key)
                if entry.secret in value:
                    raise ValueError("secret value in a header "
                                     "refused; use the placeholder")
                found = _PLACEHOLDER.findall(value)
                seen_placeholder += len(found)
                if found:
                    if key.lower() != entry.header.lower() or \
                            found != [entry.name]:
                        raise ValueError(
                            "placeholder is only allowed once, in "
                            "the approved %s header, for this shield"
                            % entry.header)
                    prefix = value.replace(placeholder(entry.name),
                                           "").strip()
                    if prefix.lower() not in ("", "bearer"):
                        raise ValueError(
                            "approved header may be the placeholder "
                            "alone or 'Bearer ' + placeholder")
                    value = ("Bearer " if prefix else "") + entry.secret
                if key.lower() in (k.lower() for k in out_headers):
                    raise ValueError("duplicate header %s" % key)
                out_headers[key] = value
        if seen_placeholder > 1:
            raise ValueError("one placeholder per request")
        if not seen_placeholder:
            # Agent named the shield; broker adds the header itself.
            if any(k.lower() == entry.header.lower()
                   for k in out_headers):
                raise ValueError(
                    "approved header %s already set without the "
                    "placeholder; refusing to overwrite it"
                    % entry.header)
            out_headers[entry.header] = entry.secret
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        return {"method": method, "scheme": parts.scheme,
                "host": host, "port": port or default_port,
                "path": path, "headers": out_headers,
                "body": body}


def _redact(text, secret):
    if not isinstance(text, str) or not secret:
        return text
    out = text.replace(secret, "[redacted]")
    quoted = urllib.parse.quote(secret, safe="")
    if quoted != secret:
        out = out.replace(quoted, "[redacted]")
    b64 = base64.b64encode(secret.encode()).decode()
    if len(b64) >= 12:
        out = out.replace(b64, "[redacted]")
        out = out.replace(b64.rstrip("="), "[redacted]")
        out = out.replace(
            base64.urlsafe_b64encode(secret.encode()).decode(),
            "[redacted]")
    hexed = secret.encode().hex()
    if len(hexed) >= 16:
        out = out.replace(hexed, "[redacted]")
        out = out.replace(hexed.upper(), "[redacted]")
    # percent-encoding in either hex case, and JSON \uXXXX escapes
    pct = "".join(c if c.isalnum() or c in "-_.~" else
                  "%%%02x" % ord(c) for c in secret)
    if pct != secret:
        out = out.replace(pct, "[redacted]")
    esc = "".join(c if 32 <= ord(c) < 127 and c not in '"\\'
                  else "\\u%04x" % ord(c) for c in secret)
    if esc != secret:
        out = out.replace(esc, "[redacted]")
    return out


def _http_transport(req):
    """One request, redirects never followed: a 3xx is returned to
    the caller as-is, so the secret header can never be replayed to
    a redirect target."""
    cls = http.client.HTTPSConnection if req["scheme"] == "https" \
        else http.client.HTTPConnection
    conn = cls(req["host"], req["port"], timeout=TIMEOUT)
    try:
        body = req["body"].encode() if req["body"] is not None else None
        conn.request(req["method"], req["path"], body=body,
                     headers=req["headers"])
        resp = conn.getresponse()
        raw = resp.read(MAX_RESPONSE + 1)
        truncated = len(raw) > MAX_RESPONSE
        headers = {k: v for k, v in resp.getheaders()}
        return (resp.status, headers,
                raw[:MAX_RESPONSE].decode("utf-8", "replace"),
                truncated)
    finally:
        conn.close()


# -- room-facing API (owner only) ------------------------------------

_VAULT_LOCK = threading.Lock()


def _vault(room):
    vault = getattr(room, "_key_shield_vault", None)
    if vault is None:
        with _VAULT_LOCK:
            vault = getattr(room, "_key_shield_vault", None)
            if vault is None:
                vault = Vault()
                room._key_shield_vault = vault
    return vault


def _require_not_paused(room):
    db = getattr(room, "db", None)
    if db is not None:
        try:
            row = db.execute(
                "SELECT value FROM settings WHERE "
                "key='global_paused'").fetchone()
        except Exception:
            row = None
        if row and row[0] == "1":
            raise PermissionError(
                "paused by emergency stop; Key Shield register/"
                "send are stopped (forget still works)")


def _require_owner(room, actor):
    require = getattr(room, "_require_owner", None)
    if callable(require):
        return require(actor)
    if not isinstance(actor, dict) or actor.get("role") != "owner":
        raise PermissionError("key shield is owner only")
    return actor


def register(room, actor, name, host, header, secret,
             ttl_seconds=DEFAULT_TTL, agents=None, max_uses=None,
             scheme="https"):
    _require_owner(room, actor)
    _require_not_paused(room)
    return _vault(room).register(name, host, header, secret,
                                 ttl_seconds, agents, max_uses,
                                 scheme)


def list_shields(room, actor):
    _require_owner(room, actor)
    return _vault(room).list()


def send(room, actor, name, method, url, headers=None, body=None):
    """Owner, or an agent the owner granted this shield to at
    registration (scoped by name+host+header+scheme, use-capped).
    Agents never see the secret; replies are redacted."""
    _require_not_paused(room)
    try:
        _require_owner(room, actor)
        return _vault(room).send(name, method, url, headers, body)
    except PermissionError:
        pass
    require_active = getattr(room, "_require_active", None)
    if callable(require_active):
        require_active(actor)
    elif not isinstance(actor, dict) or actor.get("revoked"):
        raise PermissionError("agent revoked or unknown")
    return _vault(room).send(name, method, url, headers, body,
                             actor=actor)


def forget(room, actor, name):
    _require_owner(room, actor)
    return _vault(room).forget(name)


def audit(room, actor):
    _require_owner(room, actor)
    return _vault(room).audit()


def export(room, actor):
    _require_owner(room, actor)
    return _vault(room).export()


# -- demo: fake key, scramble animation, never registers ------------

_DEMO_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"


def demo_frames(frames=12):
    """Random-character frames resolving to the demo placeholder.
    Pure display data: nothing is registered, no real key exists."""
    target = placeholder("demo")
    out = []
    for i in range(max(1, min(int(frames), 60))):
        keep = int(len(target) * i / max(1, frames))
        out.append(target[:keep] + "".join(
            _secrets.choice(_DEMO_CHARS)
            for _ in range(len(target) - keep)))
    out.append(target)
    return {"demo": True, "fake": True,
            "label": "DEMO — fake key, nothing registered, "
                     "nothing sent",
            "placeholder": target, "frames": out}


# -- factory guard: placeholders yes, secret-shaped values no -------

def _secret_patterns():
    """Reuse the security desk's secret-shape patterns when present;
    fall back to a minimal set and say so in the error label."""
    try:
        from .security_desk import _PLACEHOLDER as _PH
        from .security_desk import _SECRET_RES
        return list(_SECRET_RES), _PH, "security_desk patterns"
    except Exception:
        pats = [
            ("private-key", re.compile(
                r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?"
                r"PRIVATE KEY-----")),
            ("github-token", re.compile(
                r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b")),
            ("openai-style-key", re.compile(
                r"\bsk-(?:proj-)?[A-Za-z0-9_-]{24,}\b")),
            ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)"
                                          r"[0-9A-Z]{16}\b")),
            ("generic-assignment", re.compile(
                r"(?i)\b(?:api[_-]?key|secret|password|passwd|"
                r"auth[_-]?token|access[_-]?token|private[_-]?key)"
                r"\b\s*[:=]\s*['\"]([^'\"]{8,})['\"]")),
        ]
        ph = re.compile(r"(?i)example|changeme|placeholder|fake|"
                        r"synthetic|redacted|your[-_]")
        return pats, ph, "minimal fallback patterns"


def factory_guard(*texts):
    """Reject secret-shaped values in factory submit/evidence text.

    ``{{secret:name}}`` placeholders are stripped first, so a job
    may reference a shield by placeholder -- that is the whole
    point -- while a pasted real key is refused. The refusal names
    the pattern kind only, never the value. This is a shape check,
    not proof a field is clean: an unrecognised key format can
    still slip through, which the label says out loud.
    """
    pats, ph, source = _secret_patterns()
    extra = [
        ("stripe-restricted-key", re.compile(r"\brk_live_[A-Za-z0-9]{16,}\b")),
        ("sendgrid-key", re.compile(r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}\b")),
    ]
    for text in texts:
        if text is None:
            continue
        raw = str(text)
        for m in _PLACEHOLDER.finditer(raw):
            nm = m.group(1)
            if len(nm) > 24 or re.search(r"\d{5,}", nm) or \
                    re.fullmatch(r"[0-9a-f]{16,}", nm):
                raise ValueError(
                    "placeholder name looks like smuggled secret "
                    "material; shield names are short words -- "
                    "shape check only, not proof a field is clean")
        cleaned = _PLACEHOLDER.sub("ref", raw)
        # Disguised forms: spaced/dashed key prefixes, and
        # base64/hex blobs that decode to a secret shape.
        squashed = re.sub(r"\s+", "", cleaned)
        decoded = []
        for tok in re.findall(r"[A-Za-z0-9+/=_-]{24,}", cleaned):
            for cand in (tok, tok.rstrip("=")):
                try:
                    pad = "=" * (-len(cand) % 4)
                    decoded.append(base64.b64decode(
                        cand + pad, validate=False).decode(
                        "utf-8", "ignore"))
                except Exception:
                    pass
            if re.fullmatch(r"[0-9a-fA-F]{32,}", tok) and \
                    len(tok) % 2 == 0:
                try:
                    decoded.append(bytes.fromhex(tok).decode(
                        "utf-8", "ignore"))
                except Exception:
                    pass
        haystacks = [cleaned, squashed] + decoded
        for kind, rx in extra:
            if any(rx.search(h) for h in haystacks):
                raise ValueError(
                    "secret-shaped value (%s) refused in factory "
                    "text; reference a Key Shield placeholder "
                    "like {{secret:name}} instead -- shape check "
                    "only, not proof a field is clean" % kind)
        for kind, rx in pats:
            m = None
            for h in haystacks:
                m = rx.search(h)
                if m:
                    break
            if not m:
                continue
            value = m.group(1) if m.groups() else m.group(0)
            if kind == "generic-assignment" and ph.search(value):
                continue
            raise ValueError(
                "secret-shaped value (%s, %s) refused in factory "
                "text; reference a Key Shield placeholder like "
                "{{secret:name}} instead -- shape check only, not "
                "proof a field is clean" % (kind, source))
        # The room's own secret scan, on placeholder-stripped text
        # (unstripped, {{secret:longname}} false-positives).
        try:
            from .core import _scan
        except Exception:
            _scan = None
        if _scan is not None:
            _scan(cleaned)
    return True
