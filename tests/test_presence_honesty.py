import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from presence_honesty import presence

NOW = 1_700_000_000


class PresenceTests(unittest.TestCase):
    def test_recent_heartbeat_online(self):
        self.assertEqual(presence(NOW - 30, NOW)["state"], "online")

    def test_stale_labelled_stale(self):
        result = presence(NOW - 300, NOW)
        self.assertEqual(result["state"], "stale")
        self.assertIn("stale", result["label"])

    def test_old_is_offline_not_online(self):
        self.assertEqual(presence(NOW - 3600, NOW)["state"], "offline")

    def test_no_heartbeat_unknown(self):
        self.assertEqual(presence(None, NOW)["state"], "unknown")

    def test_future_heartbeat_unknown(self):
        self.assertEqual(presence(NOW + 600, NOW)["state"], "unknown")

    def test_non_finite_unknown(self):
        self.assertEqual(presence(float("inf"), NOW)["state"], "unknown")
        self.assertEqual(presence(float("nan"), NOW)["state"], "unknown")


    def test_invalid_now_unknown_not_crash(self):
        self.assertEqual(presence(NOW, None)["state"], "unknown")
        self.assertEqual(presence(NOW, "soon")["state"], "unknown")

    def test_bool_is_not_an_epoch(self):
        self.assertEqual(presence(True, True)["state"], "unknown")
        self.assertEqual(presence(NOW, True)["state"], "unknown")


if __name__ == "__main__":
    unittest.main()
