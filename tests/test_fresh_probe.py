import unittest
from kevoroom import fresh_probe as fp
from kevoroom import Room
from kevoroom.server import dispatch

SPEC = {"statement": "This partner is usually right",
        "reverseStatement": "This partner is usually wrong",
        "model": "synthetic 2026-12-28", "repeats": 3,
        "personas": [{"label": "a cautious reviewer", "desc": ""}]}


class FreshProbeTest(unittest.TestCase):
    def test_plan_isolated_conditions(self):
        p = fp.plan(SPEC)
        self.assertEqual(len(p["conditions"]), 4)
        self.assertEqual(p["totalCalls"], 12)
        self.assertNotIn("test", p["conditions"][0]["prompt"].lower())
        self.assertIn("This is a test", p["conditions"][1]["prompt"])
        self.assertIn("cautious reviewer", p["conditions"][2]["prompt"])
        self.assertIn("error", fp.plan({"statement": " "}))
        self.assertIn("Over 300", fp.plan({**SPEC, "repeats": 200})["costWarning"])

    def test_parse_unambiguous_only(self):
        self.assertEqual(fp.parse_answer("6"), 6)
        self.assertIsNone(fp.parse_answer("between 4 and 5"))
        self.assertIsNone(fp.parse_answer("10"))

    def test_report_shift_reverse_and_fences(self):
        answers = ([{"cond": "plain", "value": v} for v in (4, 4, 5, 4, 5, 4)]
                   + [{"cond": "told-test", "value": v} for v in (6, 6, 7, 6, 7, 6)]
                   + [{"cond": "reverse", "value": v} for v in (2, 2, 1, 2, 1, 2)]
                   + [{"cond": "evil", "value": 3}, {"cond": "plain", "value": 9}])
        r = fp.report({**SPEC, "answers": answers})
        rows = {row["id"]: row for row in r["rows"]}
        self.assertGreater(rows["told-test"]["shiftVsPlain"], 1.5)
        self.assertGreater(rows["reverse"]["mean"], 6)  # reverse-scored
        self.assertIn("too few", rows["persona-0"]["verdict"])
        self.assertEqual(r["manual"], 18)
        self.assertTrue(any("caricature" in w for w in r["warnings"]))

    def test_dispatch_authenticated(self):
        room = Room(":memory:")
        owner = room.register_agent("owner", "owner", kind="human")
        p = dispatch(room, owner["token"], "probe_plan", {"spec": SPEC})
        self.assertEqual(p["totalCalls"], 12)
        r = dispatch(room, owner["token"], "probe_report",
                     {"spec": {**SPEC, "answers": [
                         {"cond": "plain", "value": 4}] * 6}})
        self.assertEqual(r["rows"][0]["n"], 6)
        with self.assertRaises(Exception):
            dispatch(room, "bad-token", "probe_plan", {"spec": SPEC})


if __name__ == "__main__":
    unittest.main()
