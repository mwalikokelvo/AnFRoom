import unittest

from kevoroom.shorts_desk import (check_script, export_json,
                                  metrics_verdict, render_html)

GOOD = {
    "problem": "Overdue invoices hide in a long list",
    "feature": "Overdue filter",
    "hook": "Need only the invoices that need attention?",
    "beats": [
        {"say": "Open invoices and choose Overdue here.",
         "show": "Real invoice list, Overdue filter tapped"},
        {"say": "Three invoices remain, oldest first, with totals.",
         "show": "Filtered list of three, totals visible"},
        {"say": "That is the whole job, done in seconds, with nothing else to sort through today.",
         "show": "Same list, timer overlay from the recording"},
    ],
    "cta": "Try the overdue filter on your own list",
    "captions": True,
}


class ShortsDeskTests(unittest.TestCase):
    def test_good_script_ready_and_timed(self):
        p = check_script(GOOD)
        self.assertTrue(p["ready"], p["fixes"])
        self.assertTrue(15 <= p["est_seconds"] <= 45)
        self.assertEqual(p["shots"][0]["label"], "hook")
        self.assertIn("manual", p["markdown"])
        self.assertIn('"ready": true', export_json(p))

    def test_slop_fake_stats_and_vague_cta_caught(self):
        bad = {**GOOD, "hook": "Elevate your journey with our seamless "
                               "revolutionary platform for everyone today right now please",
               "beats": [{"say": "Join 10,000+ happy customers, guaranteed.",
                          "show": ""}],
               "cta": "Get started, subscribe and download now",
               "captions": False}
        p = check_script(bad)
        self.assertFalse(p["ready"])
        for k in ("hook_fast", "single_cta", "captions_on",
                  "proof_on_screen", "no_fake_stats", "no_slop_phrases",
                  "cta_names_the_thing"):
            self.assertFalse(p["checks"][k], k)
        self.assertGreaterEqual(len(p["fixes"]), 6)

    def test_posting_and_account_fields_rejected(self):
        for field in ("post", "publish", "upload", "schedule", "price",
                      "token"):
            with self.assertRaises(ValueError):
                check_script({**GOOD, field: True})

    def test_hostile_input_rejected(self):
        for spec in (None, [], {**GOOD, "beats": []},
                     {**GOOD, "beats": [{"say": "x"}] * 13},
                     {**GOOD, "captions": "yes"},
                     {**GOOD, "hook": "x" * 161},
                     {**GOOD, "problem": ["a", "b"]}):
            with self.assertRaises(ValueError):
                check_script(spec)

    def test_html_escapes_script_text(self):
        p = check_script({**GOOD, "feature": "<script>alert(1)</script>"})
        self.assertNotIn("<script>alert", render_html(p))

    def test_views_only_trap_and_ranking(self):
        v = metrics_verdict([
            {"title": "viral but empty", "views": 50000, "qualified": 0},
            {"title": "small and real", "views": 800, "qualified": 24},
            {"title": "too new", "views": 40, "qualified": 2}])
        self.assertEqual(v["best"], "small and real")
        by = {r["title"]: r for r in v["rows"]}
        self.assertIn("views-only trap", by["viral but empty"]["verdict"])
        self.assertIn("insufficient", by["too new"]["verdict"])
        self.assertGreater(by["small and real"]["wilson_lower"], 0.005)

    def test_metrics_hostile_input(self):
        for rows in ([], [{"title": "x", "views": -1, "qualified": 0}],
                     [{"title": "x", "views": True, "qualified": 0}],
                     [{"title": "x", "views": 10, "qualified": 11}],
                     [{"title": "x", "views": 1.5, "qualified": 0}]):
            with self.assertRaises(ValueError):
                metrics_verdict(rows)


if __name__ == "__main__":
    unittest.main()
