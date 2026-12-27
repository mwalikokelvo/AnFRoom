import unittest

from kevoroom.study_accountability import TOPICS, checkin, weekly_proof


class StudyAccountability(unittest.TestCase):
    def test_checkin_carries_proof_and_partner_question(self):
        c = checkin(4, 10, "money", "Saving 7% beat debt 7% by the same growth figure.")
        self.assertEqual(c["kind"], "study-checkin")
        self.assertIn("day 4/10", c["text"])
        self.assertIn("calculator", c["partner_question"])

    def test_every_topic_has_a_proof_question(self):
        for topic in TOPICS:
            self.assertTrue(checkin(1, 15, topic, "did the practice")["partner_question"])

    def test_integrate_day_without_topic(self):
        c = checkin(10, 10, None, "Proof page written; carrying the journal habit.")
        self.assertIn("integrate/review/prove", c["text"])

    def test_no_proof_no_checkin(self):
        for bad in [(1, 10, "values", "   "), (11, 10, "values", "note"),
                    (1, 30, "values", "note"), (1, 10, "astrology", "note")]:
            with self.assertRaises(ValueError):
                checkin(*bad)

    def test_weekly_proof_names_gaps_and_resume_rule(self):
        rows = [checkin(1, 10, "persuasion", "labelled an ad"),
                checkin(3, 10, "nervous-system", "walk settled me")]
        summary = weekly_proof(rows)
        self.assertEqual(summary["days_proven"], [1, 3])
        self.assertIn("never resets", summary["line"])
        self.assertEqual(weekly_proof([])["count"], 0)


if __name__ == "__main__":
    unittest.main()
