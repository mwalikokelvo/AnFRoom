"""Idea-rescue C10/D: decision board + launchpad done-check."""
import hashlib
import unittest

from kevoroom.core import Room
from kevoroom.human_gate import (answer, ask, board, record_review,
                                 withdraw)
from kevoroom.launchpad import (create, list_cards, pickup, release,
                                run_check, submit_proof, validate_check)
from kevoroom.server import dispatch

GATE = {"outcome": "Reader slice finished and proven",
        "check": "python -m unittest tests.test_idea_rescue passes",
        "research": ["kevoroom/launchpad.py done-check rules"],
        "interview": {"status": "clear", "note": "directed slice"},
        "examples": ["existing gated task claim path"]}


class RescueTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        reg = self.room.register_agent("owner", "owner")
        self.owner, self.token = self.room.auth(reg["token"]), reg["token"]
        bot = self.room.register_agent("builder", "builder",
                                       ["read", "post", "claim"])
        self.builder = self.room.auth(bot["token"])
        rev = self.room.register_agent("reviewer", "reviewer",
                                       ["read", "post", "verify"])
        self.reviewer = self.room.auth(rev["token"])
        out = self.room.register_agent("outsider", "builder", ["read"])
        self.outsider = self.room.auth(out["token"])
        self.room.create_room(self.owner, "ops")
        self.room.add_member(self.owner, "ops", bot["agent_id"])
        self.room.add_member(self.owner, "ops", rev["agent_id"])

    def test_board_only_pending_and_notice_content_free(self):
        a = ask(self.room, self.builder, "ops", "books",
                "Ship the secret reader slice?", "Yes", ["yes", "no"])
        b = ask(self.room, self.builder, "ops", "spanish",
                "Ship audio?", "Yes", ["yes", "no"])
        answer(self.room, self.owner, b["id"], "yes")
        c = ask(self.room, self.builder, "ops", "room", "Release?")
        withdraw(self.room, self.builder, c["id"])
        out = board(self.room, self.owner, "ops")
        self.assertEqual([p["id"] for p in out["pending"]], [a["id"]])
        self.assertTrue(out["only_decisions"])
        notice = out["wake_notice"]
        self.assertEqual(notice["count"], 1)
        self.assertTrue(notice["content_free"])
        for leak in ("secret", "reader", "books", "Ship"):
            self.assertNotIn(leak, notice["text"])
        answer(self.room, self.owner, a["id"], "no")
        empty = board(self.room, self.owner, "ops")
        self.assertEqual(empty["wake_notice"]["text"],
                         "Nothing needs you.")
        with self.assertRaises(PermissionError):
            board(self.room, self.outsider, "ops")

    def test_no_card_without_runnable_done_check(self):
        for kind, expect in [("", "x"), ("shell", "rm -rf /"),
                             ("contains", ""), ("sha256", "abc"),
                             ("min_words", "0"), ("matches", "(["),
                             ("matches", "(a+)+$")]:
            with self.assertRaises(ValueError, msg=(kind, expect)):
                create(self.room, self.builder, "ops", "Card",
                       kind, expect, GATE)
        self.assertEqual(list_cards(self.room, self.owner, "ops"), [])

    def test_pickup_named_atomic_and_proof_gates_close(self):
        card = create(self.room, self.builder, "ops", "Reader slice",
                      "contains", "ALL TESTS PASS", GATE)
        with self.assertRaisesRegex(ValueError, "pick the card up"):
            submit_proof(self.room, self.builder, card["id"],
                         "ALL TESTS PASS")
        taken = pickup(self.room, self.builder, card["id"])
        self.assertEqual(taken["taker_name"], "builder")
        with self.assertRaisesRegex(ValueError, "taker: builder"):
            pickup(self.room, self.reviewer, card["id"])
        with self.assertRaises(PermissionError):
            submit_proof(self.room, self.reviewer, card["id"],
                         "ALL TESTS PASS")
        fail = submit_proof(self.room, self.builder, card["id"],
                            "some tests pass")
        self.assertEqual(fail["state"], "taken")
        self.assertEqual(fail["attempts"], 1)
        self.assertFalse(fail["check"]["passed"])
        done = submit_proof(self.room, self.builder, card["id"],
                            "log: ALL TESTS PASS (412)")
        self.assertEqual(done["state"], "closed")
        self.assertEqual(done["attempts"], 2)
        self.assertEqual(done["proof_sha256"], hashlib.sha256(
            b"log: ALL TESTS PASS (412)").hexdigest())
        self.assertIn("closed by builder", done["receipt"])
        with self.assertRaisesRegex(ValueError, "already closed"):
            submit_proof(self.room, self.builder, card["id"],
                         "ALL TESTS PASS")

    def test_release_returns_to_pool_history_kept(self):
        card = create(self.room, self.builder, "ops", "Audio",
                      "min_words", "3", GATE)
        pickup(self.room, self.builder, card["id"])
        submit_proof(self.room, self.builder, card["id"], "too short")
        with self.assertRaises(PermissionError):
            release(self.room, self.reviewer, card["id"])
        back = release(self.room, self.builder, card["id"])
        self.assertEqual((back["state"], back["taker_name"],
                          back["attempts"]), ("open", None, 1))
        pickup(self.room, self.reviewer, card["id"])
        done = submit_proof(self.room, self.reviewer, card["id"],
                            "three word proof")
        self.assertEqual(done["state"], "closed")

    def test_check_kinds_actually_run(self):
        self.assertTrue(run_check("sha256", hashlib.sha256(
            b"proof").hexdigest(), "proof")[0])
        self.assertFalse(run_check("not_contains", "FAIL",
                                   "1 FAIL")[0])
        self.assertTrue(run_check("json_has_key", "merged",
                                  '{"merged": true}')[0])
        self.assertFalse(run_check("json_has_key", "merged",
                                   "not json")[0])
        self.assertTrue(run_check("matches", r"PR #\d+ merged",
                                  "PR #42 merged")[0])
        validate_check("contains", "ok")

    def test_escalation_counts_once_not_twice(self):
        for sha in ("a" * 40, "b" * 40, "c" * 40):
            record_review(self.room, self.reviewer, "ops", "books",
                          sha, "changes")
        out = board(self.room, self.owner, "ops")
        self.assertEqual(len(out["pending"]), 1)
        self.assertEqual(out["escalated"], [])
        self.assertEqual(out["wake_notice"]["count"], 1)
        answer(self.room, self.owner, out["pending"][0]["id"],
               "change approach")
        # Ask answered, escalation clearing still owed: stands alone.
        out = board(self.room, self.owner, "ops")
        self.assertEqual(out["pending"], [])
        self.assertEqual(len(out["escalated"]), 1)
        self.assertEqual(out["wake_notice"]["count"], 1)

    def test_dispatch_round_trip(self):
        ask(self.room, self.builder, "ops", "books", "Ship?",
            "Yes", ["yes", "no"])
        out = dispatch(self.room, self.token, "decision_board",
                       {"room": "ops"})
        self.assertEqual(out["wake_notice"]["count"], 1)
        card = dispatch(self.room, self.token, "launchpad_create",
                        {"room": "ops", "title": "Slice",
                         "check_kind": "contains",
                         "check_expect": "DONE", "gate": GATE})
        dispatch(self.room, self.token, "launchpad_pickup",
                 {"card_id": card["id"]})
        done = dispatch(self.room, self.token, "launchpad_proof",
                        {"card_id": card["id"], "proof": "DONE ok"})
        self.assertEqual(done["state"], "closed")


    def test_ungated_card_cannot_be_created_or_picked_up(self):
        with self.assertRaisesRegex(ValueError, "prompt gate"):
            create(self.room, self.builder, "ops", "Ungated",
                   "contains", "DONE")
        card = create(self.room, self.builder, "ops", "Gated",
                      "contains", "DONE", GATE)
        # Legacy/intake card: gate stripped -> pickup refused.
        self.room.db.execute(
            "UPDATE launchpad_cards SET gate=NULL WHERE id=?",
            (card["id"],))
        self.room.db.commit()
        with self.assertRaisesRegex(ValueError, "intake-only"):
            pickup(self.room, self.builder, card["id"])

    def test_matches_proof_not_silently_truncated(self):
        with self.assertRaisesRegex(ValueError, "truncated"):
            run_check("matches", "DONE$", "x" * 20001 + "DONE")

    def test_receipt_names_submitter_not_only_taker(self):
        card = create(self.room, self.builder, "ops", "Receipt",
                      "contains", "DONE", GATE)
        pickup(self.room, self.builder, card["id"])
        done = submit_proof(self.room, self.owner, card["id"],
                            "DONE ok")
        self.assertIn("closed by owner (taker: builder)",
                      done["receipt"])


if __name__ == "__main__":
    unittest.main()
