import unittest

from kevoroom import Room
from kevoroom.prompting import GATE_TEMPLATE as GATE
from kevoroom.server import TOOLS, dispatch

PASS = {"command": "python -m unittest", "result": "pass",
        "guard": "pass"}
SHA, SHA2 = "a" * 40, "b" * 40
CRITERIA = ["parses the file", "no data loss"]
SEVERE = {"severity": 5, "title": "drops a row on retry",
          "evidence": "repro: retry loses row 7"}


class TakeItFarFactoryTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("owner", "owner")
        self.owner = self.r.auth(k["token"])
        b = self.r.register_agent("builder", "builder",
                                  ["read", "post", "claim"])
        self.builder = self.r.auth(b["token"])
        self.r.create_room(self.owner, "ops")
        self.r.add_member(self.owner, "ops", b["agent_id"])
        v = self.r.register_agent("rev1", "reviewer",
                                  ["read", "post", "verify"])
        self.r.add_member(self.owner, "ops", v["agent_id"])
        self.reviewer = self.r.auth(v["token"])
        v2 = self.r.register_agent("rev2", "reviewer",
                                   ["read", "post", "verify"])
        self.r.add_member(self.owner, "ops", v2["agent_id"])
        self.reviewer2 = self.r.auth(v2["token"])
        t = self.r.create_task(self.owner, "ops", "Loop job",
                               repo="KevoRoom", gate=GATE)
        self.tid = t["task_id"]
        self.r.claim_task(self.builder, self.tid)
        self.r.factory_start(self.builder, self.tid, ["parser"],
                             ["local only"], CRITERIA, "normal")

    def test_no_passed_without_review_and_self_review_refused(self):
        self.r.factory_submit(self.builder, self.tid, SHA, PASS)
        job = self.r.factory_job(self.owner, self.tid)
        self.assertEqual(job["state"], "in_review")  # not done
        self.assertEqual(job["take_it_far"]["reviews"], 0)
        with self.assertRaises(PermissionError):
            self.r.factory_verdict(self.builder, self.tid, "code",
                                   "PASS", SHA, evidence="trust me")

    def test_pass_with_severe_and_severe_without_evidence_refused(self):
        self.r.factory_submit(self.builder, self.tid, SHA, PASS)
        with self.assertRaises(ValueError):
            self.r.factory_verdict(
                self.reviewer, self.tid, "code", "PASS", SHA,
                findings=[SEVERE], evidence="read it")
        with self.assertRaises(ValueError):
            self.r.factory_verdict(
                self.reviewer, self.tid, "code", "CHANGES", SHA,
                findings=[{"severity": 4, "title": "x"}],
                evidence="read it")

    def test_severe_blocks_iterate_until_fix_proof_then_fresh_pass(self):
        self.r.factory_submit(self.builder, self.tid, SHA, PASS)
        out = self.r.factory_verdict(
            self.reviewer, self.tid, "code", "CHANGES", SHA,
            findings=[{"severity": 2, "title": "minor", "evidence": "e"},
                      SEVERE],
            criteria_met=["parses the file"],
            criteria_unmet=["no data loss"],
            evidence="ran repro")
        self.assertEqual(out["state"], "rework")
        # weakest first
        self.assertEqual(out["findings"][0]["severity"], 5)
        fid = out["findings"][0]["id"]
        self.assertEqual([f["id"] for f in
                          out["take_it_far"]["open_severe"]], [fid])
        # iterate without fix+proof: blocked
        with self.assertRaises(ValueError):
            self.r.factory_submit(self.builder, self.tid, SHA2, PASS)
        # fix without proof / at old head / by reviewer: refused
        for args in [(self.builder, fid, "fixed", "", SHA2),
                     (self.builder, fid, "fixed", "tests pass", SHA),
                     (self.reviewer, fid, "fixed", "tests pass", SHA2)]:
            with self.assertRaises((ValueError, PermissionError)):
                self.r.factory_fix(args[0], self.tid, *args[1:])
        out = self.r.factory_fix(self.builder, self.tid, fid,
                                 "retry keeps row 7",
                                 "unittest retry test: 12 passed", SHA2)
        # builder say-so does not close it
        self.assertEqual(
            out["take_it_far"]["open_severe"][0]["status"],
            "fix_recorded_awaiting_fresh_review")
        # wrong-head submit blocked even with a fix on record
        with self.assertRaises(ValueError):
            self.r.factory_submit(self.builder, self.tid,
                                  "c" * 40, PASS)
        with self.assertRaises(ValueError):  # original head too
            self.r.factory_submit(self.builder, self.tid, SHA, PASS)
        # fix alone never passes: fresh round must re-judge
        self.r.factory_submit(self.builder, self.tid, SHA2, PASS)
        self.assertEqual(self.r.factory_job(self.owner, self.tid)
                         ["state"], "in_review")
        out = self.r.factory_verdict(
            self.reviewer2, self.tid, "code", "PASS", SHA2,
            criteria_met=CRITERIA, evidence="re-ran repro, row kept")
        self.assertEqual(out["state"], "passed")
        self.assertEqual(out["take_it_far"]["open_severe"], [])
        receipt = self.r.factory_export(self.owner, self.tid)["markdown"]
        self.assertIn("Take-it-far receipt", receipt)
        self.assertIn(fid, receipt)
        self.assertIn("12 passed", receipt)

    def test_dispatch_tool_wired(self):
        self.assertIn("factory_fix", TOOLS)
        self.assertTrue(callable(dispatch))


if __name__ == "__main__":
    unittest.main()
