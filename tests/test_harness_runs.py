import unittest
from kevoroom.harness_runs import compare, one_line_change, selection_gate, report_md

FAIR = {"task_id": "resources-page", "prompt_hash": "p1", "start_commit": "abc123"}
OK = {"tests_pass": 3, "tests_total": 3, "build": True, "typecheck": True}


def run(tool, **kw):
    r = dict(FAIR, tool=tool, model="m1", verified=dict(OK), minutes=5)
    r.update(kw)
    return r


class Compare(unittest.TestCase):
    def setUp(self):
        self.runs = [
            run("Asker", asked_before_code=3, disagreements_reported=5, minutes=4),
            run("Prover", scope_violations=["edited home file"], minutes=6),
            run("Learner", learned=True, minutes=5),
        ]

    def test_winner_depends_on_need(self):
        self.assertEqual(compare(self.runs, "ask-first")["winner"], "Asker")
        self.assertEqual(compare(self.runs, "decide-and-learn")["winner"], "Learner")
        self.assertEqual(compare(self.runs, "decide-and-prove")["winner"], "Asker")
        self.assertEqual(compare(self.runs, "fastest-verified")["winner"], "Asker")

    def test_unfair_when_prompt_or_commit_differs(self):
        bad = [run("A"), run("B", prompt_hash="other")]
        r = compare(bad)
        self.assertFalse(r["fair"]); self.assertIsNone(r["winner"])
        self.assertIn("prompt_hash", r["mismatches"][0])

    def test_unverified_never_wins(self):
        runs = [run("Fast", minutes=1, verified={"tests_pass": 0, "tests_total": 3,
                                                 "build": True, "typecheck": True}),
                run("Slow", minutes=9)]
        r = compare(runs, "fastest-verified")
        self.assertEqual(r["winner"], "Slow")
        self.assertTrue(any("unverified" in n for n in r["notes"]))

    def test_no_verified_no_winner_and_model_note(self):
        runs = [run("A", model="m1", verified={}), run("B", model="m2", verified={})]
        r = compare(runs)
        self.assertIsNone(r["winner"])
        self.assertTrue(any("models differ" in n for n in r["notes"]))

    def test_bad_inputs(self):
        with self.assertRaises(ValueError): compare([run("A")])
        with self.assertRaises(ValueError): compare(self.runs, "vibes")
        with self.assertRaises(ValueError): compare([run("A", minutes=-1), run("B")])

    def test_missing_cost_never_wins_cheapest_and_nan_rejected(self):
        runs = [run("Unknown"), run("Priced", cost=5)]
        del runs[0]["minutes"]
        self.assertEqual(compare(runs, "cheapest-verified")["winner"], "Priced")
        with self.assertRaises(ValueError):
            compare([run("A", minutes=float("nan")), run("B")])

    def test_missing_and_invalid_fairness_ids_are_not_fair(self):
        for field in FAIR:
            for value in (None, "", "   ", 123, True):
                with self.subTest(field=field, value=value):
                    r = compare([run("A", **{field: value}), run("B", **{field: value})])
                    self.assertFalse(r["fair"])
                    self.assertIsNone(r["winner"])

    def test_metric_requires_measurement_but_zero_is_valid(self):
        for need, field in (("fastest-verified", "minutes"),
                            ("cheapest-verified", "cost")):
            a, b = run("A"), run("B")
            a.pop(field, None)
            b.pop(field, None)
            self.assertIsNone(compare([a, b], need)["winner"])
            b[field] = None
            self.assertIsNone(compare([a, b], need)["winner"])
            b[field] = 0
            self.assertEqual(compare([a, b], need)["winner"], "B")

    def test_claimed_counts_must_be_positive_integers(self):
        for total, passed in ((True, True), (3, True), (-1, -1), (1.5, 1.5), (1, 1.0), (0, 0)):
            with self.subTest(total=total, passed=passed):
                bad = dict(OK, tests_total=total, tests_pass=passed)
                r = compare([run("Bad", verified=bad), run("Also bad", verified=bad)])
                self.assertIsNone(r["winner"])
        self.assertIsNone(compare([run("A", verified=True), run("B", verified=True)])["winner"])

    def test_tool_name_required_and_model_unknown_not_faked(self):
        for value in (None, "", "   ", 0, True):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    compare([run(value), run("B")])
        result = compare([run("A", model=None), run("B", model=None)])
        self.assertEqual(result["profiles"][0]["model"], "")
        self.assertTrue(any("caller-reported" in note for note in result["notes"]))

    def test_report(self):
        md = report_md(compare(self.runs, "ask-first"))
        self.assertIn("Asker", md); self.assertIn("verified", md)


class OneLine(unittest.TestCase):
    def test_one_line_attributable(self):
        b = run("Tool", instructions=["reuse the card"], asked_before_code=0)
        a = run("Tool", instructions=["ask before deciding"], asked_before_code=4)
        r = one_line_change(b, a)
        self.assertIn("attributable", r["attribution"])
        self.assertEqual(r["moved"]["asked_before_code"], (0, 4))

    def test_order_and_duplicates_matter(self):
        for before, after in ((["a"], ["a", "b", "c"]),
                              (["a", "b", "c"], ["a"]),
                              (["a", "b"], ["b", "a"]),
                              (["a", "b"], ["b", "c", "a"])):
            with self.subTest(before=before, after=after):
                result = one_line_change(run("Tool", instructions=before),
                                         run("Tool", instructions=after))
                self.assertIn("UNVERIFIED", result["attribution"])
        for before, after, added, removed in (
            (["a"], ["a", "a"], ["a"], []),
            (["a", "a"], ["a"], [], ["a"]),
            (["a", "b", "c"], ["a", "x", "c"], ["x"], ["b"]),
            (["a", "c"], ["a", "b", "c"], ["b"], [])):
            result = one_line_change(run("Tool", instructions=before),
                                     run("Tool", instructions=after))
            self.assertEqual(result["added"], added)
            self.assertEqual(result["removed"], removed)
            self.assertIn("attributable", result["attribution"])

    def test_attribution_requires_same_known_comparison_context(self):
        for field in (*FAIR, "model"):
            for value in (None, "", "   ", "changed", 0):
                with self.subTest(field=field, value=value):
                    b = run("Tool", instructions=["a"])
                    a = run("Tool", instructions=["b"], **{field: value})
                    result = one_line_change(b, a)
                    self.assertIn("UNVERIFIED", result["attribution"])
                    self.assertIn(field, result["attribution"])
                    self.assertEqual(result["added"], ["b"])
                    self.assertEqual(result["removed"], ["a"])
            b, a = run("Tool", instructions=["a"]), run("Tool", instructions=["b"])
            del b[field]
            del a[field]
            self.assertIn("UNVERIFIED", one_line_change(b, a)["attribution"])

    def test_invalid_tool_and_instructions_not_silently_empty(self):
        for invalid in (None, "", "   ", False, 0):
            with self.assertRaises(ValueError):
                one_line_change(run(invalid, instructions=["a"]), run(invalid, instructions=["b"]))
        for invalid in (None, "", False, 0, {}):
            with self.assertRaises(ValueError):
                one_line_change(run("Tool", instructions=invalid), run("Tool", instructions=["b"]))
        result = one_line_change(run("Tool"), run("Tool", instructions=["b"]))
        self.assertIn("UNVERIFIED", result["attribution"])
        self.assertEqual(result["added"], ["b"])

    def test_many_lines_unverified(self):
        b = run("Tool", instructions=["a", "b"])
        a = run("Tool", instructions=["c", "d", "e"])
        self.assertIn("UNVERIFIED", one_line_change(b, a)["attribution"])


class Selection(unittest.TestCase):
    def test_dev_gain_without_held_out_keeps_parent(self):
        r = selection_gate({"name": "old", "dev_score": 60, "held_out_score": 55, "cost": 10},
                           {"name": "new", "dev_score": 75, "held_out_score": 54, "cost": 4})
        self.assertFalse(r["keep_candidate"])
        self.assertIn("flatters", r["warning"])

    def test_raw_gain_decides_without_rounding(self):
        p = {"dev_score": 1, "held_out_score": .900, "cost": 0}
        self.assertTrue(selection_gate(p, dict(p, held_out_score=.904))["keep_candidate"])
        self.assertFalse(selection_gate(p, dict(p, held_out_score=.900))["keep_candidate"])
        self.assertFalse(selection_gate(p, dict(p, held_out_score=.899))["keep_candidate"])

    def test_missing_required_selection_fields_fail_honestly(self):
        p = {"dev_score": 1, "held_out_score": .900, "cost": 0}
        for field in p:
            incomplete = dict(p)
            del incomplete[field]
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    selection_gate(p, incomplete)

    def test_held_out_win_adopts(self):
        r = selection_gate({"dev_score": 60, "held_out_score": 55, "cost": 10},
                           {"dev_score": 62, "held_out_score": 58, "cost": 12})
        self.assertTrue(r["keep_candidate"]); self.assertEqual(r["held_out_gain"], 3)


if __name__ == "__main__":
    unittest.main()
