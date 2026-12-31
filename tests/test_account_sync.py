"""Account sync: synthetic two-device proof, ciphertext-only store.

Mirrors the client crypto (PBKDF2 600k, authProof, AES-256-GCM with
AAD namespace/recordId) so a wrong password demonstrably cannot
decrypt. AES-GCM checks need the `cryptography` package (CI installs
requirements-e2ee.txt); the rest is stdlib.
"""
import base64, hashlib, json, os, secrets, unittest

from kevoroom.account_sync import AccountSync, merge_records

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.exceptions import InvalidTag
except ImportError:  # pragma: no cover
    AESGCM = None

EMAIL = "user@example.com"
PASSWORD = "correct horse battery staple"
MARKER = "PLAINTEXT-MARKER-identity-profile"


def b64(raw):
    return base64.b64encode(raw).decode()


def unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def b64u(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def master_key(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt,
                               600_000, 32)


def auth_proof(key):
    return hashlib.sha256(key + b"anf-auth-v1").hexdigest()


def recovery_proof(recovery):
    return hashlib.sha256(recovery + b"anf-recovery-v1").hexdigest()


def wrap(key_bytes, wrapping_key):
    iv = secrets.token_bytes(12)
    if AESGCM:
        ct = AESGCM(wrapping_key).encrypt(iv, key_bytes, b"anf-wrap-v1")
    else:  # shape-only stand-in when cryptography is absent
        ct = bytes(a ^ b for a, b in zip(key_bytes, wrapping_key * 2))
    return {"iv": b64(iv), "ciphertext": b64(ct)}


def encrypt_record(key, ns, rid, plaintext, vv, updated, tombstone=False):
    iv = secrets.token_bytes(12)
    if AESGCM:
        ct = AESGCM(key).encrypt(iv, plaintext.encode(),
                                 f"{ns}/{rid}".encode())
    else:
        ct = hashlib.sha256(plaintext.encode()).digest()
    return {"id": rid, "vv": vv, "updatedAt": updated,
            "tombstone": tombstone, "iv": b64(iv), "ciphertext": b64(ct)}


def reencrypted_records(key, held, writer="dev-reset"):
    """held: {ns: [record]} -> same set re-encrypted under key,
    vv advanced by one writer increment (the atomic reset shape)."""
    out = {}
    for ns in ("anf", "books", "spanish", "kevoroom"):
        out[ns] = []
        for rec in held.get(ns, []):
            vv = dict(rec["vv"])
            vv[writer] = vv.get(writer, 0) + 1
            fresh = encrypt_record(key, ns, rec["id"], MARKER, vv,
                                   max(rec["updatedAt"], 5000),
                                   tombstone=rec["tombstone"])
            fresh["deviceId"] = writer
            out[ns].append(fresh)
    return out


class AccountSyncTests(unittest.TestCase):
    def setUp(self):
        self.srv = AccountSync()
        self.salt = secrets.token_bytes(16)
        self.key = master_key(PASSWORD, self.salt)
        self.recovery = secrets.token_bytes(32)
        self.wrap_key = hashlib.pbkdf2_hmac(
            "sha256", self.recovery, self.salt, 600_000, 32)
        status, out = self.srv.handle("POST", "/api/account/register", {}, {
            "email": EMAIL, "salt": b64(self.salt),
            "authProof": auth_proof(self.key),
            "recoveryProof": recovery_proof(self.recovery),
            "wrappedKey": wrap(self.key, self.wrap_key),
            "deviceName": "device A"})
        self.assertEqual(status, 201, out)
        self.token_a, self.dev_a = out["token"], out["deviceId"]

    def auth(self, token):
        return {"Authorization": f"Bearer {token}"}

    def login_b(self, password=PASSWORD):
        _, salt_out = self.srv.handle("POST", "/api/account/salt", {},
                                      {"email": EMAIL})
        key = master_key(password, unb64(salt_out["salt"]))
        return self.srv.handle("POST", "/api/account/login", {}, {
            "email": EMAIL, "authProof": auth_proof(key),
            "deviceName": "device B"})

    def test_register_login_wrong_proof(self):
        status, out = self.login_b()
        self.assertEqual(status, 200, out)
        self.assertIn("wrappedKey", out)
        status, _ = self.login_b("wrong password")
        self.assertEqual(status, 401)
        status, _ = self.srv.handle("POST", "/api/account/register", {}, {
            "email": EMAIL, "salt": b64(self.salt),
            "authProof": auth_proof(self.key),
            "recoveryProof": recovery_proof(self.recovery),
            "wrappedKey": wrap(self.key, self.wrap_key)})
        self.assertEqual(status, 409)

    def test_salt_no_enumeration(self):
        _, known = self.srv.handle("POST", "/api/account/salt", {},
                                   {"email": EMAIL})
        _, fake1 = self.srv.handle("POST", "/api/account/salt", {},
                                   {"email": "nobody@example.com"})
        _, fake2 = self.srv.handle("POST", "/api/account/salt", {},
                                   {"email": "nobody@example.com"})
        self.assertEqual(known["salt"], b64u(self.salt))
        self.assertEqual(fake1["salt"], fake2["salt"])  # deterministic
        self.assertEqual(len(unb64(fake1["salt"])), 16)
        self.assertNotEqual(fake1["salt"], known["salt"])

    def test_two_device_sync_and_tombstone(self):
        _, b = self.login_b()
        rec = encrypt_record(self.key, "kevoroom", "identity", MARKER,
                             {self.dev_a: 1}, 1000)
        status, out = self.srv.handle(
            "PUT", "/api/sync/kevoroom", self.auth(self.token_a),
            {"records": [rec]})
        self.assertEqual(status, 200, out)
        self.assertEqual(out["receipts"], [])
        status, out = self.srv.handle(
            "GET", "/api/sync/kevoroom", self.auth(b["token"]))
        self.assertEqual([r["id"] for r in out["records"]], ["identity"])
        if AESGCM:
            got = out["records"][0]
            plain = AESGCM(self.key).decrypt(
                unb64(got["iv"]),
                unb64(got["ciphertext"]), b"kevoroom/identity")
            self.assertEqual(plain.decode(), MARKER)
            wrong = master_key("wrong password", self.salt)
            with self.assertRaises(InvalidTag):
                AESGCM(wrong).decrypt(unb64(got["iv"]),
                                      unb64(got["ciphertext"]),
                                      b"kevoroom/identity")
        tomb = encrypt_record(self.key, "kevoroom", "identity", "",
                              {self.dev_a: 2}, 2000, tombstone=True)
        self.srv.handle("PUT", "/api/sync/kevoroom",
                        self.auth(self.token_a), {"records": [tomb]})
        _, out = self.srv.handle("GET", "/api/sync/kevoroom",
                                 self.auth(b["token"]))
        self.assertTrue(out["records"][0]["tombstone"])

    def test_merge_dominance_concurrent_receipt(self):
        base = {"id": "r", "vv": {"dev-a": 1}, "updatedAt": 100,
                "tombstone": False, "iv": b64(b"0" * 12),
                "ciphertext": b64(b"a")}
        newer = dict(base, vv={"dev-a": 2}, updatedAt=50,
                     ciphertext=b64(b"b"))
        winner, receipt = merge_records(base, newer)
        self.assertIs(winner, newer)          # dominance beats clock
        self.assertIsNone(receipt)
        winner, receipt = merge_records(newer, base)
        self.assertIs(winner, newer)
        self.assertEqual(receipt["reason"], "dominated")
        left = dict(base, vv={"dev-a": 2}, updatedAt=300,
                    ciphertext=b64(b"L"))
        right = dict(base, vv={"dev-b": 1}, updatedAt=200,
                     ciphertext=b64(b"R"))
        winner, receipt = merge_records(left, right)
        self.assertIs(winner, left)           # concurrent -> LWW
        self.assertEqual(receipt["reason"], "concurrent")
        self.assertEqual(receipt["loserVv"], {"dev-b": 1})
        # Concurrent through the API surfaces the receipt, no silent loss.
        self.srv.handle("PUT", "/api/sync/books", self.auth(self.token_a),
                        {"records": [dict(left, id="note")]})
        _, out = self.srv.handle("PUT", "/api/sync/books",
                                 self.auth(self.token_a),
                                 {"records": [dict(right, id="note")]})
        self.assertEqual(len(out["receipts"]), 1)
        self.assertEqual(out["receipts"][0]["id"], "note")

    def test_revoke_and_signout_everywhere(self):
        _, b = self.login_b()
        status, out = self.srv.handle("GET", "/api/account/devices",
                                      self.auth(self.token_a))
        self.assertEqual(status, 200)
        self.assertEqual(len(out["devices"]), 2)
        self.srv.handle("POST",
                        f"/api/account/devices/{b['deviceId']}/revoke",
                        self.auth(self.token_a))
        status, _ = self.srv.handle("GET", "/api/sync/kevoroom",
                                    self.auth(b["token"]))
        self.assertEqual(status, 401)
        self.srv.handle("POST", "/api/account/signout-everywhere",
                        self.auth(self.token_a))
        status, _ = self.srv.handle("GET", "/api/account/devices",
                                    self.auth(self.token_a))
        self.assertEqual(status, 401)

    def test_export_and_delete_wipes(self):
        rec = encrypt_record(self.key, "spanish", "progress", MARKER,
                             {self.dev_a: 1}, 1000)
        self.srv.handle("PUT", "/api/sync/spanish", self.auth(self.token_a),
                        {"records": [rec]})
        status, out = self.srv.handle("GET", "/api/account/export",
                                      self.auth(self.token_a))
        self.assertEqual(status, 200)
        self.assertEqual(len(out["records"]["spanish"]), 1)
        self.assertNotIn(MARKER, json.dumps(out))
        status, _ = self.srv.handle(
            "DELETE", "/api/account", self.auth(self.token_a),
            {"authProof": auth_proof(master_key("nope", self.salt))})
        self.assertEqual(status, 401)
        status, _ = self.srv.handle(
            "DELETE", "/api/account", self.auth(self.token_a),
            {"authProof": auth_proof(self.key)})
        self.assertEqual(status, 200)
        for statement in (
                "SELECT COUNT(*) c FROM accounts",
                "SELECT COUNT(*) c FROM devices",
                "SELECT COUNT(*) c FROM sessions",
                "SELECT COUNT(*) c FROM records",
                "SELECT COUNT(*) c FROM passkeys"):
            count = self.srv.db.execute(statement).fetchone()["c"]
            self.assertEqual(count, 0, statement)
        status, _ = self.login_b()
        self.assertEqual(status, 401)

    def test_server_store_ciphertext_only(self):
        rec = encrypt_record(self.key, "anf", "note-1", MARKER,
                             {self.dev_a: 1}, 1000)
        self.srv.handle("PUT", "/api/sync/anf", self.auth(self.token_a),
                        {"records": [rec]})
        dump = "\n".join(self.srv.db.iterdump())
        for secret in (MARKER, PASSWORD, auth_proof(self.key),
                       self.token_a, self.recovery.hex()):
            self.assertNotIn(secret, dump)

    def test_recovery_reset_rewrap(self):
        new_salt = secrets.token_bytes(16)
        new_key = master_key("a brand new password", new_salt)
        status, out = self.srv.handle("POST", "/api/account/reset", {}, {
            "email": EMAIL,
            "recoveryProof": recovery_proof(secrets.token_bytes(32)),
            "newSalt": b64(new_salt), "newAuthProof": auth_proof(new_key),
            "newRecoveryProof": recovery_proof(self.recovery),
            "wrappedKey": wrap(new_key, self.wrap_key)})
        self.assertEqual(status, 401)  # wrong recovery key
        status, out = self.srv.handle("POST", "/api/account/reset", {}, {
            "email": EMAIL, "recoveryProof": recovery_proof(self.recovery),
            "newSalt": b64(new_salt), "newAuthProof": auth_proof(new_key),
            "newRecoveryProof": recovery_proof(self.recovery),
            "wrappedKey": wrap(new_key, self.wrap_key),
            "deviceName": "device A"})
        self.assertEqual(status, 200, out)
        status, _ = self.srv.handle("GET", "/api/account/devices",
                                    self.auth(self.token_a))
        self.assertEqual(status, 401)  # old sessions revoked
        status, _ = self.login_b()     # old password dead
        self.assertEqual(status, 401)
        status, _ = self.login_b("a brand new password")
        self.assertEqual(status, 200)

    def test_reset_prepare_hands_back_ciphertext_only(self):
        rec = encrypt_record(self.key, "books", "progress", MARKER,
                             {self.dev_a: 1}, 1000)
        self.srv.handle("PUT", "/api/sync/books", self.auth(self.token_a),
                        {"records": [rec]})
        status, _ = self.srv.handle(
            "POST", "/api/account/reset/prepare", {},
            {"email": EMAIL,
             "recoveryProof": recovery_proof(secrets.token_bytes(32))})
        self.assertEqual(status, 401)
        status, out = self.srv.handle(
            "POST", "/api/account/reset/prepare", {},
            {"email": EMAIL,
             "recoveryProof": recovery_proof(self.recovery)})
        self.assertEqual(status, 200)
        self.assertEqual(len(out["records"]["books"]), 1)
        self.assertNotIn(MARKER, json.dumps(out))

    def test_namespace_and_shape_validation(self):
        status, _ = self.srv.handle("GET", "/api/sync/nope",
                                    self.auth(self.token_a))
        self.assertEqual(status, 404)
        status, _ = self.srv.handle(
            "PUT", "/api/sync/anf", self.auth(self.token_a),
            {"records": [{"id": "x", "vv": {}, "updatedAt": 1,
                          "tombstone": False, "iv": b64(b"0" * 12),
                          "ciphertext": b64(b"c")}]})
        self.assertEqual(status, 400)
        status, _ = self.srv.handle("GET", "/api/sync/anf", {})
        self.assertEqual(status, 401)
        far_future = encrypt_record(self.key, "anf", "x", MARKER,
                                    {self.dev_a: 1}, 9_999_999_999_999)
        status, _ = self.srv.handle("PUT", "/api/sync/anf",
                                    self.auth(self.token_a),
                                    {"records": [far_future]})
        self.assertEqual(status, 400)  # LWW poisoning refused


# --- passkey ceremony, signed in pure Python -------------------------------
def _cbor_head(major, arg):
    if arg < 24:
        return bytes([(major << 5) | arg])
    if arg < 256:
        return bytes([(major << 5) | 24, arg])
    return bytes([(major << 5) | 25]) + arg.to_bytes(2, "big")


def _cbor_bytes(raw):
    return _cbor_head(2, len(raw)) + raw


def _cbor_text(text):
    return _cbor_head(3, len(text)) + text.encode()


def _cbor_int(value):
    return _cbor_head(0, value) if value >= 0 else _cbor_head(1, -1 - value)


def _cbor_map(pairs):
    out = _cbor_head(5, len(pairs))
    for key, value in pairs:
        out += key + value
    return out


class PasskeyTests(unittest.TestCase):
    def setUp(self):
        from kevoroom.account_sync import _ec_mul, _G, _N
        self._ec_mul, self._N = _ec_mul, _N
        self.srv = AccountSync(rp_id="localhost")
        salt = secrets.token_bytes(16)
        key = master_key(PASSWORD, salt)
        recovery = secrets.token_bytes(32)
        _, out = self.srv.handle("POST", "/api/account/register", {}, {
            "email": EMAIL, "salt": b64(salt),
            "authProof": auth_proof(key),
            "recoveryProof": recovery_proof(recovery),
            "wrappedKey": wrap(key, key), "deviceName": "device A"})
        self.token = out["token"]
        self.priv = secrets.randbelow(_N - 1) + 1
        self.pub = _ec_mul(self.priv, _G)
        self.cred_id = secrets.token_bytes(16)

    def b64url(self, raw):
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    def sign(self, message):
        digest = int.from_bytes(hashlib.sha256(message).digest(), "big")
        while True:
            k = secrets.randbelow(self._N - 1) + 1
            r = self._ec_mul(k, __import__(
                "kevoroom.account_sync", fromlist=["_G"])._G)[0] % self._N
            if not r:
                continue
            s = pow(k, -1, self._N) * (digest + r * self.priv) % self._N
            if s:
                break
        def der_int(v):
            raw = v.to_bytes((v.bit_length() + 8) // 8, "big")
            return b"\x02" + bytes([len(raw)]) + raw
        body = der_int(r) + der_int(s)
        return b"\x30" + bytes([len(body)]) + body

    def client_data(self, ceremony, challenge):
        return json.dumps({"type": ceremony, "challenge": challenge,
                           "origin": "http://localhost:8765"}).encode()

    def register_passkey(self):
        _, opts = self.srv.handle(
            "POST", "/api/account/passkey/register/options",
            {"Authorization": f"Bearer {self.token}"})
        cose = _cbor_map([
            (_cbor_int(1), _cbor_int(2)), (_cbor_int(3), _cbor_int(-7)),
            (_cbor_int(-1), _cbor_int(1)),
            (_cbor_int(-2), _cbor_bytes(self.pub[0].to_bytes(32, "big"))),
            (_cbor_int(-3), _cbor_bytes(self.pub[1].to_bytes(32, "big")))])
        auth_data = (hashlib.sha256(b"localhost").digest() + b"\x45"
                     + (0).to_bytes(4, "big") + bytes(16)
                     + len(self.cred_id).to_bytes(2, "big")
                     + self.cred_id + cose)
        attestation = _cbor_map([
            (_cbor_text("fmt"), _cbor_text("none")),
            (_cbor_text("attStmt"), _cbor_map([])),
            (_cbor_text("authData"), _cbor_bytes(auth_data))])
        return self.srv.handle(
            "POST", "/api/account/passkey/register/verify",
            {"Authorization": f"Bearer {self.token}"},
            {"challengeId": opts["challengeId"],
             "clientDataJSON": self.b64url(
                 self.client_data("webauthn.create", opts["challenge"])),
             "attestationObject": self.b64url(attestation)})

    def test_passkey_register_login_and_tamper_fails_closed(self):
        status, out = self.register_passkey()
        self.assertEqual(status, 201, out)
        _, opts = self.srv.handle(
            "POST", "/api/account/passkey/login/options", {},
            {"email": EMAIL})
        self.assertEqual(len(opts["allowCredentials"]), 1)
        client = self.client_data("webauthn.get", opts["challenge"])
        auth_data = (hashlib.sha256(b"localhost").digest() + b"\x05"
                     + (1).to_bytes(4, "big"))
        signature = self.sign(auth_data + hashlib.sha256(client).digest())
        body = {"email": EMAIL, "challengeId": opts["challengeId"],
                "credentialId": self.b64url(self.cred_id),
                "clientDataJSON": self.b64url(client),
                "authenticatorData": self.b64url(auth_data),
                "signature": self.b64url(signature),
                "deviceName": "passkey device"}
        status, out = self.srv.handle(
            "POST", "/api/account/passkey/login/verify", {}, body)
        self.assertEqual(status, 200, out)
        self.assertIn("token", out)
        # Tampered signature on a fresh challenge: refused, no session.
        _, opts = self.srv.handle(
            "POST", "/api/account/passkey/login/options", {},
            {"email": EMAIL})
        client = self.client_data("webauthn.get", opts["challenge"])
        bad = bytearray(self.sign(auth_data
                                  + hashlib.sha256(client).digest()))
        bad[-1] ^= 1
        status, out = self.srv.handle(
            "POST", "/api/account/passkey/login/verify", {},
            dict(body, challengeId=opts["challengeId"],
                 clientDataJSON=self.b64url(client),
                 signature=self.b64url(bytes(bad))))
        self.assertEqual(status, 401)
        self.assertNotIn("token", out)


class CrossAppShapeTests(unittest.TestCase):
    """Shapes other app lanes emit: base64url, colon record ids, no
    recoveryProof at register, reset begin/oldAuthProof, passkey
    credential envelope."""

    def b64u(self, raw):
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    def test_spanish_shape_register_sync_reset(self):
        srv = AccountSync()
        salt = secrets.token_bytes(16)
        key = master_key(PASSWORD, salt)
        recovery = secrets.token_bytes(32)
        wrap_key = hashlib.pbkdf2_hmac("sha256", recovery, salt,
                                       600_000, 32)
        wrapped = wrap(key, wrap_key)
        wrapped = {k: self.b64u(base64.b64decode(v))
                   for k, v in wrapped.items()}
        status, out = srv.handle("POST", "/api/account/register", {}, {
            "email": EMAIL, "salt": self.b64u(salt),
            "authProof": auth_proof(key), "wrappedKey": wrapped,
            "deviceName": "phone"})
        self.assertEqual(status, 201, out)
        token, dev = out["token"], out["deviceId"]
        rec = encrypt_record(key, "spanish", "store:anf-spanish-voice",
                             MARKER, {dev: 1}, 1000)
        rec = dict(rec, iv=self.b64u(base64.b64decode(rec["iv"])),
                   ciphertext=self.b64u(base64.b64decode(rec["ciphertext"])))
        status, out = srv.handle(
            "PUT", "/api/sync/spanish",
            {"Authorization": f"Bearer {token}"}, {"records": [rec]})
        self.assertEqual(status, 200, out)
        self.assertEqual(out["records"][0]["id"], "store:anf-spanish-voice")
        # Reset begin: {email} -> {salt, wrappedKey}; unknown = fake.
        status, begin = srv.handle("POST", "/api/account/reset", {},
                                   {"email": EMAIL})
        self.assertEqual(status, 200)
        self.assertEqual(begin["salt"], self.b64u(salt))
        self.assertEqual(begin["wrappedKey"], wrapped)
        status, fake = srv.handle("POST", "/api/account/reset", {},
                                  {"email": "nobody@example.com"})
        self.assertEqual(status, 200)
        self.assertEqual(set(fake), {"salt", "wrappedKey"})
        self.assertNotEqual(fake["salt"], begin["salt"])
        # Complete with oldAuthProof + new credentials.
        new_salt = secrets.token_bytes(16)
        new_key = master_key("a brand new password", new_salt)
        status, out = srv.handle("POST", "/api/account/reset", {}, {
            "email": EMAIL, "oldAuthProof": auth_proof(
                master_key("wrong", salt)),
            "salt": self.b64u(new_salt), "authProof": auth_proof(new_key),
            "wrappedKey": wrapped, "deviceName": "phone"})
        self.assertEqual(status, 401)
        # Old shape (credentials only, records held) fails closed.
        status, out = srv.handle("POST", "/api/account/reset", {}, {
            "email": EMAIL, "oldAuthProof": auth_proof(key),
            "salt": self.b64u(new_salt), "authProof": auth_proof(new_key),
            "wrappedKey": wrapped, "deviceName": "phone"})
        self.assertEqual(status, 409, out)
        # Atomic shape: re-encrypted records for every namespace in
        # the same commit as the new credentials.
        status, out = srv.handle("POST", "/api/account/reset", {}, {
            "email": EMAIL, "oldAuthProof": auth_proof(key),
            "salt": self.b64u(new_salt), "authProof": auth_proof(new_key),
            "wrappedKey": wrapped, "deviceName": "phone",
            "expected": srv._expected(EMAIL),
            "records": reencrypted_records(
                new_key, {"spanish": [dict(rec, vv={dev: 1},
                                           updatedAt=1000,
                                           tombstone=False)]})})
        self.assertEqual(status, 200, out)
        self.assertEqual(out["recordsReencrypted"], 1)
        status, _ = srv.handle("GET", "/api/account/devices",
                               {"Authorization": f"Bearer {token}"})
        self.assertEqual(status, 401)  # old session revoked


class LaneBShapeTests(unittest.TestCase):
    """AnF/AnFBooks client shapes: wrappedKey opaque JSON string,
    standard-base64 salt, record deviceId, two-call recovery reset
    on POST /api/account/reset."""

    def test_lane_b_register_sync_reset(self):
        srv = AccountSync()
        # Salt bytes whose standard base64 contains '+' and '/'.
        salt = bytes([251, 255, 254]) + secrets.token_bytes(13)
        self.assertTrue(set(b64(salt)) & set("+/"))
        key = master_key(PASSWORD, salt)
        recovery = secrets.token_bytes(32)
        wrap_key = hashlib.pbkdf2_hmac("sha256", recovery, salt,
                                       600_000, 32)
        wrapped = wrap(key, wrap_key)
        status, out = srv.handle("POST", "/api/account/register", {}, {
            "email": EMAIL, "salt": b64(salt),
            "authProof": auth_proof(key),
            "recoveryProof": recovery_proof(recovery),
            "wrappedKey": json.dumps({"v": 1, **wrapped}),
            "deviceName": "books phone"})
        self.assertEqual(status, 201, out)
        token, dev = out["token"], out["deviceId"]
        # Salt comes back canonical base64url; wrappedKey as one object.
        _, salt_out = srv.handle("POST", "/api/account/salt", {},
                                 {"email": EMAIL})
        self.assertEqual(salt_out["salt"], b64u(salt))
        status, login = srv.handle("POST", "/api/account/login", {}, {
            "email": EMAIL, "authProof": auth_proof(key),
            "deviceName": "anf phone"})
        self.assertEqual(status, 200, login)
        self.assertEqual(set(login["wrappedKey"]), {"iv", "ciphertext"})
        # Record deviceId (last writer) is stored and returned, and
        # breaks a concurrent tie the same way clients do.
        rec_a = dict(encrypt_record(key, "books", "book:1", MARKER,
                                    {"dev-aaa": 1}, 1000),
                     deviceId="dev-aaa")
        rec_b = dict(encrypt_record(key, "books", "book:1", MARKER + "2",
                                    {"dev-zzz": 1}, 1000),
                     deviceId="dev-zzz")
        auth = {"Authorization": f"Bearer {token}"}
        srv.handle("PUT", "/api/sync/books", auth, {"records": [rec_a]})
        status, out = srv.handle("PUT", "/api/sync/books", auth,
                                 {"records": [rec_b]})
        self.assertEqual(status, 200, out)
        self.assertEqual(out["records"][0]["deviceId"], "dev-zzz")
        self.assertTrue(out["receipts"] and out["receipts"][0]["loser"])
        # Bad deviceId / bad wrappedKey string fail closed.
        status, _ = srv.handle("PUT", "/api/sync/books", auth, {"records": [
            dict(rec_a, deviceId="bad id!")]})
        self.assertEqual(status, 400)
        # First reset call: recovery proof -> session + salt + wrapped.
        status, begin = srv.handle("POST", "/api/account/reset", {}, {
            "email": EMAIL, "recoveryProof": recovery_proof(recovery),
            "deviceName": "reset phone"})
        self.assertEqual(status, 200, begin)
        self.assertTrue(begin["token"] and begin["deviceId"])
        self.assertEqual(begin["salt"], b64u(salt))
        self.assertEqual(set(begin["wrappedKey"]), {"iv", "ciphertext"})
        # Wrong proof: generic 401, no session, known or unknown email.
        for email in (EMAIL, "ghost@example.com"):
            status, out = srv.handle("POST", "/api/account/reset", {}, {
                "email": email, "recoveryProof": "0" * 64,
                "deviceName": "x"})
            self.assertEqual(status, 401)
            self.assertNotIn("token", out)
        # Second reset call commits new credentials (wrapped as string).
        new_salt = secrets.token_bytes(16)
        new_key = master_key("a brand new password", new_salt)
        new_wrap_key = hashlib.pbkdf2_hmac("sha256", recovery, new_salt,
                                           600_000, 32)
        # Credentials-only commit with records held fails closed.
        status, done = srv.handle("POST", "/api/account/reset", {}, {
            "email": EMAIL, "recoveryProof": recovery_proof(recovery),
            "salt": b64(new_salt), "authProof": auth_proof(new_key),
            "wrappedKey": json.dumps(
                {"v": 1, **wrap(new_key, new_wrap_key)}),
            "deviceName": "reset phone"})
        self.assertEqual(status, 409, done)
        # Atomic commit: records for every namespace ride along.
        held = {"books": [dict(rec_b, vv={"dev-zzz": 1}, updatedAt=1000,
                               tombstone=False)]}
        status, done = srv.handle("POST", "/api/account/reset", {}, {
            "email": EMAIL, "recoveryProof": recovery_proof(recovery),
            "salt": b64(new_salt), "authProof": auth_proof(new_key),
            "wrappedKey": json.dumps(
                {"v": 1, **wrap(new_key, new_wrap_key)}),
            "deviceName": "reset phone",
            "expected": srv._expected(EMAIL),
            "records": reencrypted_records(new_key, held)})
        self.assertEqual(status, 200, done)
        self.assertEqual(done["recordsReencrypted"], 1)
        status, _ = srv.handle("GET", "/api/account/devices",
                               {"Authorization": f"Bearer {token}"})
        self.assertEqual(status, 401)  # pre-reset sessions revoked
        status, _ = srv.handle("POST", "/api/account/login", {}, {
            "email": EMAIL, "authProof": auth_proof(key),
            "deviceName": "old"})
        self.assertEqual(status, 401)  # old password dead
        status, _ = srv.handle("POST", "/api/account/login", {}, {
            "email": EMAIL, "authProof": auth_proof(new_key),
            "deviceName": "new"})
        self.assertEqual(status, 200)


class AtomicResetTests(unittest.TestCase):
    """Reset re-encryption is atomic with the credential swap: a
    failure mid-commit leaves old credentials + old-key records
    intact; a successful commit swaps both together."""

    def setUp(self):
        self.srv = AccountSync()
        self.salt = secrets.token_bytes(16)
        self.key = master_key(PASSWORD, self.salt)
        self.recovery = secrets.token_bytes(32)
        wrap_key = hashlib.pbkdf2_hmac(
            "sha256", self.recovery, self.salt, 600_000, 32)
        status, out = self.srv.handle("POST", "/api/account/register", {}, {
            "email": EMAIL, "salt": b64(self.salt),
            "authProof": auth_proof(self.key),
            "recoveryProof": recovery_proof(self.recovery),
            "wrappedKey": wrap(self.key, wrap_key),
            "deviceName": "device A"})
        self.assertEqual(status, 201, out)
        self.token, self.dev = out["token"], out["deviceId"]
        self.held = {}
        for ns, rid in (("anf", "note:1"), ("books", "book:1"),
                        ("spanish", "store:x"), ("kevoroom", "identity")):
            rec = encrypt_record(self.key, ns, rid, MARKER,
                                 {self.dev: 1}, 1000)
            self.srv.handle("PUT", f"/api/sync/{ns}",
                            {"Authorization": f"Bearer {self.token}"},
                            {"records": [rec]})
            self.held[ns] = [dict(rec, tombstone=False)]
        tomb = encrypt_record(self.key, "books", "book:gone", "",
                              {self.dev: 2}, 2000, tombstone=True)
        self.srv.handle("PUT", "/api/sync/books",
                        {"Authorization": f"Bearer {self.token}"},
                        {"records": [tomb]})
        self.held["books"].append(dict(tomb, tombstone=True))
        self.new_salt = secrets.token_bytes(16)
        self.new_key = master_key("a brand new password", self.new_salt)
        new_wrap_key = hashlib.pbkdf2_hmac(
            "sha256", self.recovery, self.new_salt, 600_000, 32)
        self.wrapped = wrap(self.new_key, new_wrap_key)

    def commit(self, records_marker="atomic"):
        body = {"email": EMAIL,
                "recoveryProof": recovery_proof(self.recovery),
                "newSalt": b64(self.new_salt),
                "newAuthProof": auth_proof(self.new_key),
                "newRecoveryProof": recovery_proof(self.recovery),
                "wrappedKey": self.wrapped, "deviceName": "reset"}
        body["expected"] = self.srv._expected(EMAIL)
        if records_marker == "atomic":
            body["records"] = reencrypted_records(self.new_key, self.held)
        elif records_marker is not None:
            body["records"] = records_marker
        return self.srv.handle("POST", "/api/account/reset", {}, body)

    def stored(self):
        return {ns: self.srv._records(EMAIL, ns)
                for ns in ("anf", "books", "spanish", "kevoroom")}

    def login(self, password):
        _, salt_out = self.srv.handle("POST", "/api/account/salt", {},
                                      {"email": EMAIL})
        key = master_key(password, unb64(salt_out["salt"]))
        return self.srv.handle("POST", "/api/account/login", {}, {
            "email": EMAIL, "authProof": auth_proof(key),
            "deviceName": "check"})

    def assert_unchanged(self, before):
        self.assertEqual(self.stored(), before)
        status, _ = self.login(PASSWORD)
        self.assertEqual(status, 200)       # old credentials intact
        status, _ = self.login("a brand new password")
        self.assertEqual(status, 401)       # new ones not half-applied
        status, _ = self.srv.handle(
            "GET", "/api/account/devices",
            {"Authorization": f"Bearer {self.token}"})
        self.assertEqual(status, 200)       # old session not revoked

    def test_old_shape_fails_closed_when_records_held(self):
        before = self.stored()
        status, out = self.commit(records_marker=None)
        self.assertEqual(status, 409, out)
        self.assert_unchanged(before)

    def test_partial_or_mismatched_records_change_nothing(self):
        before = self.stored()
        good = reencrypted_records(self.new_key, self.held)
        cases = []
        missing_ns = {k: v for k, v in good.items() if k != "anf"}
        cases.append(missing_ns)                       # namespace omitted
        dropped = json.loads(json.dumps(good))
        dropped["books"] = dropped["books"][:1]
        cases.append(dropped)                          # record dropped
        stale_vv = json.loads(json.dumps(good))
        stale_vv["anf"][0]["vv"] = {self.dev: 1}
        cases.append(stale_vv)                         # vv not advanced
        flipped = json.loads(json.dumps(good))
        flipped["books"][0]["tombstone"] = True
        cases.append(flipped)                          # tombstone flipped
        for records in cases:
            status, out = self.commit(records_marker=records)
            self.assertIn(status, (400, 409), out)
            self.assert_unchanged(before)

    def test_crash_mid_commit_rolls_everything_back(self):
        before = self.stored()
        real_new_session = self.srv._new_session

        def crash(email, device_name):
            raise RuntimeError("simulated crash mid-commit")

        # Crash after credentials + records were written inside the
        # transaction (session issuance is the last step).
        self.srv._new_session = crash
        try:
            with self.assertRaises(RuntimeError):
                self.commit()
        finally:
            self.srv._new_session = real_new_session
        self.assert_unchanged(before)
        # And the same commit then succeeds cleanly on retry.
        status, out = self.commit()
        self.assertEqual(status, 200, out)

    def test_successful_commit_swaps_credentials_and_records(self):
        status, out = self.commit()
        self.assertEqual(status, 200, out)
        self.assertEqual(out["recordsReencrypted"], 5)
        status, _ = self.login(PASSWORD)
        self.assertEqual(status, 401)       # old password dead
        status, login = self.login("a brand new password")
        self.assertEqual(status, 200, login)
        status, _ = self.srv.handle(
            "GET", "/api/account/devices",
            {"Authorization": f"Bearer {self.token}"})
        self.assertEqual(status, 401)       # old sessions revoked
        stored = self.stored()
        for ns, recs in stored.items():
            for rec in recs:
                self.assertEqual(rec["vv"].get("dev-reset"), 1)
                if AESGCM and not rec["tombstone"]:
                    plain = AESGCM(self.new_key).decrypt(
                        unb64(rec["iv"]), unb64(rec["ciphertext"]),
                        f"{ns}/{rec['id']}".encode())
                    self.assertEqual(plain.decode(), MARKER)
                    with self.assertRaises(InvalidTag):
                        AESGCM(self.key).decrypt(
                            unb64(rec["iv"]), unb64(rec["ciphertext"]),
                            f"{ns}/{rec['id']}".encode())
        tomb = [r for r in stored["books"] if r["id"] == "book:gone"][0]
        self.assertTrue(tomb["tombstone"])  # tombstone preserved



class ResetHoldTests(AtomicResetTests):
    """Review HOLD regressions: same-vv race, recovery-session
    authority, unsynced edits, password verify without a session."""

    def test_same_vv_winner_after_prepare_blocks_reset(self):
        before = self.stored()
        # Prepare-time expected digests, as the client would echo.
        expected = self.srv._expected(EMAIL)
        # Concurrent same-vv winner replaces ciphertext, vv unmoved.
        held_rec = self.held["kevoroom"][0]
        # merge rule: larger ciphertext wins same-vv; force that side
        winner = None
        for i in range(100):
            cand = encrypt_record(self.key, "kevoroom", "identity",
                                  MARKER + f"-newer-{i}",
                                  held_rec["vv"], 900)
            if cand["ciphertext"] > before["kevoroom"][0]["ciphertext"]:
                winner = cand; break
        self.assertIsNotNone(winner)
        status, out = self.srv.handle(
            "PUT", "/api/sync/kevoroom",
            {"Authorization": f"Bearer {self.token}"},
            {"records": [winner]})
        self.assertEqual(status, 200, out)
        canon = winner["ciphertext"].replace("+", "-").replace(
            "/", "_").rstrip("=")
        self.assertEqual(self.stored()["kevoroom"][0]["ciphertext"],
                         canon)
        # Stale reset (prepared before the winner) must refuse.
        body = {"email": EMAIL,
                "recoveryProof": recovery_proof(self.recovery),
                "newSalt": b64(self.new_salt),
                "newAuthProof": auth_proof(self.new_key),
                "newRecoveryProof": recovery_proof(self.recovery),
                "wrappedKey": self.wrapped, "deviceName": "reset",
                "expected": expected,
                "records": reencrypted_records(self.new_key, self.held)}
        status, out = self.srv.handle("POST", "/api/account/reset",
                                      {}, body)
        self.assertEqual(status, 409, out)
        # Newest ciphertext and old credentials both intact.
        self.assertEqual(self.stored()["kevoroom"][0]["ciphertext"],
                         canon)
        status, _ = self.login(PASSWORD)
        self.assertEqual(status, 200)

    def test_missing_expected_fails_closed(self):
        before = self.stored()
        body = {"email": EMAIL,
                "recoveryProof": recovery_proof(self.recovery),
                "newSalt": b64(self.new_salt),
                "newAuthProof": auth_proof(self.new_key),
                "newRecoveryProof": recovery_proof(self.recovery),
                "wrappedKey": self.wrapped, "deviceName": "reset",
                "records": reencrypted_records(self.new_key, self.held)}
        status, out = self.srv.handle("POST", "/api/account/reset",
                                      {}, body)
        self.assertEqual(status, 409, out)
        self.assert_unchanged(before)

    def test_unsynced_extra_record_rekeys_in_commit(self):
        records = reencrypted_records(self.new_key, self.held)
        extra = encrypt_record(self.new_key, "kevoroom", "rooms",
                               MARKER, {"dev-reset": 1}, 6000)
        extra["deviceId"] = "dev-reset"
        records["kevoroom"].append(extra)
        status, out = self.commit(records_marker=records)
        self.assertEqual(status, 200, out)
        self.assertEqual(out["recordsReencrypted"], 6)
        ids = {r["id"] for r in self.stored()["kevoroom"]}
        self.assertEqual(ids, {"identity", "rooms"})

    def test_recovery_session_is_read_only(self):
        status, begin = self.srv.handle("POST", "/api/account/reset",
                                        {}, {
            "email": EMAIL,
            "recoveryProof": recovery_proof(self.recovery),
            "deviceName": "reset phone"})
        self.assertEqual(status, 200, begin)
        auth = {"Authorization": f"Bearer {begin['token']}"}
        # Reads for staging the reset work.
        status, out = self.srv.handle("GET", "/api/sync/kevoroom", auth)
        self.assertEqual(status, 200, out)
        self.assertIn("expected", out)
        status, _ = self.srv.handle("GET", "/api/account/export", auth)
        self.assertEqual(status, 200)
        # Every write is refused: no new-key PUT ahead of the commit.
        rec = encrypt_record(self.new_key, "kevoroom", "identity",
                             MARKER, {"dev-x": 9}, 9000)
        for method, path, body in (
                ("PUT", "/api/sync/kevoroom", {"records": [rec]}),
                ("POST", "/api/account/signout-everywhere", {}),
                ("DELETE", "/api/account",
                 {"authProof": auth_proof(self.key)}),
                ("POST", "/api/account/passkey/register/options", {})):
            status, out = self.srv.handle(method, path, auth, body)
            self.assertEqual(status, 401, (method, path, out))
        # Stored record untouched by the refused PUT.
        self.assertNotEqual(
            self.stored()["kevoroom"][0]["ciphertext"],
            rec["ciphertext"])

    def test_verify_proves_password_without_session(self):
        status, out = self.srv.handle(
            "POST", "/api/account/verify", {},
            {"email": EMAIL, "authProof": auth_proof(self.key)})
        self.assertEqual(status, 200, out)
        self.assertNotIn("token", out)
        wrong = master_key("wrong password", self.salt)
        status, out = self.srv.handle(
            "POST", "/api/account/verify", {},
            {"email": EMAIL, "authProof": auth_proof(wrong)})
        self.assertEqual(status, 401)
        self.assertNotIn("token", out)


class HttpRoutingTests(unittest.TestCase):
    """The real HTTP handler must route account POST/PUT/DELETE to the
    account store (regression: POST fell into room dispatch, PUT and
    DELETE were dispatched as POST)."""

    def test_account_routes_over_http(self):
        import http.client, tempfile, threading
        from kevoroom.core import Room
        from kevoroom.server import BoundedThreadingHTTPServer, make_handler
        with tempfile.TemporaryDirectory() as tmp:
            room = Room(os.path.join(tmp, "room.db"))
            accounts = AccountSync(os.path.join(tmp, "accounts.db"))
            httpd = BoundedThreadingHTTPServer(
                ("127.0.0.1", 0), make_handler(room, account_store=accounts))
            thread = threading.Thread(target=httpd.serve_forever,
                                      daemon=True)
            thread.start()
            port = httpd.server_address[1]

            def call(method, path, body=None, token=None):
                conn = http.client.HTTPConnection("127.0.0.1", port,
                                                  timeout=10)
                headers = {"Content-Type": "application/json"}
                if token:
                    headers["Authorization"] = f"Bearer {token}"
                conn.request(method, path,
                             json.dumps(body) if body is not None else None,
                             headers)
                resp = conn.getresponse()
                data = json.loads(resp.read() or b"{}")
                conn.close()
                return resp.status, data

            try:
                salt = secrets.token_bytes(16)
                key = master_key(PASSWORD, salt)
                recovery = secrets.token_bytes(32)
                wrap_key = hashlib.pbkdf2_hmac("sha256", recovery, salt,
                                               600_000, 32)
                status, out = call("POST", "/api/account/register", {
                    "email": EMAIL, "salt": b64(salt),
                    "authProof": auth_proof(key),
                    "recoveryProof": recovery_proof(recovery),
                    "wrappedKey": wrap(key, wrap_key),
                    "deviceName": "http phone"})
                self.assertEqual(status, 201, out)
                token = out["token"]
                rec = encrypt_record(key, "anf", "note:1", MARKER,
                                     {out["deviceId"]: 1}, 1000)
                status, out = call("PUT", "/api/sync/anf",
                                   {"records": [rec]}, token)
                self.assertEqual(status, 200, out)
                self.assertEqual(out["records"][0]["id"], "note:1")
                status, out = call("GET", "/api/sync/anf", token=token)
                self.assertEqual(status, 200, out)
                self.assertEqual(len(out["records"]), 1)
                status, out = call("DELETE", "/api/account",
                                   {"authProof": auth_proof(key)}, token)
                self.assertEqual(status, 200, out)
                status, _ = call("GET", "/api/account/devices", token=token)
                self.assertEqual(status, 401)
            finally:
                httpd.shutdown()
                httpd.server_close()
                thread.join(timeout=5)
                accounts.close()
                room.db.close()


if __name__ == "__main__":
    unittest.main()
