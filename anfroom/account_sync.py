"""Account sync server: same account, many devices, ciphertext only.

Stdlib only. The server never sees a password, master key, recovery key,
or plaintext record. Clients derive masterKey = PBKDF2-HMAC-SHA256(
password, salt, 600000) locally and send only
authProof = SHA-256(masterKey || "anf-auth-v1") hex; the server stores
scrypt(authProof). Records arrive AES-256-GCM encrypted (AAD
namespace/recordId) and are stored and returned as ciphertext.

Passkeys: WebAuthn ES256 registration (fmt "none" or self-attested
"packed") and assertion are verified here in pure Python. Anything this
module cannot verify is refused (fail closed), never faked. A passkey
sign-in yields a session only; decryption still needs the password or
recovery key unless a future PRF flow yields key material.

handle(method, path, headers, body) -> (status, dict) is transport-free
so tests and other hosts (e.g. a relay route) can drive it directly.
"""
import base64, hashlib, hmac, json, os, re, secrets, sqlite3, threading, time

NAMESPACES = ("anf", "books", "spanish", "kevoroom")
SESSION_TTL = 30 * 24 * 3600
# Reset expiry (five-hole audit): a recovery-proof session exists only
# to stage one reset, so it expires in an hour, not a month.
RECOVERY_SESSION_TTL = 3600
CHALLENGE_TTL = 300
# Login limit (five-hole audit): per-account proof failures, counted
# here so the limit holds however this store is hosted, not only
# behind the room server's per-client bucket.
LOGIN_FAIL_LIMIT = 10
LOGIN_FAIL_WINDOW = 900
TOMBSTONE_TTL = 90 * 24 * 3600
MAX_RECORDS_PER_PUT = 500
MAX_CIPHERTEXT_B64 = 2_900_000       # ~2 MiB plaintext per record
MAX_WRAPPED_B64 = 4_096
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,191}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _b64d(value, cap):
    """Decode base64 or base64url, padded or not (clients emit
    base64url; older shapes are accepted and canonicalised)."""
    if not isinstance(value, str) or len(value) > cap:
        raise ValueError("bad base64 field")
    text = value.replace("-", "+").replace("_", "/")
    text += "=" * (-len(text) % 4)
    try:
        return base64.b64decode(text, validate=True)
    except Exception:
        raise ValueError("bad base64 field") from None


def _b64e(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _canon(value, cap):
    return _b64e(_b64d(value, cap))


def _b64url_d(value):
    if not isinstance(value, str) or len(value) > 65_536:
        raise ValueError("bad base64url field")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _b64url_e(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _scrypt_hash(proof_hex):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(proof_hex.encode(), salt=salt,
                            n=16384, r=8, p=1, dklen=32,
                            maxmem=64 * 1024 * 1024)
    return (base64.b64encode(salt).decode() + ":"
            + base64.b64encode(digest).decode())


def _scrypt_ok(proof_hex, stored):
    try:
        salt_b64, digest_b64 = stored.split(":", 1)
        digest = hashlib.scrypt(proof_hex.encode(),
                                salt=base64.b64decode(salt_b64),
                                n=16384, r=8, p=1, dklen=32,
                                maxmem=64 * 1024 * 1024)
        return hmac.compare_digest(digest, base64.b64decode(digest_b64))
    except Exception:
        return False


# --- merge rule (client + server identical) -------------------------------
def _dominates(a, b):
    """True if version vector a is >= b everywhere and > somewhere."""
    keys = set(a) | set(b)
    return (all(a.get(k, 0) >= b.get(k, 0) for k in keys)
            and any(a.get(k, 0) > b.get(k, 0) for k in keys))


def _one_vv_increment(old, new):
    """True if new is old with exactly one writer counter advanced
    by one (a new writer key counting from 0 -> 1 counts)."""
    keys = set(old) | set(new)
    diffs = [(old.get(k, 0), new.get(k, 0)) for k in keys
             if old.get(k, 0) != new.get(k, 0)]
    return len(diffs) == 1 and diffs[0][1] == diffs[0][0] + 1


def merge_records(existing, incoming):
    """Merge one record pair. Returns (winner, receipt_or_None).

    vv dominance wins; concurrent -> last writer wins on updatedAt, tie
    -> larger deviceId (record writer, else largest vv key), then
    ciphertext. The loser is named in a receipt
    so no edit is ever lost silently.
    """
    if existing is None:
        return incoming, None
    if existing["vv"] == incoming["vv"]:
        if (existing["ciphertext"] == incoming["ciphertext"]
                and existing["tombstone"] == incoming["tombstone"]):
            return existing, None
        # Same vv, different bytes: deterministic pick, still receipted.
        winner, loser = ((existing, incoming)
                         if existing["ciphertext"] >= incoming["ciphertext"]
                         else (incoming, existing))
        return winner, _receipt(winner, loser, "same-vv")
    if _dominates(incoming["vv"], existing["vv"]):
        return incoming, None
    if _dominates(existing["vv"], incoming["vv"]):
        return existing, _receipt(existing, incoming, "dominated")
    # Concurrent.
    def key(rec):
        # Writer is the record's deviceId (last writer) when the client
        # sent one, else the largest vv key; ciphertext breaks any
        # remaining tie so every side picks the same winner.
        return (rec["updatedAt"],
                rec.get("deviceId") or max(rec["vv"], default=""),
                rec["ciphertext"])
    if key(incoming) > key(existing):
        winner, loser = incoming, existing
    else:
        winner, loser = existing, incoming
    return winner, _receipt(winner, loser, "concurrent")


def _receipt(winner, loser, reason):
    return {"id": winner["id"], "reason": reason,
            "winnerVv": winner["vv"], "loserVv": loser["vv"],
            "winnerUpdatedAt": winner["updatedAt"],
            "loserUpdatedAt": loser["updatedAt"],
            "loserTombstone": loser["tombstone"], "loser": loser}


def _validate_record(rec):
    if not isinstance(rec, dict):
        raise ValueError("record must be an object")
    rid = rec.get("id")
    if not isinstance(rid, str) or not _ID.match(rid):
        raise ValueError("bad record id")
    vv = rec.get("vv")
    if (not isinstance(vv, dict) or not vv or len(vv) > 32
            or any(not isinstance(k, str) or not _ID.match(k)
                   or not isinstance(v, int) or isinstance(v, bool)
                   or v < 0 or v > 2**53 for k, v in vv.items())):
        raise ValueError("bad version vector")
    updated = rec.get("updatedAt")
    if (not isinstance(updated, int) or isinstance(updated, bool)
            or updated < 0 or updated > 2**53):
        raise ValueError("bad updatedAt")
    if not isinstance(rec.get("tombstone"), bool):
        raise ValueError("bad tombstone")
    iv = _b64d(rec.get("iv"), 64)
    if len(iv) != 12:
        raise ValueError("iv must be 12 bytes")
    _b64d(rec.get("ciphertext"), MAX_CIPHERTEXT_B64)
    out = {"id": rid, "vv": dict(vv), "updatedAt": updated,
           "tombstone": rec["tombstone"], "iv": _canon(rec["iv"], 64),
           "ciphertext": _canon(rec["ciphertext"], MAX_CIPHERTEXT_B64)}
    device_id = rec.get("deviceId")
    if device_id is not None:
        if not isinstance(device_id, str) or not _ID.match(device_id):
            raise ValueError("bad deviceId")
        out["deviceId"] = device_id
    return out


def _validate_wrapped(value):
    """Accept {iv, ciphertext} or the Lane B opaque JSON string
    '{"v":1,"iv":...,"ciphertext":...}'; store/return one canonical
    object shape (base64url) every client can unwrap."""
    if isinstance(value, str):
        if len(value) > 8192:
            raise ValueError("wrappedKey too large")
        try:
            value = json.loads(value)
        except Exception:
            raise ValueError("wrappedKey string must be JSON") from None
    if not isinstance(value, dict):
        raise ValueError("wrappedKey must be an object")
    if value.get("v", 1) != 1:
        raise ValueError("unsupported wrappedKey version")
    if len(_b64d(value.get("iv"), 64)) != 12:
        raise ValueError("wrappedKey iv must be 12 bytes")
    if not 17 <= len(_b64d(value.get("ciphertext"), MAX_WRAPPED_B64)) <= 3072:
        raise ValueError("wrappedKey ciphertext has a bad length")
    return {"iv": _canon(value["iv"], 64),
            "ciphertext": _canon(value["ciphertext"], MAX_WRAPPED_B64)}


def _validate_reset_records(value):
    """Re-encrypted records carried IN the reset commit: every
    namespace, validated record shapes, no duplicate ids. None (field
    absent) is returned as None; the commit then fails closed if the
    account holds any record, because swapping credentials without
    the re-encrypted records would strand them under the old key."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != set(NAMESPACES):
        raise ValueError(
            "reset records must cover every namespace "
            f"({', '.join(NAMESPACES)})")
    out, total = {}, 0
    for ns in NAMESPACES:
        recs = value[ns]
        if not isinstance(recs, list) or len(recs) > 10_000:
            raise ValueError(f"reset records for {ns} must be a list "
                             "of at most 10000")
        validated = [_validate_record(r) for r in recs]
        if len({r["id"] for r in validated}) != len(validated):
            raise ValueError(f"duplicate record id in reset {ns}")
        out[ns] = validated
        total += len(validated)
    if total > 40_000:
        raise ValueError("too many records in one reset commit")
    return out


def _record_digest(rec):
    """Canonical digest of one stored encrypted envelope. A reset
    commit must echo the digest of every envelope it re-encrypted
    (from prepare / sync download), so a concurrent same-vv winner
    that replaced the ciphertext after prepare is detected even
    though its version vector did not move."""
    canon = {k: rec[k] for k in
             ("id", "vv", "updatedAt", "tombstone", "iv", "ciphertext")}
    if rec.get("deviceId"):
        canon["deviceId"] = rec["deviceId"]
    return hashlib.sha256(json.dumps(
        canon, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _validate_expected(value):
    """{ns: {id: digest}} echoed from prepare/download, or None."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != set(NAMESPACES):
        raise ValueError("reset expected must cover every namespace")
    out = {}
    for ns in NAMESPACES:
        digests = value[ns]
        if not isinstance(digests, dict) or len(digests) > 10_000:
            raise ValueError(f"reset expected for {ns} must be an object")
        for rid, digest in digests.items():
            if not _ID.match(rid) or not isinstance(digest, str) \
                    or not _HEX64.match(digest):
                raise ValueError("bad reset expected digest")
        out[ns] = dict(digests)
    return out


def _email(value):
    if not isinstance(value, str):
        raise ValueError("bad email")
    email = value.strip().lower()
    if len(email) > 320 or not _EMAIL.match(email):
        raise ValueError("bad email")
    return email


def _proof(value, field="authProof"):
    if not isinstance(value, str) or not _HEX64.match(value):
        raise ValueError(f"bad {field}")
    return value


def _device_name(value):
    if value is None:
        return "device"
    if not isinstance(value, str) or len(value) > 80:
        raise ValueError("bad deviceName")
    return value.strip() or "device"


# --- pure-Python ES256 (P-256) verification + minimal CBOR ----------------
_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
_A = _P - 3
_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
_G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
      0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)
_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


def _ec_add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and (y1 + y2) % _P == 0:
        return None
    if p1 == p2:
        slope = (3 * x1 * x1 + _A) * pow(2 * y1, -1, _P) % _P
    else:
        slope = (y2 - y1) * pow(x2 - x1, -1, _P) % _P
    x3 = (slope * slope - x1 - x2) % _P
    return x3, (slope * (x1 - x3) - y1) % _P


def _ec_mul(k, point):
    result = None
    while k:
        if k & 1:
            result = _ec_add(result, point)
        point = _ec_add(point, point)
        k >>= 1
    return result


def es256_verify(pub_xy, message, der_sig):
    """Verify an ECDSA P-256 SHA-256 DER signature. False on any defect."""
    try:
        x, y = pub_xy
        if not (0 < x < _P and 0 < y < _P):
            return False
        if (y * y - (x * x * x + _A * x + _B)) % _P != 0:
            return False
        if len(der_sig) < 8 or der_sig[0] != 0x30:
            return False
        pos = 2
        if der_sig[1] & 0x80:
            pos = 2 + (der_sig[1] & 0x7F)
        ints = []
        for _ in range(2):
            if der_sig[pos] != 0x02:
                return False
            length = der_sig[pos + 1]
            ints.append(int.from_bytes(
                der_sig[pos + 2:pos + 2 + length], "big"))
            pos += 2 + length
        r, s = ints
        if not (1 <= r < _N and 1 <= s < _N):
            return False
        digest = int.from_bytes(hashlib.sha256(message).digest(), "big")
        w = pow(s, -1, _N)
        point = _ec_add(_ec_mul(digest * w % _N, _G),
                        _ec_mul(r * w % _N, (x, y)))
        return point is not None and point[0] % _N == r
    except Exception:
        return False


def _cbor(data, pos=0, depth=0):
    """Minimal CBOR decoder: ints, bytes, text, arrays, maps, bool/null."""
    if depth > 8 or pos >= len(data):
        raise ValueError("bad cbor")
    head = data[pos]
    major, info = head >> 5, head & 0x1F
    pos += 1
    if info < 24:
        arg = info
    elif info == 24:
        arg = data[pos]; pos += 1
    elif info == 25:
        arg = int.from_bytes(data[pos:pos + 2], "big"); pos += 2
    elif info == 26:
        arg = int.from_bytes(data[pos:pos + 4], "big"); pos += 4
    elif info == 27:
        arg = int.from_bytes(data[pos:pos + 8], "big"); pos += 8
    else:
        raise ValueError("unsupported cbor")
    if major == 0:
        return arg, pos
    if major == 1:
        return -1 - arg, pos
    if major == 2:
        return data[pos:pos + arg], pos + arg
    if major == 3:
        return data[pos:pos + arg].decode(), pos + arg
    if major == 4:
        items = []
        for _ in range(arg):
            item, pos = _cbor(data, pos, depth + 1)
            items.append(item)
        return items, pos
    if major == 5:
        mapping = {}
        for _ in range(arg):
            key, pos = _cbor(data, pos, depth + 1)
            value, pos = _cbor(data, pos, depth + 1)
            mapping[key] = value
        return mapping, pos
    if major == 7:
        return {20: False, 21: True, 22: None}.get(info, arg), pos
    raise ValueError("unsupported cbor")


def _parse_auth_data(raw, rp_id, need_attested):
    if len(raw) < 37:
        raise ValueError("authenticator data too short")
    if not hmac.compare_digest(raw[:32],
                               hashlib.sha256(rp_id.encode()).digest()):
        raise ValueError("rp id hash mismatch")
    flags = raw[32]
    if not flags & 0x01:
        raise ValueError("user presence required")
    sign_count = int.from_bytes(raw[33:37], "big")
    cred_id = pub_xy = None
    if need_attested:
        if not flags & 0x40 or len(raw) < 55:
            raise ValueError("attested credential data required")
        cred_len = int.from_bytes(raw[53:55], "big")
        cred_id = raw[55:55 + cred_len]
        if len(cred_id) != cred_len or not cred_id:
            raise ValueError("bad credential id")
        cose, _ = _cbor(raw, 55 + cred_len)
        # COSE_Key EC2: 1=kty(2), 3=alg(-7 ES256), -1=crv(1 P-256),
        # -2=x, -3=y. Anything else fails closed.
        if (not isinstance(cose, dict) or cose.get(1) != 2
                or cose.get(3) != -7 or cose.get(-1) != 1
                or not isinstance(cose.get(-2), bytes)
                or not isinstance(cose.get(-3), bytes)
                or len(cose[-2]) != 32 or len(cose[-3]) != 32):
            raise ValueError("only ES256 P-256 passkeys are supported")
        pub_xy = (int.from_bytes(cose[-2], "big"),
                  int.from_bytes(cose[-3], "big"))
    return flags, sign_count, cred_id, pub_xy


# --- store + API ------------------------------------------------------------
class AccountSync:
    def __init__(self, db_path=":memory:", rp_id=None, rp_origin=None,
                 now=None):
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.rp_id = rp_id or os.environ.get("ANFROOM_RP_ID", "localhost")
        self.rp_origin = rp_origin or os.environ.get("ANFROOM_RP_ORIGIN")
        self._now = now or time.time
        self._proof_fails = {}  # email -> [failure timestamps]

        with self.lock, self.db:
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE IF NOT EXISTS accounts(
              email TEXT PRIMARY KEY, salt TEXT, proof_hash TEXT,
              recovery_hash TEXT, wrapped_key TEXT, created INTEGER);
            CREATE TABLE IF NOT EXISTS devices(
              id TEXT PRIMARY KEY, email TEXT, name TEXT,
              created INTEGER, last_seen INTEGER, revoked INTEGER);
            CREATE TABLE IF NOT EXISTS sessions(
              token_hash TEXT PRIMARY KEY, email TEXT, device_id TEXT,
              expires INTEGER, scope TEXT NOT NULL DEFAULT 'full');
            CREATE TABLE IF NOT EXISTS records(
              email TEXT, ns TEXT, id TEXT, vv TEXT, updated_at INTEGER,
              tombstone INTEGER, iv TEXT, ciphertext TEXT, device_id TEXT,
              PRIMARY KEY(email, ns, id));
            CREATE TABLE IF NOT EXISTS passkeys(
              cred_id TEXT PRIMARY KEY, email TEXT, pub_x TEXT, pub_y TEXT,
              sign_count INTEGER, created INTEGER);
            CREATE TABLE IF NOT EXISTS challenges(
              id TEXT PRIMARY KEY, email TEXT, kind TEXT,
              challenge TEXT, expires INTEGER);
            """)
            scols = [r[1] for r in self.db.execute(
                "PRAGMA table_info(sessions)")]
            if "scope" not in scols:  # store predates recovery sessions
                self.db.execute(
                    "ALTER TABLE sessions ADD COLUMN scope TEXT "
                    "NOT NULL DEFAULT 'full'")
            cols = [r[1] for r in self.db.execute(
                "PRAGMA table_info(records)")]
            if "device_id" not in cols:  # store created before interop fix
                self.db.execute(
                    "ALTER TABLE records ADD COLUMN device_id TEXT")
            row = self.db.execute(
                "SELECT v FROM meta WHERE k='fake_salt_secret'").fetchone()
            if not row:
                self.db.execute(
                    "INSERT INTO meta VALUES('fake_salt_secret', ?)",
                    (secrets.token_hex(32),))

    def close(self):
        """Release the SQLite file (Windows cannot delete it open)."""
        with self.lock:
            self.db.close()

    # helpers
    def _fake_salt(self, email):
        secret = self.db.execute(
            "SELECT v FROM meta WHERE k='fake_salt_secret'"
        ).fetchone()["v"]
        mac = hmac.new(bytes.fromhex(secret),
                       ("anf-fake-salt-v1:" + email).encode(),
                       hashlib.sha256).digest()
        return _b64e(mac[:16])

    def _new_session(self, email, device_name, scope="full"):
        device_id = "dev-" + secrets.token_hex(8)
        token = secrets.token_urlsafe(32)
        now = int(self._now())
        self.db.execute("INSERT INTO devices VALUES(?,?,?,?,?,0)",
                        (device_id, email, device_name, now, now))
        self.db.execute(
            "INSERT INTO sessions(token_hash,email,device_id,expires,"
            "scope) VALUES(?,?,?,?,?)",
            (hashlib.sha256(token.encode()).hexdigest(),
             email, device_id,
             now + (RECOVERY_SESSION_TTL if scope == "recovery"
                    else SESSION_TTL), scope))
        return token, device_id

    def _auth(self, headers, write=False):
        auth = headers.get("authorization", "")
        if not auth.startswith("Bearer ") or not auth[7:].strip():
            raise PermissionError("sign-in required")
        token_hash = hashlib.sha256(auth[7:].strip().encode()).hexdigest()
        row = self.db.execute(
            "SELECT s.email, s.device_id, s.expires, s.scope, d.revoked "
            "FROM sessions s JOIN devices d ON d.id = s.device_id "
            "WHERE s.token_hash = ?", (token_hash,)).fetchone()
        if not row or row["revoked"] or row["expires"] < self._now():
            raise PermissionError("session invalid, revoked, or expired")
        if write and row["scope"] != "full":
            # A recovery-proof session exists only to download and
            # stage a reset. It must never write records (an older
            # client PUTting new-key ciphertext before the atomic
            # commit would strand the account) or change the account.
            raise PermissionError(
                "recovery session is read-only; finish the reset "
                "to sign in")
        with self.db:
            self.db.execute("UPDATE devices SET last_seen = ? WHERE id = ?",
                            (int(self._now()), row["device_id"]))
        return row["email"], row["device_id"]

    _DUMMY_HASH = None

    def _proof_ok(self, proof, row, field):
        # Unknown account still pays one scrypt: no timing enumeration.
        if AccountSync._DUMMY_HASH is None:
            AccountSync._DUMMY_HASH = _scrypt_hash("0" * 64)
        stored = row[field] if row else None
        return _scrypt_ok(proof, stored or AccountSync._DUMMY_HASH) \
            and bool(stored)

    def _proof_gate(self, email, proof, row, field, what):
        """Per-account login limit: after LOGIN_FAIL_LIMIT failed
        proofs in the window, further tries get 429 until it slides
        past -- guessing is throttled even with no IP bucket in
        front. Success clears the count. Returns None when the
        proof is good, else the (status, body) to return."""
        now = self._now()
        if len(self._proof_fails) > 10000:  # bound memory under rotation
            self._proof_fails = {
                e: [t for t in ts if now - t < LOGIN_FAIL_WINDOW]
                for e, ts in self._proof_fails.items()}
            self._proof_fails = {e: ts for e, ts in
                                 self._proof_fails.items() if ts}
        fails = [t for t in self._proof_fails.get(email, [])
                 if now - t < LOGIN_FAIL_WINDOW]
        self._proof_fails[email] = fails
        if len(fails) >= LOGIN_FAIL_LIMIT:
            return 429, {"error": "too many failed tries; wait and retry"}
        if self._proof_ok(proof, row, field):
            self._proof_fails.pop(email, None)
            return None
        fails.append(now)
        if len(fails) >= LOGIN_FAIL_LIMIT:
            return 429, {"error": "too many failed tries; wait and retry"}
        return 401, {"error": f"email or {what} not recognised"}

    def _account(self, email):
        return self.db.execute(
            "SELECT * FROM accounts WHERE email = ?", (email,)).fetchone()

    # endpoints (each returns (status, dict))
    def _register(self, body):
        email = _email(body.get("email"))
        salt = _b64d(body.get("salt"), 64)
        if len(salt) != 16:
            raise ValueError("salt must be 16 bytes")
        proof = _proof(body.get("authProof"))
        recovery = body.get("recoveryProof")
        if recovery is not None:
            recovery = _proof(recovery, "recoveryProof")
        wrapped = _validate_wrapped(body.get("wrappedKey"))
        if self._account(email):
            return 409, {"error": "account already exists; sign in instead"}
        with self.db:
            self.db.execute(
                "INSERT INTO accounts VALUES(?,?,?,?,?,?)",
                (email, _canon(body["salt"], 64), _scrypt_hash(proof),
                 _scrypt_hash(recovery) if recovery else None,
                 json.dumps(wrapped),
                 int(self._now())))
            token, device_id = self._new_session(
                email, _device_name(body.get("deviceName")))
        return 201, {"token": token, "deviceId": device_id}

    def _salt(self, body):
        email = _email(body.get("email"))
        row = self._account(email)
        # Deterministic fake salt for unknown email: same shape, no
        # enumeration signal.
        return 200, {"salt": row["salt"] if row else self._fake_salt(email)}

    def _login(self, body):
        email = _email(body.get("email"))
        proof = _proof(body.get("authProof"))
        row = self._account(email)
        denied = self._proof_gate(email, proof, row, "proof_hash", "password")
        if denied:
            return denied
        with self.db:
            token, device_id = self._new_session(
                email, _device_name(body.get("deviceName")))
        return 200, {"token": token, "deviceId": device_id,
                     "wrappedKey": json.loads(row["wrapped_key"])}

    def _expected(self, email):
        return {ns: {r["id"]: _record_digest(r)
                     for r in self._records(email, ns)}
                for ns in NAMESPACES}

    def _verify(self, body):
        """Password proof check with no session issued: unlock on a
        device that signed in by passkey must prove the password is
        right before trusting the derived key, even with no local
        record to test-decrypt."""
        email = _email(body.get("email"))
        proof = _proof(body.get("authProof"))
        row = self._account(email)
        denied = self._proof_gate(email, proof, row, "proof_hash", "password")
        if denied:
            return denied
        return 200, {"verified": True}

    def _reset_prepare(self, body):
        """Recovery proof -> old salt/wrapped key + every namespace's
        ciphertext, changing nothing. The client decrypts with the old
        master key and re-encrypts under the new password BEFORE the
        reset call, so a crash mid-flow changes nothing."""
        email = _email(body.get("email"))
        recovery = _proof(body.get("recoveryProof"), "recoveryProof")
        row = self._account(email)
        denied = self._proof_gate(email, recovery, row,
                                  "recovery_hash", "recovery key")
        if denied:
            return denied
        return 200, {"salt": row["salt"],
                     "wrappedKey": json.loads(row["wrapped_key"]),
                     "records": {ns: self._records(email, ns)
                                 for ns in NAMESPACES},
                     "expected": self._expected(email)}

    def _reset_begin(self, body):
        """POST /api/account/reset {email} -> {salt, wrappedKey}. The
        wrapped blob is useless without the 32-byte recovery key;
        unknown emails get deterministic fakes of the same shape."""
        email = _email(body.get("email"))
        row = self._account(email)
        if row:
            return 200, {"salt": row["salt"],
                         "wrappedKey": json.loads(row["wrapped_key"])}
        fake = hmac.new(bytes.fromhex(self.db.execute(
            "SELECT v FROM meta WHERE k='fake_salt_secret'"
        ).fetchone()["v"]), ("anf-fake-wrap-v1:" + email).encode(),
            hashlib.sha256).digest()
        return 200, {"salt": self._fake_salt(email),
                     "wrappedKey": {"iv": _b64e(fake[:12]),
                                    "ciphertext": _b64e(fake + fake[:16])}}

    def _commit_reset(self, email, salt, proof, wrapped, recovery_hash,
                      device_name, records=None, expected_salt=None,
                      expected=None):
        """Swap credentials AND re-encrypted records in ONE transaction.

        The reset commit carries the records for every namespace,
        re-encrypted under the new master key, so a crash or failure
        anywhere mid-commit rolls everything back: old credentials and
        old-key records stay intact together, never a mix. The record
        set must cover the stored set (every stored id present, same
        tombstones, version vector advanced by exactly one writer
        increment, and `expected` echoing the digest of every stored
        envelope the client re-encrypted) or nothing changes and the
        client retries from a fresh prepare — a concurrent edit,
        including a same-vv winner that replaced ciphertext without
        moving the vector, can never be silently dropped or stranded
        under the old key. Extra ids are the client's unsynced local
        edits, re-encrypted in the same commit instead of dropped.
        A commit without
        records (older client shape) is accepted only when the account
        holds no records at all; otherwise it fails closed.
        recovery_hash=None keeps the stored one."""
        proof_hash = _scrypt_hash(proof)
        horizon = int((self._now() + 7 * 24 * 3600) * 1000)
        if records is not None and any(
                r["updatedAt"] > horizon
                for recs in records.values() for r in recs):
            raise ValueError("updatedAt too far in the future")
        if self.db.in_transaction:
            raise RuntimeError("reset commit inside an open transaction")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            existing = {ns: {r["id"]: r for r in self._records(email, ns)}
                        for ns in NAMESPACES}
            held = sum(len(v) for v in existing.values())
            if records is None and held:
                self.db.rollback()
                return 409, {"error":
                    "this reset did not include the re-encrypted "
                    "records, so nothing was changed; update the app "
                    "and retry the reset"}
            if records is not None and held:
                if expected is None or any(
                        set(expected[ns]) != set(existing[ns])
                        or any(expected[ns][rid] != _record_digest(old)
                               for rid, old in existing[ns].items())
                        for ns in NAMESPACES):
                    self.db.rollback()
                    return 409, {"error":
                        "synced records changed during the reset, "
                        "so nothing was changed; update the app "
                        "and retry the reset"}
            if records is not None:
                for ns in NAMESPACES:
                    incoming = {r["id"]: r for r in records[ns]}
                    if not set(existing[ns]) <= set(incoming):
                        self.db.rollback()
                        return 409, {"error":
                            "synced records changed during the reset, "
                            "so nothing was changed; retry the reset"}
                    for rid, old in existing[ns].items():
                        rec = incoming[rid]
                        if (rec["tombstone"] != old["tombstone"]
                                or rec["updatedAt"] < old["updatedAt"]
                                or not _one_vv_increment(old["vv"],
                                                         rec["vv"])):
                            self.db.rollback()
                            return 409, {"error":
                                "synced records changed during the "
                                "reset, so nothing was changed; "
                                "retry the reset"}
            if recovery_hash is None:
                cur = self.db.execute(
                    "UPDATE accounts SET salt=?, proof_hash=?, "
                    "wrapped_key=? WHERE email=? AND salt=?",
                    (salt, proof_hash, json.dumps(wrapped), email,
                     expected_salt))
            else:
                cur = self.db.execute(
                    "UPDATE accounts SET salt=?, proof_hash=?, "
                    "recovery_hash=?, wrapped_key=? "
                    "WHERE email=? AND salt=?",
                    (salt, proof_hash, recovery_hash,
                     json.dumps(wrapped), email, expected_salt))
            if not cur.rowcount:
                self.db.rollback()
                return 409, {"error":
                    "account credentials changed during the reset, "
                    "so nothing was changed; retry the reset"}
            if records is not None:
                for ns in NAMESPACES:
                    for rec in records[ns]:
                        self.db.execute(
                            "INSERT OR REPLACE INTO records "
                            "VALUES(?,?,?,?,?,?,?,?,?)",
                            (email, ns, rec["id"],
                             json.dumps(rec["vv"]), rec["updatedAt"],
                             int(rec["tombstone"]), rec["iv"],
                             rec["ciphertext"], rec.get("deviceId")))
            self.db.execute("DELETE FROM sessions WHERE email = ?", (email,))
            self.db.execute(
                "UPDATE devices SET revoked=1 WHERE email = ?", (email,))
            token, device_id = self._new_session(email, device_name)
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        return 200, {"token": token, "deviceId": device_id,
                     "recordsReencrypted":
                         sum(len(v) for v in records.values())
                         if records is not None else 0}

    def _reset(self, body):
        if set(body) <= {"email"}:
            return self._reset_begin(body)
        if "oldAuthProof" in body:
            return self._reset_with_old_proof(body)
        if not any(k in body for k in
                   ("newSalt", "newAuthProof", "newRecoveryProof")):
            if not any(k in body for k in ("salt", "authProof", "wrappedKey")):
                return self._reset_recovery_begin(body)
            return self._reset_recovery_commit(body)
        """Recovery-key reset commit (AnFRoom shape): proof of the
        recovery key, new password proof/salt, master key re-wrapped
        under the (same or new) recovery key, and `records` carrying
        every namespace re-encrypted under the new key — swapped with
        the credentials in one transaction (see _commit_reset). All
        old sessions die here."""
        email = _email(body.get("email"))
        recovery = _proof(body.get("recoveryProof"), "recoveryProof")
        new_proof = _proof(body.get("newAuthProof"), "newAuthProof")
        new_recovery = _proof(body.get("newRecoveryProof"),
                              "newRecoveryProof")
        if len(_b64d(body.get("newSalt"), 64)) != 16:
            raise ValueError("newSalt must be 16 bytes")
        wrapped = _validate_wrapped(body.get("wrappedKey"))
        row = self._account(email)
        denied = self._proof_gate(email, recovery, row,
                                  "recovery_hash", "recovery key")
        if denied:
            return denied
        return self._commit_reset(
            email, _canon(body["newSalt"], 64), new_proof, wrapped,
            _scrypt_hash(new_recovery),
            _device_name(body.get("deviceName")),
            records=_validate_reset_records(body.get("records")),
            expected_salt=row["salt"],
            expected=_validate_expected(body.get("expected")))

    def _reset_recovery_begin(self, body):
        """Lane B first reset call {email, recoveryProof, deviceName}:
        proof of the recovery key earns a session plus the old
        salt/wrappedKey, so the client can download and re-encrypt
        every namespace before committing new credentials. The
        session is read-only (scope=recovery): downloads and export
        work, record writes and account changes are refused, so no
        client can PUT new-key ciphertext ahead of the atomic
        commit. Wrong proof or unknown
        email: one generic 401, no session, no enumeration."""
        email = _email(body.get("email"))
        recovery = _proof(body.get("recoveryProof"), "recoveryProof")
        row = self._account(email)
        denied = self._proof_gate(email, recovery, row,
                                  "recovery_hash", "recovery key")
        if denied:
            return denied
        with self.db:
            token, device_id = self._new_session(
                email, _device_name(body.get("deviceName")),
                scope="recovery")
        return 200, {"token": token, "deviceId": device_id,
                     "salt": row["salt"],
                     "wrappedKey": json.loads(row["wrapped_key"]),
                     "expected": self._expected(email)}

    def _reset_recovery_commit(self, body):
        """Lane B second reset call {email, recoveryProof, salt,
        authProof, wrappedKey}: same recovery key, new password
        credentials. The stored recovery hash is refreshed from the
        (verified) proof."""
        email = _email(body.get("email"))
        recovery = _proof(body.get("recoveryProof"), "recoveryProof")
        new_proof = _proof(body.get("authProof"))
        if len(_b64d(body.get("salt"), 64)) != 16:
            raise ValueError("salt must be 16 bytes")
        wrapped = _validate_wrapped(body.get("wrappedKey"))
        row = self._account(email)
        denied = self._proof_gate(email, recovery, row,
                                  "recovery_hash", "recovery key")
        if denied:
            return denied
        return self._commit_reset(
            email, _canon(body["salt"], 64), new_proof, wrapped,
            _scrypt_hash(recovery), _device_name(body.get("deviceName")),
            records=_validate_reset_records(body.get("records")),
            expected_salt=row["salt"],
            expected=_validate_expected(body.get("expected")))

    def _reset_with_old_proof(self, body):
        """Recovery unwrap yields the old master key, hence the old
        authProof: that proof authorises swapping in new credentials
        {salt, authProof, wrappedKey}. Sessions/devices revoked. An
        optional recoveryProof backfills the stored recovery hash for
        accounts registered without one (the wrappedKey supplied in
        the same call already decides future recovery, so this grants
        the old-proof holder nothing new)."""
        email = _email(body.get("email"))
        old_proof = _proof(body.get("oldAuthProof"), "oldAuthProof")
        new_proof = _proof(body.get("authProof"))
        if len(_b64d(body.get("salt"), 64)) != 16:
            raise ValueError("salt must be 16 bytes")
        wrapped = _validate_wrapped(body.get("wrappedKey"))
        recovery = body.get("recoveryProof")
        if recovery is not None:
            recovery = _proof(recovery, "recoveryProof")
        row = self._account(email)
        denied = self._proof_gate(email, old_proof, row,
                                  "proof_hash", "recovery key")
        if denied:
            return denied
        return self._commit_reset(
            email, _canon(body["salt"], 64), new_proof, wrapped,
            _scrypt_hash(recovery) if recovery else None,
            _device_name(body.get("deviceName")),
            records=_validate_reset_records(body.get("records")),
            expected_salt=row["salt"],
            expected=_validate_expected(body.get("expected")))

    def _devices(self, headers):
        email, current = self._auth(headers)
        rows = self.db.execute(
            "SELECT id, name, created, last_seen, revoked FROM devices "
            "WHERE email = ? ORDER BY created", (email,)).fetchall()
        return 200, {"devices": [
            {"id": r["id"], "name": r["name"], "created": r["created"],
             "lastSeen": r["last_seen"], "revoked": bool(r["revoked"]),
             "current": r["id"] == current} for r in rows]}

    def _revoke(self, headers, device_id):
        email, _ = self._auth(headers, write=True)
        with self.db:
            cur = self.db.execute(
                "UPDATE devices SET revoked=1 WHERE id=? AND email=?",
                (device_id, email))
            self.db.execute(
                "DELETE FROM sessions WHERE device_id=? AND email=?",
                (device_id, email))
        if not cur.rowcount:
            return 404, {"error": "no such device"}
        return 200, {"revoked": device_id}

    def _signout_everywhere(self, headers):
        email, _ = self._auth(headers, write=True)
        with self.db:
            self.db.execute("DELETE FROM sessions WHERE email = ?", (email,))
            self.db.execute(
                "UPDATE devices SET revoked=1 WHERE email = ?", (email,))
        return 200, {"signedOutEverywhere": True}

    def _export(self, headers):
        email, _ = self._auth(headers)
        row = self._account(email)
        records = {}
        for ns in NAMESPACES:
            records[ns] = self._records(email, ns)
        devices = self._devices(headers)[1]["devices"]
        return 200, {"email": email, "salt": row["salt"],
                     "wrappedKey": json.loads(row["wrapped_key"]),
                     "created": row["created"], "devices": devices,
                     "records": records,
                     "note": "ciphertext only; decrypt locally with your "
                             "password or recovery key"}

    def _delete(self, headers, body):
        email, _ = self._auth(headers, write=True)
        proof = _proof(body.get("authProof"))
        row = self._account(email)
        if not _scrypt_ok(proof, row["proof_hash"]):
            return 401, {"error": "password proof not recognised"}
        with self.db:
            for statement in (
                    "DELETE FROM records WHERE email = ?",
                    "DELETE FROM sessions WHERE email = ?",
                    "DELETE FROM devices WHERE email = ?",
                    "DELETE FROM passkeys WHERE email = ?",
                    "DELETE FROM challenges WHERE email = ?",
                    "DELETE FROM accounts WHERE email = ?"):
                self.db.execute(statement, (email,))
        return 200, {"deleted": True}

    def _records(self, email, ns):
        rows = self.db.execute(
            "SELECT * FROM records WHERE email=? AND ns=? ORDER BY id",
            (email, ns)).fetchall()
        out = []
        for r in rows:
            rec = {"id": r["id"], "vv": json.loads(r["vv"]),
                   "updatedAt": r["updated_at"],
                   "tombstone": bool(r["tombstone"]), "iv": r["iv"],
                   "ciphertext": r["ciphertext"]}
            if r["device_id"]:
                rec["deviceId"] = r["device_id"]
            out.append(rec)
        return out

    def _sync_get(self, headers, ns):
        email, _ = self._auth(headers)
        return 200, {"records": self._records(email, ns),
                     "expected": {r["id"]: _record_digest(r)
                                  for r in self._records(email, ns)}}

    def _sync_put(self, headers, ns, body):
        email, _ = self._auth(headers, write=True)
        incoming = body.get("records")
        if not isinstance(incoming, list) \
                or len(incoming) > MAX_RECORDS_PER_PUT:
            raise ValueError("records must be a list of at most "
                             f"{MAX_RECORDS_PER_PUT}")
        validated = [_validate_record(r) for r in incoming]
        horizon = int((self._now() + 7 * 24 * 3600) * 1000)
        if any(r["updatedAt"] > horizon for r in validated):
            raise ValueError("updatedAt too far in the future")
        held = self.db.execute(
            "SELECT COUNT(*) c FROM records WHERE email=? AND ns=?",
            (email, ns)).fetchone()["c"]
        if held + len(validated) > 10_000:
            raise ValueError("namespace record cap reached")
        receipts = []
        with self.db:
            # Tombstones retained 90 days, then purged.
            cutoff_ms = int((self._now() - TOMBSTONE_TTL) * 1000)
            self.db.execute(
                "DELETE FROM records WHERE email=? AND ns=? "
                "AND tombstone=1 AND updated_at < ?",
                (email, ns, cutoff_ms))
            existing = {r["id"]: r for r in self._records(email, ns)}
            for rec in validated:
                winner, receipt = merge_records(existing.get(rec["id"]), rec)
                if receipt:
                    receipts.append(receipt)
                self.db.execute(
                    "INSERT OR REPLACE INTO records VALUES(?,?,?,?,?,?,?,?,?)",
                    (email, ns, winner["id"], json.dumps(winner["vv"]),
                     winner["updatedAt"], int(winner["tombstone"]),
                     winner["iv"], winner["ciphertext"],
                     winner.get("deviceId")))
                existing[winner["id"]] = winner
        return 200, {"records": self._records(email, ns),
                     "receipts": receipts}

    # passkeys
    def _challenge(self, email, kind):
        challenge = secrets.token_bytes(32)
        cid = secrets.token_hex(16)
        with self.db:
            self.db.execute(
                "INSERT INTO challenges VALUES(?,?,?,?,?)",
                (cid, email, kind, _b64url_e(challenge),
                 int(self._now()) + CHALLENGE_TTL))
        return cid, _b64url_e(challenge)

    def _take_challenge(self, cid, email, kind):
        if cid:
            row = self.db.execute(
                "SELECT * FROM challenges WHERE id = ?", (cid,)).fetchone()
        else:  # clients that do not echo challengeId: latest for kind
            row = self.db.execute(
                "SELECT * FROM challenges WHERE email=? AND kind=? "
                "ORDER BY expires DESC LIMIT 1", (email, kind)).fetchone()
            cid = row["id"] if row else ""
        with self.db:
            self.db.execute("DELETE FROM challenges WHERE id = ?", (cid,))
        if (not row or row["email"] != email or row["kind"] != kind
                or row["expires"] < self._now()):
            raise ValueError("challenge expired or unknown; start again")
        return row["challenge"]

    def _client_data(self, raw_b64url, expect_type, challenge_b64url):
        raw = _b64url_d(raw_b64url)
        data = json.loads(raw)
        if data.get("type") != expect_type:
            raise ValueError("wrong ceremony type")
        if not hmac.compare_digest(str(data.get("challenge", "")),
                                   challenge_b64url):
            raise ValueError("challenge mismatch")
        if self.rp_origin and data.get("origin") != self.rp_origin:
            raise ValueError("origin mismatch")
        return raw

    def _passkey_register_options(self, headers):
        email, _ = self._auth(headers, write=True)
        cid, challenge = self._challenge(email, "register")
        existing = [r["cred_id"] for r in self.db.execute(
            "SELECT cred_id FROM passkeys WHERE email = ?", (email,))]
        return 200, {"challengeId": cid, "challenge": challenge,
                     "rp": {"id": self.rp_id, "name": "Always & Forever"},
                     "user": {"id": _b64url_e(
                         hashlib.sha256(email.encode()).digest()),
                              "name": email, "displayName": email},
                     "pubKeyCredParams": [{"type": "public-key", "alg": -7}],
                     "excludeCredentials": [
                         {"type": "public-key", "id": c} for c in existing],
                     "authenticatorSelection": {
                         "residentKey": "preferred",
                         "userVerification": "preferred"},
                     "timeout": CHALLENGE_TTL * 1000,
                     "attestation": "none"}

    def _passkey_register_verify(self, headers, body):
        email, _ = self._auth(headers, write=True)
        resp = (body.get("credential") or {}).get("response") or body
        challenge = self._take_challenge(
            str(body.get("challengeId", "")), email, "register")
        client_raw = self._client_data(resp.get("clientDataJSON"),
                                       "webauthn.create", challenge)
        attestation, _ = _cbor(_b64url_d(resp.get("attestationObject")))
        if not isinstance(attestation, dict):
            raise ValueError("bad attestation")
        fmt = attestation.get("fmt")
        auth_data = attestation.get("authData")
        if not isinstance(auth_data, bytes):
            raise ValueError("bad attestation")
        _, sign_count, cred_id, pub_xy = _parse_auth_data(
            auth_data, self.rp_id, need_attested=True)
        if fmt == "packed":
            stmt = attestation.get("attStmt") or {}
            if stmt.get("alg") != -7 or not es256_verify(
                    pub_xy, auth_data + hashlib.sha256(client_raw).digest(),
                    stmt.get("sig") or b""):
                raise ValueError("packed attestation signature invalid")
        elif fmt != "none":
            raise ValueError(f"attestation format {fmt!r} not supported; "
                             "refusing rather than faking verification")
        cred_b64 = _b64url_e(cred_id)
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO passkeys VALUES(?,?,?,?,?,?)",
                (cred_b64, email, format(pub_xy[0], "064x"),
                 format(pub_xy[1], "064x"), sign_count, int(self._now())))
        return 201, {"credentialId": cred_b64,
                     "note": "passkey signs in; decryption still needs "
                             "your password or recovery key"}

    def _passkey_login_options(self, body):
        email = _email(body.get("email"))
        cid, challenge = self._challenge(email, "login")
        creds = [r["cred_id"] for r in self.db.execute(
            "SELECT cred_id FROM passkeys WHERE email = ?", (email,))]
        return 200, {"challengeId": cid, "challenge": challenge,
                     "rpId": self.rp_id,
                     "allowCredentials": [
                         {"type": "public-key", "id": c} for c in creds],
                     "userVerification": "preferred",
                     "timeout": CHALLENGE_TTL * 1000}

    def _passkey_login_verify(self, body):
        email = _email(body.get("email"))
        challenge = self._take_challenge(
            str(body.get("challengeId", "")), email, "login")
        cred_id = body.get("credentialId") or \
            (body.get("credential") or {}).get("id")
        resp = (body.get("credential") or {}).get("response") or body
        row = self.db.execute(
            "SELECT * FROM passkeys WHERE cred_id = ? AND email = ?",
            (cred_id, email)).fetchone()
        if not row:
            return 401, {"error": "passkey not recognised"}
        client_raw = self._client_data(resp.get("clientDataJSON"),
                                       "webauthn.get", challenge)
        auth_data = _b64url_d(resp.get("authenticatorData"))
        _, sign_count, _, _ = _parse_auth_data(
            auth_data, self.rp_id, need_attested=False)
        pub_xy = (int(row["pub_x"], 16), int(row["pub_y"], 16))
        if not es256_verify(
                pub_xy, auth_data + hashlib.sha256(client_raw).digest(),
                _b64url_d(resp.get("signature"))):
            return 401, {"error": "passkey signature invalid"}
        if sign_count and row["sign_count"] \
                and sign_count <= row["sign_count"]:
            return 401, {"error": "passkey counter went backwards; "
                                  "possible cloned authenticator"}
        with self.db:
            self.db.execute(
                "UPDATE passkeys SET sign_count=? WHERE cred_id=?",
                (sign_count, cred_id))
            token, device_id = self._new_session(
                email, _device_name(body.get("deviceName")))
        account = self._account(email)
        return 200, {"token": token, "deviceId": device_id,
                     "wrappedKey": json.loads(account["wrapped_key"]),
                     "note": "signed in with passkey; enter your password "
                             "or recovery key to decrypt synced data"}

    # router
    def handle(self, method, path, headers=None, body=None):
        headers = {str(k).lower(): v for k, v in (headers or {}).items()}
        body = body if isinstance(body, dict) else {}
        with self.lock:
            try:
                return self._route(method.upper(), path, headers, body)
            except PermissionError as e:
                return 401, {"error": str(e)}
            except sqlite3.IntegrityError:
                return 409, {"error": "conflict; sign in instead"}
            except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
                return 400, {"error": str(e) or "bad request"}

    def _route(self, method, path, headers, body):
        if path == "/api/account/register" and method == "POST":
            return self._register(body)
        if path == "/api/account/salt" and method == "POST":
            return self._salt(body)
        if path == "/api/account/login" and method == "POST":
            return self._login(body)
        if path == "/api/account/verify" and method == "POST":
            return self._verify(body)
        if path == "/api/account/reset/prepare" and method == "POST":
            return self._reset_prepare(body)
        if path == "/api/account/reset" and method == "POST":
            return self._reset(body)
        if path == "/api/account/devices" and method == "GET":
            return self._devices(headers)
        m = re.match(r"^/api/account/devices/([A-Za-z0-9._-]+)/revoke$",
                     path)
        if m and method == "POST":
            return self._revoke(headers, m.group(1))
        if path == "/api/account/signout-everywhere" and method == "POST":
            return self._signout_everywhere(headers)
        if path == "/api/account/export" and method == "GET":
            return self._export(headers)
        if path == "/api/account" and method == "DELETE":
            return self._delete(headers, body)
        if path == "/api/account/passkey/register/options" \
                and method == "POST":
            return self._passkey_register_options(headers)
        if path == "/api/account/passkey/register/verify" \
                and method == "POST":
            return self._passkey_register_verify(headers, body)
        if path == "/api/account/passkey/login/options" and method == "POST":
            return self._passkey_login_options(body)
        if path == "/api/account/passkey/login/verify" and method == "POST":
            return self._passkey_login_verify(body)
        m = re.match(r"^/api/sync/([a-z]+)$", path)
        if m:
            if m.group(1) not in NAMESPACES:
                return 404, {"error": "unknown namespace"}
            if method == "GET":
                return self._sync_get(headers, m.group(1))
            if method == "PUT":
                return self._sync_put(headers, m.group(1), body)
        return 404, {"error": "not found"}


def is_account_path(path):
    return path.startswith("/api/account") or path.startswith("/api/sync/")


def default_store():
    path = os.environ.get("ANFROOM_ACCOUNT_DB", "account-sync.db")
    return AccountSync(path)
