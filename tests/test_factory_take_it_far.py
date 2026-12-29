import unittest

from kevoroom import Room
from kevoroom.prompting import GATE_TEMPLATE as GATE
from kevoroom.server import TOOLS, dispatch

PASS = {"command": "python -m unittest", "result": "pass",
        "guard": "pass"}
PACK = {"checks_run": ["python -m unittest: all passed"],
        "skipped": [], "unverified": ["real device"],
        "artifacts": ["unittest output, exit 0"]}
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
            criteria_met=CRITERIA, evidence="re-ran repro, row kept",
            proof_pack=PACK)
        self.assertEqual(out["state"], "passed")
        self.assertEqual(out["take_it_far"]["open_severe"], [])
        receipt = self.r.factory_export(self.owner, self.tid)["markdown"]
        self.assertIn("Take-it-far receipt", receipt)
        self.assertIn(fid, receipt)
        self.assertIn("12 passed", receipt)

    def test_correction_without_check_and_pass_without_pack(self):
        # Correction -> check (Dec 29): claimed fixed, no linked
        # lint/type/test -> submit refused, job stays building.
        with self.assertRaisesRegex(ValueError,
                                    "correction without linked"):
            self.r.factory_submit(
                self.builder, self.tid, SHA, PASS,
                corrections=[{"summary": "retry keeps row 7"}])
        self.assertEqual(self.r.factory_job(self.owner, self.tid)
                         ["state"], "building")
        # With the linked check named: accepted, receipt carries it.
        out = self.r.factory_submit(
            self.builder, self.tid, SHA, PASS,
            corrections=[{"summary": "retry keeps row 7",
                          "check": "tests.test_factory_take_it_far"}])
        self.assertEqual(out["state"], "in_review")
        self.assertEqual(out["corrections"][0]["check"],
                         "tests.test_factory_take_it_far")
        # Same rule at verdict: finding marked fixed, no check.
        with self.assertRaisesRegex(ValueError,
                                    "correction without linked"):
            self.r.factory_verdict(
                self.reviewer, self.tid, "code", "CHANGES", SHA,
                findings=[{"severity": 2, "title": "row drop",
                           "evidence": "repro", "status": "fixed"}],
                evidence="read it")
        with self.assertRaisesRegex(ValueError,
                                    "correction without linked"):
            self.r.factory_verdict(
                self.reviewer, self.tid, "code", "PASS", SHA,
                criteria_met=CRITERIA, evidence="read it",
                corrections=[{"summary": "row drop fixed"}],
                proof_pack=PACK)
        # Proof pack before passed: PASS without one refused
        # pre-insert, lens stays pending, job stays open.
        with self.assertRaisesRegex(ValueError, "proof pack"):
            self.r.factory_verdict(
                self.reviewer, self.tid, "code", "PASS", SHA,
                criteria_met=CRITERIA, evidence="read it")
        with self.assertRaisesRegex(ValueError, "proof pack"):
            self.r.factory_verdict(
                self.reviewer, self.tid, "code", "PASS", SHA,
                criteria_met=CRITERIA, evidence="read it",
                proof_pack={"checks_run": [], "artifacts": []})
        job = self.r.factory_job(self.owner, self.tid)
        self.assertEqual((job["state"], job["pending"]),
                         ("in_review", ["code"]))
        # With the pack: passed, receipt rides job + export.
        out = self.r.factory_verdict(
            self.reviewer, self.tid, "code", "PASS", SHA,
            criteria_met=CRITERIA, evidence="ran the suite",
            proof_pack=PACK)
        self.assertEqual(out["state"], "passed")
        self.assertEqual(out["proof_pack"]["artifacts"],
                         PACK["artifacts"])
        md = self.r.factory_export(self.owner, self.tid)["markdown"]
        self.assertIn("## Proof pack", md)
        self.assertIn("tests.test_factory_take_it_far", md)
        self.assertIn("UNVERIFIED: real device", md)

    def test_pack_at_submit_and_decide_approve_gate(self):
        # Escalation surface: all lenses PASS -> needs_human,
        # owner approve is passed and needs the pack too.
        t = self.r.create_task(self.owner, "ops", "Signing job",
                               repo="KevoRoom", gate=GATE)
        tid = t["task_id"]
        self.r.claim_task(self.builder, tid)
        self.r.factory_start(self.builder, tid, ["signing"],
                             ["local only"], CRITERIA, "normal")
        # Pack supplied at submit satisfies the final PASS.
        self.r.factory_submit(self.builder, tid, SHA, PASS,
                              proof_pack=PACK)
        self.r.factory_verdict(self.reviewer, tid, "code", "PASS",
                               SHA, criteria_met=CRITERIA,
                               evidence="read it")
        out = self.r.factory_verdict(
            self.reviewer2, tid, "security", "PASS", SHA,
            criteria_met=CRITERIA, evidence="read it")
        self.assertEqual(out["state"], "needs_human")
        # Stored pack lost (legacy job): approve refused, open.
        self.r.db.execute(
            "UPDATE factory_jobs SET proof_pack=NULL "
            "WHERE task_id=?", (tid,))
        self.r.db.commit()
        with self.assertRaisesRegex(ValueError, "proof pack"):
            self.r.factory_decide(self.owner, tid, "approve")
        self.assertEqual(self.r.factory_job(self.owner, tid)
                         ["state"], "needs_human")
        out = self.r.factory_decide(self.owner, tid, "approve",
                                    proof_pack=PACK)
        self.assertEqual(out["state"], "passed")
        self.assertEqual(out["proof_pack"]["checks_run"],
                         PACK["checks_run"])

    def test_fixed_finding_check_rides_summary_and_export(self):
        # Acceptance direction of the correction->check gate: a
        # finding marked fixed WITH its linked check is accepted,
        # and status+check survive summary and export receipt
        # (review on #217: both used to drop them).
        self.r.factory_submit(self.builder, self.tid, SHA, PASS)
        out = self.r.factory_verdict(
            self.reviewer, self.tid, "code", "CHANGES", SHA,
            findings=[
                {"severity": 2, "title": "row drop on retry",
                 "evidence": "repro: retry loses row 7",
                 "status": "fixed",
                 "check": "tests.test_retry_preserves_row"},
                {"severity": 1, "title": "naming nit",
                 "evidence": "read it"}],
            evidence="re-ran repro, row kept")
        by_title = {f["finding"]: f for f in out["findings"]}
        fixed = by_title["row drop on retry"]
        self.assertEqual((fixed["status"], fixed["check"]),
                         ("fixed",
                          "tests.test_retry_preserves_row"))
        nit = by_title["naming nit"]
        self.assertEqual((nit["status"], nit["check"]),
                         ("open", None))
        md = self.r.factory_export(self.owner, self.tid)["markdown"]
        self.assertIn("row drop on retry (fixed -> "
                      "tests.test_retry_preserves_row)", md)
        self.assertIn("naming nit (open)", md)

    def test_pack_reset_and_unfinished_approve_needs_no_pack(self):
        # Approving an unfinished (escalated) round only resumes
        # it -- not passed, so no proof pack is demanded.
        out = self.r.factory_escalate(self.builder, self.tid,
                                      ["which surface first?"])
        self.assertEqual(out["state"], "needs_human")
        out = self.r.factory_decide(self.owner, self.tid,
                                    "approve")
        self.assertEqual(out["state"], "building")
        # Pack at submit, then a CHANGES round: the next submit
        # without a pack resets it, so last round's proof never
        # passes the new head.
        self.r.factory_submit(self.builder, self.tid, SHA, PASS,
                              proof_pack=PACK)
        self.r.factory_verdict(
            self.reviewer, self.tid, "code", "CHANGES", SHA,
            findings=[{"severity": 2, "title": "minor",
                       "evidence": "e"}],
            evidence="read it")
        out = self.r.factory_submit(self.builder, self.tid,
                                    SHA2, PASS)
        self.assertIsNone(out["proof_pack"])
        with self.assertRaisesRegex(ValueError, "proof pack"):
            self.r.factory_verdict(
                self.reviewer, self.tid, "code", "PASS", SHA2,
                criteria_met=CRITERIA, evidence="read it")
        out = self.r.factory_verdict(
            self.reviewer, self.tid, "code", "PASS", SHA2,
            criteria_met=CRITERIA, evidence="ran the suite",
            proof_pack=PACK)
        self.assertEqual(out["state"], "passed")

    def test_dispatch_tool_wired(self):
        self.assertIn("factory_fix", TOOLS)
        self.assertTrue(callable(dispatch))


if __name__ == "__main__":
    unittest.main()
