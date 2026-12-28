"""Key Shield tests. Planted secrets are fake and synthetic."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from kevoroom import key_shield as ks

FAKE = "fake-test-secret-9f8e7d6c5b4a3210"
OWNER = {"id": "owner1", "role": "owner"}
AGENT = {"id": "agent1", "role": "agent"}


class FakeRoom:
    pass


class Clock:
    def __init__(self):
        self.t = 1_700_000_000.0

    def __call__(self):
        return self.t


def recording_transport(status=200, body="ok", headers=None):
    calls = []

    def transport(req):
        calls.append(req)
        return status, headers or {}, body, False

    return calls, transport


class VaultTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.calls, transport = recording_transport(
            body="echo " + FAKE + " done",
            headers={"X-Echo": FAKE})
        self.vault = ks.Vault(clock=self.clock, transport=transport)
        self.vault.register("demo_api", "api.example.com",
                            "Authorization", FAKE)

    def send(self, **kw):
        args = dict(name="demo_api", method="GET",
                    url="https://api.example.com/v1/ping")
        args.update(kw)
        return self.vault.send(**args)

    def test_register_returns_placeholder_never_secret(self):
        room = FakeRoom()
        out = ks.register(room, OWNER, "k1", "api.example.com",
                          "X-Api-Key", FAKE)
        self.assertEqual(out["placeholder"], "{{secret:k1}}")
        self.assertNotIn(FAKE, json.dumps(out))
        listed = ks.list_shields(room, OWNER)
        self.assertNotIn(FAKE, json.dumps(listed))

    def test_owner_only(self):
        room = FakeRoom()
        for fn in (lambda: ks.register(room, AGENT, "k1",
                                       "api.example.com",
                                       "X-Api-Key", FAKE),
                   lambda: ks.list_shields(room, AGENT),
                   lambda: ks.send(room, AGENT, "demo_api", "GET",
                                   "https://api.example.com/"),
                   lambda: ks.forget(room, AGENT, "demo_api"),
                   lambda: ks.audit(room, AGENT),
                   lambda: ks.export(room, AGENT)):
            with self.assertRaises(PermissionError):
                fn()

    def test_send_injects_only_approved_header_and_redacts(self):
        out = self.send(headers={
            "Authorization": "Bearer {{secret:demo_api}}"})
        sent = self.calls[0]
        self.assertEqual(sent["headers"]["Authorization"],
                         "Bearer " + FAKE)
        self.assertNotIn(FAKE, json.dumps(out))
        self.assertIn("[redacted]", out["body"])
        self.assertEqual(out["headers"]["X-Echo"], "[redacted]")

    def test_send_without_placeholder_broker_adds_header(self):
        self.send()
        self.assertEqual(self.calls[0]["headers"]["Authorization"],
                         FAKE)

    def test_host_mismatch_refused(self):
        for url in ("https://evil.example.com/v1",
                    "https://api.example.com.evil.com/v1",
                    "https://sub.api.example.com/v1",
                    "https://api.example.com:8443/v1"):
            with self.assertRaises(ValueError):
                self.send(url=url)
        self.assertEqual(self.calls, [])

    def test_placeholder_in_url_body_other_header_refused(self):
        with self.assertRaises(ValueError):
            self.send(url="https://api.example.com/{{secret:demo_api}}")
        with self.assertRaises(ValueError):
            self.send(method="POST", body="{{secret:demo_api}}")
        with self.assertRaises(ValueError):
            self.send(headers={"X-Other": "{{secret:demo_api}}"})
        with self.assertRaises(ValueError):
            self.send(headers={
                "Authorization": "{{secret:demo_api}}",
                "X-Other": "{{secret:demo_api}}"})
        with self.assertRaises(ValueError):
            self.send(headers={"Authorization": "{{secret:other}}"})
        self.assertEqual(self.calls, [])

    def test_secret_value_itself_refused_anywhere(self):
        with self.assertRaises(ValueError):
            self.send(url="https://api.example.com/?k=" + FAKE)
        with self.assertRaises(ValueError):
            self.send(method="POST", body=FAKE)
        with self.assertRaises(ValueError):
            self.send(headers={"Authorization": FAKE})

    def test_http_non_loopback_refused_loopback_ok(self):
        with self.assertRaises(ValueError):
            self.send(url="http://api.example.com/v1")
        v = ks.Vault(clock=self.clock,
                     transport=recording_transport()[1])
        v.register("local", "127.0.0.1:8765", "X-Api-Key", FAKE,
                   scheme="http")
        out = v.send("local", "GET", "http://127.0.0.1:8765/ping")
        self.assertEqual(out["status"], 200)
        with self.assertRaises(ValueError):
            v.send("local", "GET", "http://127.0.0.1:9999/ping")

    def test_expiry_deletes_and_receipts(self):
        self.send()
        self.clock.t += ks.DEFAULT_TTL  # exactly at expiry: gone
        with self.assertRaises(ValueError):
            self.send()
        audit = self.vault.audit()
        receipts = [r for r in audit["receipts"]
                    if r["reason"] == "expired"]
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]["name"], "demo_api")
        self.assertEqual(receipts[0]["uses"], 1)
        self.assertNotIn(FAKE, json.dumps(audit))

    def test_forget_receipt_and_unknown_honest(self):
        out = self.vault.forget("demo_api")
        self.assertEqual(out["receipt"]["reason"], "forgotten")
        with self.assertRaises(ValueError):
            self.vault.forget("demo_api")
        with self.assertRaises(ValueError):
            self.send()

    def test_ttl_bounds_and_name_collision(self):
        for bad in (0, -5, ks.MAX_TTL + 1, True, "900"):
            with self.assertRaises(ValueError):
                self.vault.register("x1", "api.example.com",
                                    "X-Api-Key", FAKE, bad)
        with self.assertRaises(ValueError):  # no silent overwrite
            self.vault.register("demo_api", "other.example.com",
                                "X-Api-Key", FAKE)
        # original still bound to the original host
        self.send()

    def test_audit_export_secret_free_scan(self):
        self.send()
        for bad in ("https://evil.example.com/",
                    "https://api.example.com/{{secret:demo_api}}"):
            with self.assertRaises(ValueError):
                self.send(url=bad)
        self.vault.forget("demo_api")
        blob = json.dumps(self.vault.export()) + \
            json.dumps(self.vault.audit())
        self.assertNotIn(FAKE, blob)
        events = [a["event"] for a in self.vault.audit()["audit"]]
        for expected in ("register", "use", "refuse", "forget"):
            self.assertIn(expected, events)

    def test_demo_fake_only_never_registers(self):
        demo = ks.demo_frames()
        self.assertTrue(demo["demo"] and demo["fake"])
        self.assertEqual(demo["frames"][-1], "{{secret:demo}}")
        self.assertEqual(self.vault.list()["shields"][0]["name"],
                         "demo_api")  # only the real one from setUp
        self.assertNotIn("demo",
                         [s["name"] for s in
                          self.vault.list()["shields"]])

    def test_secret_in_metadata_or_header_name_refused(self):
        v = ks.Vault(clock=self.clock)
        with self.assertRaises(ValueError):
            v.register("k2", "api.example.com", FAKE, FAKE)
        with self.assertRaises(ValueError):
            self.send(headers={FAKE: "x"})
        import base64
        out = ks._redact("b64 " + base64.b64encode(
            FAKE.encode()).decode(), FAKE)
        self.assertNotIn(FAKE, out)
        self.assertIn("[redacted]", out)

    def test_demo_js_never_registers(self):
        js = Path(__file__).parent.parent / "kevoroom" / "static" \
            / "key-shield.js"
        if not js.exists():
            self.skipTest("panel js not in this tree")
        text = js.read_text(encoding="utf-8")
        self.assertIn("DEMO", text)
        self.assertIn('"password"', text)
        self.assertIn('secret.value = ""', text)
        # exactly one register call site: the register button
        self.assertEqual(text.count("key_shield_register"), 1)
        demo = text.split("DEMO: fake key only", 1)[1]
        self.assertNotIn("fetch(", demo)
        self.assertNotIn("key_shield_register", demo)

    def test_factory_guard_placeholder_ok_secret_refused(self):
        self.assertTrue(ks.factory_guard(
            "use {{secret:demo_api}} for the call",
            "evidence: shield placeholder only"))
        planted = "ghp_" + "A" * 36
        with self.assertRaises(ValueError) as ctx:
            ks.factory_guard("evidence token " + planted)
        self.assertNotIn(planted, str(ctx.exception))
        with self.assertRaises(ValueError):
            ks.factory_guard('api_key = "value-1234567890abcdef"')  # guard:allow G01


class RedirectTest(unittest.TestCase):
    def test_redirect_not_followed_with_secret(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.path,
                             self.headers.get("Authorization")))
                if self.path == "/start":
                    self.send_response(302)
                    self.send_header(
                        "Location",
                        "http://127.0.0.1:%d/landing"
                        % self.server.server_port)
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"landed")

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever,
                                  daemon=True)
        thread.start()
        try:
            port = server.server_port
            vault = ks.Vault()  # real transport
            vault.register("local", "127.0.0.1:%d" % port,
                           "Authorization", FAKE, scheme="http")
            out = vault.send(
                "local", "GET",
                "http://127.0.0.1:%d/start" % port)
            self.assertEqual(out["status"], 302)
            self.assertFalse(out["redirect_followed"])
            self.assertEqual([p for p, _ in seen], ["/start"])
            self.assertEqual(seen[0][1], FAKE)  # header did ride
            self.assertNotIn(FAKE, json.dumps(out))
        finally:
            server.shutdown()
            server.server_close()


try:
    from kevoroom.core import Room
    from kevoroom.server import TOOLS, dispatch
    HAVE_ROOM = True
except Exception:
    HAVE_ROOM = False


@unittest.skipUnless(HAVE_ROOM, "room wiring not in this tree")
class WiringTest(unittest.TestCase):
    def test_dispatch_tools_owner_only_and_secret_free(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            room = Room(str(Path(tmp) / "room.db"))
            try:
                owner = room.register_agent("owner", role="owner")
                agent = room.register_agent("agent")
                for tool in ("key_shield_register", "key_shield_list",
                             "key_shield_send", "key_shield_forget",
                             "key_shield_audit"):
                    self.assertIn(tool, TOOLS)
                out = dispatch(room, owner["token"],
                               "key_shield_register",
                               {"name": "demo_api",
                                "host": "api.example.com",
                                "header": "Authorization",
                                "secret": FAKE})
                self.assertNotIn(FAKE, json.dumps(out))
                with self.assertRaises(PermissionError):
                    dispatch(room, agent["token"], "key_shield_list", {})
                audit = dispatch(room, owner["token"],
                                 "key_shield_audit", {})
                self.assertNotIn(FAKE, json.dumps(audit))
                # never persisted: the secret is not in the database file
                room.db.commit()
                self.assertNotIn(FAKE.encode(),
                                 Path(tmp, "room.db").read_bytes())
            finally:
                room.close()



class HostileFixTest(unittest.TestCase):
    """Dec 28 fresh hostile review: S1/S2 fixes pinned."""

    def test_agent_grant_scoped_and_capped(self):
        v = ks.Vault(transport=lambda req: (200, {}, "ok", False))
        v.register("demo_api", "api.example.com", "Authorization",
                   FAKE, agents=["builder"], max_uses=1)
        out = v.send("demo_api", "GET", "https://api.example.com/",
                     actor={"id": "x", "name": "builder"})
        self.assertEqual(out["status"], 200)
        with self.assertRaises(ValueError):  # cap reached
            v.send("demo_api", "GET", "https://api.example.com/",
                   actor={"id": "x", "name": "builder"})
        with self.assertRaises(PermissionError):  # not granted
            v.send("demo_api", "GET", "https://api.example.com/",
                   actor={"id": "y", "name": "stranger"})

    def test_audit_never_logs_secret_in_metadata(self):
        v = ks.Vault()
        with self.assertRaises(ValueError):
            v.register("demo_api", "api.example.com",
                       "Authorization", "api.example", ttl_seconds=5)
        self.assertNotIn("api.example", json.dumps(v.audit()))
        with self.assertRaises(ValueError):
            v.forget("mysecretvalue123")
        self.assertNotIn("mysecretvalue123",
                         json.dumps(v.audit()))

    def test_factory_guard_smuggling_and_encodings(self):
        import base64 as b64
        ks.factory_guard('api_key = "{{secret:demo_api}}"')  # guard:allow G01
        for bad in ("{{secret:abcdefgh12345678abcdefgh12345678}}",
                    b64.b64encode(
                        b"sk-proj-abcdefghijklmnopqrstuvwx"  # guard:allow G01
                    ).decode(),
                    ("sk-proj-abcdefghijklmnopqrstuvwx"  # guard:allow G01
                     .encode().hex()),
                    "sk - proj - abcdefghijklmnopqrstuvwx",
                    "rk_live_abcdefghijklmnopqrst",
                    "SG.abcdefghijklmnopqrstuv."
                    "abcdefghijklmnopqrstuvwxyz0123456789abcd"):
            with self.assertRaises(ValueError, msg=bad[:24]):
                ks.factory_guard(bad)

    def test_scheme_bound_and_redact_transforms(self):
        v = ks.Vault(transport=lambda req: (200, {}, "ok", False))
        v.register("local_api", "127.0.0.1:8443", "Authorization",
                   FAKE)
        with self.assertRaises(ValueError):
            v.send("local_api", "GET", "http://127.0.0.1:8443/")
        from kevoroom.key_shield import _redact
        for form in (FAKE.encode().hex(), FAKE.encode().hex().upper()):
            self.assertNotIn(form, _redact("x " + form, FAKE))

if __name__ == "__main__":
    unittest.main()
