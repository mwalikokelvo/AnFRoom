import time
import unittest

from anfroom import continuity as C
from anfroom.core import Room
from anfroom.server import dispatch


class Continuity(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        o = self.r.register_agent("owner", "owner")
        self.owner, self.otok = self.r.auth(o["token"]), o["token"]
        a = self.r.register_agent("agent-a")
        b = self.r.register_agent("agent-b")
        self.a, self.b = self.r.auth(a["token"]), self.r.auth(b["token"])
        self.a_id, self.b_id = a["agent_id"], b["agent_id"]
        self.room = self.r.create_room(self.owner, "ops")["room_id"]
        self.r.add_member(self.owner, self.room, self.a_id)
        self.r.add_member(self.owner, self.room, self.b_id)

    def tearDown(self):
        self.r.close()

    def test_summary_resume_one_click_state_diff_none(self):
        C.summary_put(self.r, self.a, self.room, "dashboard half done",
                      progress={"pct": 60}, done=["schema"],
                      half_done=["chart"], failed_why=["quota at 96%"],
                      next_steps=["finish chart"], files_first=["app.py"],
                      open_questions=["ship Friday?"])
        got = C.summary_resume(self.r, self.b, self.room)
        self.assertEqual(got["summary"], "dashboard half done")
        self.assertEqual(got["progress"], {"pct": 60})
        self.assertEqual(got["half_done"], ["chart"])
        self.assertTrue(got["one_click"])
        self.assertIn("ask, do not guess", got["resume_prompt"])
        # outsider cannot resume someone else's room by id (IDOR)
        out = self.r.auth(self.r.register_agent("outsider")["token"])
        with self.assertRaises(PermissionError):
            C.summary_resume(self.r, out, self.room)

    def test_chain_stalls_visibly_and_blocks_next_brief(self):
        link = C.chain_brief(self.r, self.owner, self.room, self.a_id,
                             "clip the podcast", report_due_seconds=60)
        # next hand-off refused while report missing
        with self.assertRaises(PermissionError):
            C.chain_brief(self.r, self.owner, self.room, self.b_id,
                          "post it", prev_id=link["id"])
        # only the tagged worker reports
        with self.assertRaises(PermissionError):
            C.chain_report(self.r, self.b, link["id"], "done")
        # force overdue: stall is visible, not silent
        self.r.db.execute("UPDATE manager_chains SET due=? WHERE id=?",
                          (int(time.time()) - 10, link["id"]))
        self.r.db.commit()
        listed = C.chain_list(self.r, self.owner, self.room)
        self.assertEqual(listed["stalled"], [link["id"]])
        self.assertIn("STALLED", listed["chains"][0]["visible_status"])
        done = C.chain_report(self.r, self.a, link["id"], "clipped")
        self.assertEqual(done["status"], "reported")
        nxt = C.chain_brief(self.r, self.owner, self.room, self.b_id,
                            "post it", prev_id=link["id"])
        self.assertEqual(nxt["status"], "awaiting_report")

    def test_homograph_guard(self):
        cyrillic_a = "а"  # Cyrillic small a
        bad = C.link_check(f"https://{cyrillic_a}mazon.com/login")
        self.assertTrue(bad["warn"], bad)
        puny = C.link_check("https://xn--mazon-3ve.com/login")
        self.assertTrue(puny["warn"], puny)
        trick = C.link_check("https://amazon.com@evil.example/login")
        self.assertTrue(trick["warn"], trick)
        good = C.link_check("https://amazon.com/login")
        self.assertFalse(good["warn"], good)

    def test_five_hole_audit_close_and_retest_receipt(self):
        self.r._audit("", "bootstrap_failed", "mismatch")
        receipt = C.five_hole_audit(self.r, self.owner)
        self.assertEqual((receipt["closed"], receipt["total"]), (5, 5),
                         receipt["results"])
        self.assertEqual(receipt["second_try"], "nothing")
        self.assertGreaterEqual(
            receipt["log_review"]["probe_entries"], 1)
        # retest: same attacks again, second receipt stored
        again = C.five_hole_audit(self.r, self.owner)
        self.assertEqual(again["closed"], 5)
        self.assertEqual(len(C.audit_receipts(self.r, self.owner)), 2)
        with self.assertRaises(PermissionError):
            C.five_hole_audit(self.r, self.a)

    def test_dispatch_wiring(self):
        out = dispatch(self.r, self.otok, "link_check",
                       {"url": "https://example.com/invite"})
        self.assertFalse(out["warn"])
        dispatch(self.r, self.otok, "summary_put",
                 {"room": self.room, "summary": "wired"})
        got = dispatch(self.r, self.otok, "summary_resume",
                       {"room": self.room})
        self.assertEqual(got["summary"], "wired")


class FiveHoleFixes(unittest.TestCase):
    def test_upload_allowlist_rejects_disguised_executable(self):
        from anfroom.intake import IntakeError, detect
        for name in ("book.txt", "book.pdf", "run.exe"):
            with self.assertRaises(IntakeError):
                detect(name, b"MZ\x90\x00" + b"\x00" * 64)
        self.assertEqual(detect("book.txt", b"plain text here"), "txt")

    def test_login_limit_and_reset_expiry(self):
        from anfroom.account_sync import (AccountSync, LOGIN_FAIL_LIMIT,
                                          RECOVERY_SESSION_TTL)
        self.assertLessEqual(RECOVERY_SESSION_TTL, 3600)
        s = AccountSync(":memory:")
        try:
            proof = "ab" * 32
            s.handle("POST", "/api/account/register", {}, {
                "email": "a@example.com",
                "salt": "AAECAwQFBgcICQoLDA0ODw==", "authProof": proof,
                "recoveryProof": "ef" * 32,
                "wrappedKey": {"iv": "AAECAwQFBgcICQoL",
                               "ciphertext": "AAECAwQFBgcICQoLDA0ODxAREhM"}})
            codes = [s.handle("POST", "/api/account/login", {}, {
                "email": "a@example.com", "authProof": "cd" * 32})[0]
                for _ in range(LOGIN_FAIL_LIMIT + 1)]
            self.assertIn(429, codes)
            # recovery session carries the short expiry, not 30 days
            status, body = s.handle("POST", "/api/account/reset", {}, {
                "email": "b@example.com", "recoveryProof": "ef" * 32})
            self.assertEqual(status, 401)  # unknown account, generic
            s2 = AccountSync(":memory:")
            try:
                s2.handle("POST", "/api/account/register", {}, {
                    "email": "a@example.com",
                    "salt": "AAECAwQFBgcICQoLDA0ODw==", "authProof": proof,
                    "recoveryProof": "ef" * 32,
                    "wrappedKey": {"iv": "AAECAwQFBgcICQoL",
                                   "ciphertext":
                                   "AAECAwQFBgcICQoLDA0ODxAREhM"}})
                status, _ = s2.handle("POST", "/api/account/reset", {}, {
                    "email": "a@example.com", "recoveryProof": "ef" * 32,
                    "deviceName": "phone"})
                self.assertEqual(status, 200)
                exp = s2.db.execute(
                    "SELECT expires FROM sessions WHERE scope='recovery'"
                ).fetchone()[0]
                self.assertLessEqual(exp - int(time.time()),
                                     RECOVERY_SESSION_TTL + 5)
            finally:
                s2.close()
        finally:
            s.close()


if __name__ == "__main__":
    unittest.main()
