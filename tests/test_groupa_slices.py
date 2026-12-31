

import unittest

from kevoroom.groupa_slices import (BrainStore, CallLog, MorningDigest,
                           is_good_morning, validate_remix)


class MemoryTests(unittest.TestCase):
    def test_remember_recall_open_items(self):
        b = BrainStore()
        self.assertEqual(b.count(), 0)  # installs start empty
        b.remember("Books reader voice still open, waiting on ears test",
                   tags=["books"])
        b.remember("Spanish story finished and merged", tags=["spanish"])
        hits = b.recall("reader voice")
        self.assertEqual(len(hits), 1)
        self.assertIn("waiting", hits[0]["text"])
        open_items = b.open_items()
        self.assertEqual(len(open_items), 1)
        self.assertIn("waiting", open_items[0]["why"])

    def test_empty_and_oversize_rejected(self):
        b = BrainStore()
        with self.assertRaises(ValueError):
            b.remember("   ")
        with self.assertRaises(ValueError):
            b.remember("x" * 4001)
        self.assertEqual(b.recall(""), [])


class DigestTests(unittest.TestCase):
    def test_build_cache_history_and_manual_speech_label(self):
        d = MorningDigest()
        sections = {"needs_you": ["Approve release"], "blocked": ["CI queue"]}
        first = d.build("2026-12-28", sections)
        self.assertFalse(first["cached"])
        self.assertIn("Needs you: 1", first["text"])
        self.assertTrue(first["spoken_text"].startswith("Good morning."))
        self.assertIn("manual", first["speech"])
        self.assertIn("no cloud voice", first["speech"])
        again = d.build("2026-12-28", sections)
        self.assertTrue(again["cached"])  # cache hit on repeat
        self.assertEqual([h["day"] for h in d.history()], ["2026-12-28"])

    def test_section_toggle_and_trigger(self):
        d = MorningDigest()
        out = d.build("2026-12-28", {"done": ["Shipped"]},
                      enabled=("done",))
        self.assertEqual(out["sections"], ("done",))
        self.assertNotIn("Blocked", out["text"])
        with self.assertRaises(ValueError):
            d.build("2026-12-28", {}, enabled=())
        self.assertTrue(is_good_morning("Good morning, Kevo"))
        self.assertFalse(is_good_morning("goodnight"))


class CallLogTests(unittest.TestCase):
    def test_energy_never_invented(self):
        log = CallLog()
        r = log.record("local-model", tokens=120, latency_ms=900)
        self.assertIn("not measurable", r["energy"])
        log.record("metered", tokens=10, latency_ms=100, energy_wh=0.5)
        s = log.summary()
        self.assertEqual(s["calls"], 2)
        self.assertEqual(s["tokens"], 130)
        self.assertEqual(s["energy_measured_calls"], 1)
        self.assertEqual(s["energy_wh_total"], 0.5)
        with self.assertRaises(ValueError):
            log.record("bad", tokens=-1, latency_ms=0)


class RemixTests(unittest.TestCase):
    def test_valid_remix_applies(self):
        cfg = validate_remix({"name": "Calm board", "renderer": "board",
                              "layout": "columns", "accent": "#2E7D5B",
                              "density": "compact", "hide_details": True})
        self.assertEqual(cfg["accent"], "#2e7d5b")
        self.assertTrue(cfg["hide_details"])
        self.assertIn("runs no code", cfg["receipt"])

    def test_code_and_unknowns_rejected(self):
        for bad in ({"renderer": "board", "script": "alert(1)"},
                    {"renderer": "https://example.com/view"},
                    {"renderer": "board", "accent": "red;evil"},
                    {"renderer": "board", "layout": "freeform"},
                    "not-a-dict"):
            with self.assertRaises(ValueError):
                validate_remix(bad)


if __name__ == "__main__":
    unittest.main()
