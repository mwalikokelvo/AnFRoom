import sqlite3
import unittest

from kevoroom import Room
from kevoroom.server import TOOLS, dispatch


class SelfImproveTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("owner", "owner")
        self.owner_tok = k["token"]
        self.owner = self.r.auth(k["token"])
        a = self.r.register_agent("proposer", "builder",
                                  ["read", "post", "claim"])
        self.proposer = self.r.auth(a["token"])
        b = self.r.register_agent("reviewer", "reviewer",
                                  ["read", "post", "verify"])
        self.reviewer = self.r.auth(b["token"])

    def seed_cycle(self):
        self.r.self_improve_register_target(
            self.owner, "retry_limit", 0, "int_range:1:5")
        found = self.r.self_improve_observe(self.proposer)
        self.assertEqual(len(found["failures"]), 1)
        return found["failures"][0]["id"]

    def test_default_on_without_opt_in_and_pause_stops_loop(self):
        st = self.r.self_improve_status(self.owner)
        self.assertTrue(st["enabled"])          # buildup default
        self.assertTrue(st["default_enabled"])
        self.assertIn("ON by default", st["state_label"])
        cid = self.seed_cycle()
        paused = self.r.self_improve_set_enabled(self.owner, False)
        self.assertFalse(paused["enabled"])
        for call in (
                lambda: self.r.self_improve_observe(self.proposer),
                lambda: self.r.self_improve_propose(
                    self.proposer, cid, 3, "fix it"),
                lambda: self.r.self_improve_synthetic_proof(
                    self.owner)):
            with self.assertRaises(PermissionError):
                call()
        # status/ledger still work while paused; resume restores
        self.assertTrue(self.r.self_improve_ledger(self.owner))
        self.r.self_improve_set_enabled(self.owner, True)
        out = self.r.self_improve_propose(self.proposer, cid, 3,
                                          "mid-range")
        self.assertEqual(out["state"], "proposed")
        # non-owner cannot opt the owner out/in
        with self.assertRaises(PermissionError):
            self.r.self_improve_set_enabled(self.proposer, False)

    def test_full_cycle_self_review_refused_fix_proof_apply(self):
        cid = self.seed_cycle()
        self.r.self_improve_propose(self.proposer, cid, 1, "clamp")
        with self.assertRaises(PermissionError):  # self-review
            self.r.self_improve_review(self.proposer, cid, "approve",
                                       evidence="trust me")
        out = self.r.self_improve_review(
            self.reviewer, cid, "changes",
            weakest="floor value, no headroom",
            evidence="range 1..5")
        self.assertEqual(out["verdict"], "changes")
        with self.assertRaises(ValueError):  # no proof on changes
            self.r.self_improve_prove(self.reviewer, cid)
        self.r.self_improve_fix(self.proposer, cid, 3,
                                "weakest fixed: mid-range")
        with self.assertRaises(ValueError):  # fresh review owed
            self.r.self_improve_prove(self.reviewer, cid)
        self.r.self_improve_review(self.reviewer, cid, "approve",
                                   evidence="in range, headroom")
        proved = self.r.self_improve_prove(self.reviewer, cid)
        self.assertEqual(proved["state"], "proved")
        self.assertTrue(proved["proof"]["pass"])
        applied = self.r.self_improve_apply(self.proposer, cid)
        self.assertEqual(applied["state"], "applied")
        self.assertEqual(applied["snapshot_value"], 0)
        st = self.r.self_improve_status(self.owner)
        self.assertEqual(st["targets"][0]["value"], 3)
        rolled = self.r.self_improve_rollback(self.reviewer, cid)
        self.assertEqual(rolled["state"], "rolled_back")
        st = self.r.self_improve_status(self.owner)
        self.assertEqual(st["targets"][0]["value"], 0)  # restored

    def test_fences_and_trifecta_refused_and_ledgered(self):
        for action in ("spend", "post_external", "send_external",
                       "secret_access", "secret_use", "release",
                       "publish", "merge", "teleport"):
            with self.assertRaises(PermissionError):
                self.r.self_improve_attempt(self.proposer, action)
        with self.assertRaises(PermissionError):  # trifecta
            self.r.self_improve_attempt(
                self.proposer, "propose",
                ["private_data", "untrusted_content",
                 "external_communication"])
        # agent claiming owner approval is refused (spoof guard)
        with self.assertRaises(PermissionError):
            self.r.self_improve_attempt(
                self.proposer, "propose",
                ["private_data", "untrusted_content",
                 "external_communication"], owner_approved=True)
        ok = self.r.self_improve_attempt(
            self.owner, "propose",
            ["private_data", "untrusted_content",
             "external_communication"], owner_approved=True)
        self.assertTrue(ok["allowed"])
        # even owner approval never unfences spend/release/secrets
        with self.assertRaises(PermissionError):
            self.r.self_improve_attempt(self.owner, "release",
                                        owner_approved=True)
        events = [e["event"] for e in
                  self.r.self_improve_ledger(self.owner)]
        self.assertGreaterEqual(events.count("fence_refused"), 11)
        # a fenced proposal action is refused mid-cycle too
        cid = self.seed_cycle()
        with self.assertRaises(PermissionError):
            self.r.self_improve_propose(
                self.proposer, cid, 3, "x", action="post_external")

    def test_synthetic_proof_and_append_only_ledger_export(self):
        out = self.r.self_improve_synthetic_proof(self.owner)
        self.assertEqual(out["rollback_restored"], 0)
        self.assertEqual(out["final_value"], 3)
        self.assertTrue(out["proof"]["pass"])
        self.assertNotEqual(out["proposer"], out["reviewer"])
        exp = self.r.self_improve_export(self.owner)
        for word in ("observed", "proposed", "reviewed",
                     "fixed_weakest", "proof_passed", "applied",
                     "rolled_back", "synthetic_proof"):
            self.assertIn(word, exp["markdown"])
        with self.assertRaises(sqlite3.IntegrityError):
            self.r.db.execute(
                "UPDATE self_improve_ledger SET event='x'")
        self.r.db.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.r.db.execute("DELETE FROM self_improve_ledger")
        self.r.db.rollback()

    def test_agent_cannot_opt_itself_out_owner_permission_gate(self):
        # self-initiated disable: refused, ledgered, loop stays ON
        with self.assertRaises(PermissionError):
            self.r.self_improve_set_enabled(self.proposer, False)
        st = self.r.self_improve_status(self.owner)
        self.assertTrue(st["enabled"])
        self.assertEqual(len(st["pending_disable_requests"]), 1)
        events = [e["event"] for e in
                  self.r.self_improve_ledger(self.owner)]
        self.assertIn("self_opt_out_refused", events)
        self.assertIn("disable_requested", events)
        # owner refuses the request: still ON
        rid = st["pending_disable_requests"][0]["id"]
        st = self.r.self_improve_decide_disable(self.owner, rid,
                                                False)
        self.assertTrue(st["enabled"])
        self.assertEqual(st["pending_disable_requests"], [])
        # agent requests again; owner permits: now it turns off
        req = self.r.self_improve_request_disable(
            self.proposer, "please off")
        self.assertFalse(req["applied"])
        self.assertTrue(self.r.self_improve_status(
            self.owner)["enabled"])
        st = self.r.self_improve_decide_disable(
            self.owner, req["request_id"], True)
        self.assertFalse(st["enabled"])
        # agent cannot resume it either; owner can
        with self.assertRaises(PermissionError):
            self.r.self_improve_set_enabled(self.proposer, True)
        self.assertTrue(self.r.self_improve_set_enabled(
            self.owner, True)["enabled"])

    def test_danger_pauses_and_asks_safe_work_proceeds(self):
        cid = self.seed_cycle()
        # danger-anticipated proposal pauses with plain risk
        with self.assertRaises(PermissionError) as cm:
            self.r.self_improve_propose(
                self.proposer, cid, 3, "risky rewrite",
                flags=["destructive", "data_loss_risk"])
        self.assertIn("paused for your permission",
                      str(cm.exception))
        self.assertIn("data could be lost", str(cm.exception))
        events = [e["event"] for e in
                  self.r.self_improve_ledger(self.owner)]
        self.assertIn("danger_paused", events)
        # agent claiming owner approval does not unpause it
        with self.assertRaises(PermissionError):
            self.r.self_improve_propose(
                self.proposer, cid, 3, "risky", flags=["destructive"],
                owner_approved=True)
        # safe improvement on the same cycle proceeds freely
        out = self.r.self_improve_propose(self.proposer, cid, 3,
                                          "safe mid-range fix")
        self.assertEqual(out["state"], "proposed")
        # owner-approved danger action may proceed past the fence
        ok = self.r.self_improve_attempt(
            self.owner, "fix_local", ["irreversible"],
            owner_approved=True)
        self.assertTrue(ok["allowed"])
        with self.assertRaises(PermissionError):
            self.r.self_improve_attempt(
                self.owner, "fix_local", ["security_weakening"])

    def test_dispatch_and_factory_board_carry_default(self):
        for tool in ("self_improve_status",
                     "self_improve_set_enabled",
                     "self_improve_synthetic_proof"):
            self.assertIn(tool, TOOLS)
        res = dispatch(self.r, self.owner_tok,
                       "self_improve_status", {})
        self.assertTrue(res["enabled"])
        board = self.r.factory_board(self.owner)
        self.assertTrue(board["self_improve"]["enabled"])
        self.assertEqual(board["self_improve"]["default"], "on")


if __name__ == "__main__":
    unittest.main()
