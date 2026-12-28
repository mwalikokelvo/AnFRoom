import unittest
from pathlib import Path

from kevoroom import Room
from kevoroom.prompting import GATE_TEMPLATE as GATE
from kevoroom.server import TOOLS, dispatch

INTENT = {"plan": ["spec", "criteria"],
          "build": ["parser", "tests", "docs"],
          "review": ["hostile review"], "fix": ["weakest fixed"],
          "proof": ["tests pass"], "land": ["pr merged"]}
PASS = {"command": "python -m unittest", "result": "pass",
        "guard": "pass"}


class DriftGatesTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("owner", "owner")
        self.owner_tok = k["token"]
        self.owner = self.r.auth(k["token"])
        b = self.r.register_agent("builder", "builder",
                                  ["read", "post", "claim"])
        self.builder = self.r.auth(b["token"])
        self.r.create_room(self.owner, "ops")
        self.r.add_member(self.owner, "ops", b["agent_id"])
        self.tid = self.make_job("Drift job")
        self.r.drift_declare(self.builder, self.tid, INTENT)

    def make_job(self, title):
        t = self.r.create_task(self.owner, "ops", title,
                               repo="KevoRoom", gate=GATE)
        self.r.claim_task(self.builder, t["task_id"])
        self.r.factory_start(self.builder, t["task_id"], ["parser"],
                             ["local only"], ["parses the file"],
                             "normal")
        return t["task_id"]

    def drift_build(self):
        self.r.drift_check(self.builder, self.tid, "plan",
                           ["spec", "criteria"])
        self.r.drift_advance(self.builder, self.tid, "plan")
        return self.r.drift_check(
            self.builder, self.tid, "build", ["parser", "shiny-ui"],
            findings=[{"severity": 5,
                       "title": "tests and docs missing"}])

    def test_drift_meter_gate_and_cost_math(self):
        d = self.drift_build()
        self.assertEqual(d["drift_score"], 72)
        self.assertEqual(d["band"], "off-course")
        self.assertTrue(d["gate_open"])
        self.assertEqual(d["missing"], ["tests", "docs"])
        self.assertEqual(d["extra"], ["shiny-ui"])
        self.assertEqual(d["cost"]["stage_index"], 1)
        self.assertLess(d["cost"]["rework_units_now"],
                        d["cost"]["rework_units_at_end"])
        self.assertGreater(
            d["cost"]["units_saved_by_correcting_now"], 0)
        # only the drifted stage waits
        with self.assertRaises(PermissionError):
            self.r.drift_advance(self.builder, self.tid, "build")
        # factory submit is that stage's forward step: held too
        with self.assertRaises(PermissionError):
            self.r.factory_submit(self.builder, self.tid, "a" * 40,
                                  PASS)

    def test_batched_needs_you_and_parallel_work_continues(self):
        d = self.drift_build()
        other = self.make_job("Parallel job")
        self.r.drift_declare(self.builder, other, {"plan": ["spec"]})
        self.r.drift_check(self.builder, other, "plan", ["spec"])
        out = self.r.drift_advance(self.builder, other, "plan")
        self.assertEqual(out["current_stage"], "build")
        q = self.r.drift_needs_you(self.owner)
        self.assertEqual(q["count"], 1)
        self.assertEqual(q["decisions"][0]["n"], 1)
        self.assertEqual(q["decisions"][0]["check_id"],
                         d["check_id"])
        self.assertIn("one batched numbered list", q["label"])

    def test_gate_cannot_be_rechecked_or_rewritten_away(self):
        self.drift_build()
        with self.assertRaises(PermissionError):
            self.r.drift_check(self.builder, self.tid, "build",
                               ["parser", "tests", "docs"])
        with self.assertRaises(PermissionError):
            self.r.drift_declare(self.builder, self.tid,
                                 {"build": ["parser", "shiny-ui"]})

    def test_opinion_injection_applies_and_receipts_in_export(self):
        d = self.drift_build()
        with self.assertRaises(PermissionError):  # owner only
            self.r.drift_inject_opinion(
                self.builder, d["check_id"], "accept_drift", "fine")
        rec = self.r.drift_inject_opinion(
            self.owner, d["check_id"], "correct_course",
            "tests and docs were the point; redo build")
        self.assertTrue(rec["recheck_required"])
        self.assertGreater(
            rec["cost"]["units_saved_by_correcting_now"], 0)
        with self.assertRaises(ValueError):  # redo needs recheck
            self.r.drift_advance(self.builder, self.tid, "build")
        fixed = self.r.drift_check(self.builder, self.tid, "build",
                                   ["parser", "tests", "docs"])
        self.assertEqual(fixed["drift_score"], 0)
        self.assertEqual(fixed["band"], "on-track")
        self.r.drift_advance(self.builder, self.tid, "build")
        # submit unblocked once the gate is answered + rechecked
        self.r.factory_submit(self.builder, self.tid, "a" * 40, PASS)
        md = self.r.factory_export(self.owner, self.tid)["markdown"]
        self.assertIn("Drift gates", md)
        self.assertIn("tests and docs were the point", md)
        self.assertIn("correct_course", md)
        job = self.r.factory_job(self.owner, self.tid)
        self.assertTrue(job["drift_gates"]["declared"])
        self.assertEqual(len(job["drift_gates"]["opinions"]), 1)

    def test_update_intent_and_accept_drift_apply(self):
        d = self.drift_build()
        rec = self.r.drift_inject_opinion(
            self.owner, d["check_id"], "update_intent",
            "ui first is fine, tests still owed",
            new_intent=["parser", "shiny-ui", "tests"])
        self.assertIn("replaced", rec["applied"])
        s = self.r.drift_summary(self.owner, self.tid)
        self.assertEqual(s["intent"]["build"],
                         ["parser", "shiny-ui", "tests"])
        d2 = self.r.drift_check(self.builder, self.tid, "build",
                                ["parser", "shiny-ui"])
        self.assertTrue(d2["gate_open"])
        self.r.drift_inject_opinion(self.owner, d2["check_id"],
                                    "accept_drift",
                                    "ship without tests this once")
        s = self.r.drift_summary(self.owner, self.tid)
        self.assertEqual(s["intent"]["build"],
                         ["parser", "shiny-ui"])
        self.assertEqual(s["opinions"][-1]["drift_score"],
                         d2["drift_score"])  # accepted score kept

    def test_presets_and_agent_cannot_disable(self):
        for preset in ("off", "danger_only"):
            with self.assertRaises(PermissionError):
                self.r.drift_set_preset(self.builder, preset)
        st = self.r.drift_status(self.owner)
        self.assertEqual(st["preset"], "drift_threshold")
        # agent may tighten
        self.r.drift_set_preset(self.builder, "every_stage")
        d = self.r.drift_check(self.builder, self.tid, "plan",
                               ["spec", "criteria"])
        self.assertTrue(d["gate_open"])  # even on-track: slot held
        self.assertEqual(d["drift_score"], 0)
        self.r.drift_inject_opinion(self.owner, d["check_id"],
                                    "accept_drift", "plan ok")
        # owner may turn off; danger still pauses, labelled
        self.r.drift_set_preset(self.owner, "off")
        d2 = self.r.drift_check(self.builder, self.tid, "build",
                                ["something else"])
        self.assertFalse(d2["gate_open"])
        d3 = self.r.drift_check(self.builder, self.tid, "proof",
                                ["tests pass"],
                                danger_flags=["release"])
        self.assertTrue(d3["gate_open"])
        self.assertIn("danger", d3["gate_why"])

    def test_empty_intent_and_unknown_stage_refused(self):
        with self.assertRaises(ValueError):
            self.r.drift_declare(self.builder, self.tid,
                                 {"build": []})
        with self.assertRaises(ValueError):
            self.r.drift_declare(self.builder, self.tid,
                                 {"nope": ["x"]})
        with self.assertRaises(ValueError):
            self.r.drift_check(self.builder, self.tid, "land",
                               ["pr merged"],
                               danger_flags=["bogus"])

    def test_synthetic_proof_stage2_catch_and_saving(self):
        proof = self.r.drift_synthetic_proof(self.owner)
        self.assertTrue(proof["synthetic"])
        self.assertEqual(proof["drifted_stage"], "build")
        self.assertEqual(proof["stage_index"], 1)
        self.assertTrue(proof["gate_caught"])
        self.assertFalse(proof["held"]["can_advance"])
        self.assertEqual(
            proof["parallel_job_advanced"]["current_stage"],
            "build")
        self.assertEqual(proof["recheck_score"], 0)
        self.assertGreater(
            proof["cost"]["units_saved_by_correcting_now"], 0)

    def test_dispatch_and_panel_wired(self):
        for name in ("drift_status", "drift_set_preset",
                     "drift_declare", "drift_check", "drift_advance",
                     "drift_needs_you", "drift_inject_opinion",
                     "drift_summary", "drift_synthetic_proof"):
            self.assertIn(name, TOOLS)
        out = dispatch(self.r, self.owner_tok, "drift_status", {})
        self.assertIn("needs_you", out)
        static = Path(__file__).parent.parent / "kevoroom" / "static"
        js = (static / "drift-gates.js").read_text()
        self.assertIn("48px", js)
        self.assertIn("#0b3d2e", js)  # house deep green
        self.assertIn("drift_inject_opinion", js)
        index = (static / "index.html").read_text()
        self.assertIn("drift-gates-app", index)
        # Lazy on first More open (shell caps restored, SPEED.md):
        # loader in app.js, no cold-load defer tag in index.
        self.assertNotIn('src="/drift-gates.js"', index)
        app = (static / "app.js").read_text()
        self.assertIn('lazy("drift-gates.js"', app)


if __name__ == "__main__":
    unittest.main()
