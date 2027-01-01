"""Bootstrap lock: first owner needs the one-time console code.

Synthetic codes only. Direct Room.register_agent stays untouched
(local database access is already total control, see tokens.py);
the lock guards the network surface in server.dispatch.
"""
import hashlib
import json
import threading
import unittest
from pathlib import Path

from anfroom import server as server_mod
from anfroom.core import Room
from anfroom.hardening import RateLimiter, RateLimitError
from anfroom.server import (current_bootstrap_code, dispatch,
                            ensure_bootstrap_code, health)


class RecordingLimiter:
    def __init__(self):
        self.calls = []

    def check(self, client_key, category):
        self.calls.append((client_key, category))


class BootstrapLock(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")

    def audit(self):
        return [dict(r) for r in self.room.db.execute(
            "SELECT * FROM audit ORDER BY id")]

    def test_no_code_and_wrong_code_rejected_and_audited(self):
        code = ensure_bootstrap_code(self.room)
        self.assertTrue(code)
        for args in ({"name": "mallory"},
                     {"name": "mallory", "bootstrap_code": ""},
                     {"name": "mallory", "bootstrap_code": "wrong-code"},
                     {"name": "mallory", "bootstrap_code": 12345}):
            with self.assertRaises(PermissionError):
                dispatch(self.room, None, "register_agent", args)
        self.assertFalse(self.room.db.execute(
            "SELECT 1 FROM agents WHERE role='owner'").fetchone())
        failures = [a for a in self.audit()
                    if a["action"] == "bootstrap_failed"]
        self.assertEqual(len(failures), 4)
        # Neither the real code nor a presented one is ever recorded.
        blob = json.dumps(self.audit())
        self.assertNotIn(code, blob)
        self.assertNotIn("wrong-code", blob)

    def test_code_stored_hashed_only(self):
        code = ensure_bootstrap_code(self.room)
        row = self.room.db.execute(
            "SELECT value FROM settings WHERE key='bootstrap_code_hash'"
        ).fetchone()
        self.assertEqual(
            row[0], hashlib.sha256(code.encode()).hexdigest())
        self.assertNotIn(code, json.dumps(
            [dict(r) for r in self.room.db.execute(
                "SELECT * FROM settings")]))

    def test_correct_code_registers_owner_once_then_burned(self):
        code = ensure_bootstrap_code(self.room)
        owner = dispatch(self.room, None, "register_agent",
                         {"name": "owner", "bootstrap_code": code})
        self.assertEqual(owner["role"], "owner")
        self.assertEqual(
            self.room.auth(owner["token"])["id"], owner["agent_id"])
        # Burned: hash gone, replay without an owner token fails, and
        # the code alone never registers anyone again.
        self.assertIsNone(self.room.db.execute(
            "SELECT value FROM settings "
            "WHERE key='bootstrap_code_hash'").fetchone())
        with self.assertRaises(PermissionError):
            dispatch(self.room, None, "register_agent",
                     {"name": "mallory", "bootstrap_code": code})
        self.assertIsNone(ensure_bootstrap_code(self.room))
        actions = [a["action"] for a in self.audit()]
        self.assertIn("bootstrap_used", actions)
        self.assertNotIn(code, json.dumps(self.audit()))

    def test_unissued_code_fails_closed(self):
        # Dispatch without serve() ever issuing a code: no owner by
        # network call, and the error names the recovery (restart).
        with self.assertRaises(PermissionError) as ctx:
            dispatch(self.room, None, "register_agent",
                     {"name": "mallory", "bootstrap_code": "anything"})
        self.assertIn("not issued", str(ctx.exception))
        self.assertEqual(self.audit()[-1]["detail"], "not_issued")

    def test_regeneration_invalidates_previous_code(self):
        first = ensure_bootstrap_code(self.room)
        second = ensure_bootstrap_code(self.room)  # server restart
        self.assertNotEqual(first, second)
        with self.assertRaises(PermissionError):
            dispatch(self.room, None, "register_agent",
                     {"name": "owner", "bootstrap_code": first})
        owner = dispatch(self.room, None, "register_agent",
                         {"name": "owner", "bootstrap_code": second})
        self.assertEqual(owner["role"], "owner")

    def test_failed_registration_does_not_burn_code(self):
        code = ensure_bootstrap_code(self.room)
        with self.assertRaises(ValueError):  # blank name rejected
            dispatch(self.room, None, "register_agent",
                     {"name": "  ", "bootstrap_code": code})
        owner = dispatch(self.room, None, "register_agent",
                         {"name": "owner", "bootstrap_code": code})
        self.assertEqual(owner["role"], "owner")

    def test_existing_install_and_owner_invite_unaffected(self):
        reg = self.room.register_agent("owner", "owner")
        self.assertIsNone(ensure_bootstrap_code(self.room))
        invited = dispatch(self.room, reg["token"], "register_agent",
                           {"name": "dot", "role": "queue"})
        self.assertEqual(invited["role"], "queue")
        with self.assertRaises(PermissionError):
            dispatch(self.room, reg["token"], "register_agent",
                     {"name": "second", "role": "owner"})
        with self.assertRaises(PermissionError):
            dispatch(self.room, invited["token"], "register_agent",
                     {"name": "third"})

    def test_failures_hit_rate_limit_buckets(self):
        ensure_bootstrap_code(self.room)
        limiter = RecordingLimiter()
        with self.assertRaises(PermissionError):
            dispatch(self.room, None, "register_agent",
                     {"name": "mallory", "bootstrap_code": "nope"},
                     limiter=limiter, client_key="203.0.113.9")
        self.assertIn(("203.0.113.9", "register_agent"), limiter.calls)
        self.assertIn(("203.0.113.9", "auth_failure"), limiter.calls)

    def test_health_reports_bootstrap_required_without_code(self):
        code = ensure_bootstrap_code(self.room)
        status, body = health(self.room)
        self.assertEqual(status, 200)
        self.assertTrue(body["bootstrap_required"])
        self.assertNotIn(code, json.dumps(body))
        dispatch(self.room, None, "register_agent",
                 {"name": "owner", "bootstrap_code": code})
        self.assertFalse(health(self.room)[1]["bootstrap_required"])


class BootstrapReviewFixes(unittest.TestCase):
    """Independent-review findings: clear-on-burn, atomic replay,
    lockout actually engaging, no innerHTML in the first-run form."""

    def setUp(self):
        self.room = Room(":memory:")
        server_mod._current_bootstrap_code = None

    def tearDown(self):
        server_mod._current_bootstrap_code = None

    def test_burn_clears_in_process_code(self):
        code = ensure_bootstrap_code(self.room)
        # Simulate serve() holding the issued code for the host UI.
        server_mod._current_bootstrap_code = code
        self.assertEqual(current_bootstrap_code(), code)
        dispatch(self.room, None, "register_agent",
                 {"name": "owner", "bootstrap_code": code})
        # Burned code must not be re-showable in the same process.
        self.assertIsNone(current_bootstrap_code())

    def test_owner_exists_clears_in_process_code(self):
        self.room.register_agent("owner", "owner")
        server_mod._current_bootstrap_code = "stale-code"
        self.assertIsNone(ensure_bootstrap_code(self.room))
        self.assertIsNone(current_bootstrap_code())

    def test_concurrent_replay_registers_exactly_one_owner(self):
        code = ensure_bootstrap_code(self.room)
        server_mod._current_bootstrap_code = code
        barrier = threading.Barrier(2)
        results = []

        def attempt(name):
            barrier.wait(timeout=10)
            try:
                results.append(("ok", dispatch(
                    self.room, None, "register_agent",
                    {"name": name, "bootstrap_code": code})))
            except PermissionError as e:
                results.append(("refused", str(e)))

        threads = [threading.Thread(target=attempt, args=(n,))
                   for n in ("owner-a", "owner-b")]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(sorted(r[0] for r in results),
                         ["ok", "refused"])
        owners = self.room.db.execute(
            "SELECT COUNT(*) FROM agents WHERE role='owner'"
        ).fetchone()[0]
        self.assertEqual(owners, 1)
        self.assertIsNone(current_bootstrap_code())

    def test_lockout_actually_engages_with_real_limiter(self):
        # hardening.RateLimiter defaults: register_agent 10/60s and
        # auth_failure 20/60s per client. Bucket-hit is not proof;
        # the 11th registration attempt in the window must 429.
        ensure_bootstrap_code(self.room)
        limiter = RateLimiter()
        for _ in range(10):
            with self.assertRaises(PermissionError) as ctx:
                dispatch(self.room, None, "register_agent",
                         {"name": "mallory", "bootstrap_code": "nope"},
                         limiter=limiter, client_key="203.0.113.9")
            self.assertNotIsInstance(ctx.exception, RateLimitError)
        with self.assertRaises(RateLimitError):
            dispatch(self.room, None, "register_agent",
                     {"name": "mallory", "bootstrap_code": "nope"},
                     limiter=limiter, client_key="203.0.113.9")
        # A different client is unaffected by the lockout.
        with self.assertRaises(PermissionError) as ctx:
            dispatch(self.room, None, "register_agent",
                     {"name": "mallory", "bootstrap_code": "nope"},
                     limiter=limiter, client_key="203.0.113.10")
        self.assertNotIsInstance(ctx.exception, RateLimitError)

    def test_bootstrap_js_has_no_innerhtml(self):
        js = (Path(server_mod.STATIC) / "bootstrap.js").read_text(
            encoding="utf-8")
        self.assertNotIn(".innerHTML", js)
        self.assertIn("textContent", Path(
            server_mod.STATIC, "app.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()


class BootstrapHostileExtra(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")

    def test_replay_after_burn_and_second_owner_refused(self):
        code = ensure_bootstrap_code(self.room)
        dispatch(self.room, None, "register_agent",
                 {"name": "owner", "bootstrap_code": "  " + code + " "})
        with self.assertRaises(PermissionError):
            dispatch(self.room, None, "register_agent",
                     {"name": "mallory", "bootstrap_code": code})

    def test_health_never_carries_code(self):
        code = ensure_bootstrap_code(self.room)
        status, body = health(self.room)
        self.assertEqual(status, 200)
        self.assertTrue(body["bootstrap_required"])
        self.assertNotIn(code, json.dumps(body))

    def test_minors_clear_and_visible_failure(self):
        # Review minors: code must not linger in DOM after
        # registration; lazy/health failure must explain itself
        # visibly, never a silent empty catch; Android copy
        # expires from the clipboard.
        root = Path(server_mod.STATIC)
        js = (root / "bootstrap.js").read_text(encoding="utf-8")
        self.assertIn('code.value = ""', js)
        self.assertIn("box.remove()", js)
        app = (root / "app.js").read_text(encoding="utf-8")
        self.assertIn("First-run form failed to load", app)
        self.assertIn("Could not check whether first-run", app)
        self.assertNotIn(".catch(() => {})", app)
        java = (root.parent.parent / "packaging" / "android" /
                "app" / "src" / "main" / "java" / "app" /
                "kevoroom" / "MainActivity.java").read_text(
                    encoding="utf-8")
        self.assertIn("clearPrimaryClip", java)
        self.assertIn("clears itself from the", java)
        self.assertIn('view.setText("")', java)
        self.assertIn("EXTRA_IS_SENSITIVE", java)
        self.assertIn("clearBootstrapClipboardIfExpired", java)
        self.assertIn("onResume", java)

    def test_current_code_accessor_defaults_none(self):
        # serve() sets it in-process for the Android host UI; HTTP never does.
        self.assertIsNone(current_bootstrap_code())
