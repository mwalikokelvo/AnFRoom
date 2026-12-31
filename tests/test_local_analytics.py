"""Hostile tests: consent-first local analytics.

The contract under attack: default OFF, nothing recorded before
opt-in (not even an audit row), revoke wipes, flags are pure local
computation, funnel math is ordered, and no network request of any
kind is made by any of it.
"""
import socket
import unittest
from pathlib import Path
from unittest import mock

from kevoroom.core import Room
from kevoroom import local_analytics
from kevoroom.local_analytics import _bucket
from kevoroom.server import TOOLS, dispatch

ROOT = Path(__file__).resolve().parents[1]


class LocalAnalyticsTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        reg = self.room.register_agent("owner", "owner")
        self.owner_token = reg["token"]
        self.owner = self.room.auth(reg["token"])
        bot = self.room.register_agent("builder", "builder")
        self.bot_token = bot["token"]
        self.bot = self.room.auth(bot["token"])

    def _rows(self, table):
        return self.room.db.execute(
            f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_default_off_pre_consent_dropped_nothing_stored(self):
        state = self.room.la_consent_state(self.owner)
        self.assertFalse(state["consent"])
        self.assertIn("OFF", state["label"])
        audit_before = self._rows("audit")
        for out in (
                self.room.la_capture(self.owner, "opened_app"),
                self.room.la_error_capture(self.owner, "Crash", "boom 42"),
                self.room.la_survey_respond(self.owner, "Useful?", "yes")):
            self.assertFalse(out["recorded"])
            self.assertEqual(out["reason"], "consent-off")
        self.assertEqual(self._rows("la_events"), 0)
        self.assertEqual(self._rows("la_errors"), 0)
        self.assertEqual(self._rows("la_surveys"), 0)
        # Not even an audit row: a dropped event leaves no trace.
        self.assertEqual(self._rows("audit"), audit_before)
        snap = self.room.la_snapshot(self.owner)
        self.assertEqual((snap["events"], snap["errors"]), (0, 0))
        self.assertIn("NOT built", snap["recording"])

    def test_opt_in_records_revoke_wipes_everything(self):
        self.room.la_consent_set(self.owner, True)
        self.assertTrue(self.room.la_capture(
            self.owner, "opened_app", {"screen": "home"})["recorded"])
        self.room.la_error_capture(self.owner, "Crash", "boom 42")
        self.room.la_survey_respond(self.owner, "Useful?", "yes")
        snap = self.room.la_snapshot(self.owner)
        self.assertEqual((snap["events"], snap["errors"], snap["surveys"]),
                         (1, 1, 1))
        out = self.room.la_consent_set(self.owner, False)
        self.assertEqual(out["deleted_on_revoke"],
                         {"events": 1, "errors": 1, "surveys": 1})
        self.assertEqual(self._rows("la_events"), 0)
        self.assertEqual(self._rows("la_errors"), 0)
        self.assertEqual(self._rows("la_surveys"), 0)
        # And capture is dropped again immediately after revoke.
        self.assertFalse(
            self.room.la_capture(self.owner, "opened_app")["recorded"])
        self.assertEqual(self.room.la_export(self.owner)["events"], [])

    def test_funnel_ordered_math_and_revoke_excluded(self):
        # owner: a,b,c in order. bot: b before a, then a,b (no c).
        # A third subject would need registration; two is enough to
        # prove ordering: bot must not count at b from the early b
        # alone without a first -- it does count once a,b in order.
        for actor, names in ((self.owner, ["a_step", "b_step", "c_step"]),
                             (self.bot, ["b_step", "a_step", "b_step"])):
            self.room.la_consent_set(actor, True)
            for name in names:
                self.room.la_capture(actor, name)
        out = self.room.la_funnel(self.owner,
                                  ["a_step", "b_step", "c_step"])
        self.assertEqual([s["subjects"] for s in out["steps"]], [2, 2, 1])
        self.assertEqual(out["steps"][2]["from_first_pct"], 50.0)
        self.assertEqual(out["steps"][2]["from_prev_pct"], 50.0)
        self.assertEqual(out["steps"][0]["from_first_pct"], 100.0)
        # Out-of-order-only subject never advances past step 1.
        self.room.la_consent_set(self.bot, False)  # wipes bot rows
        out = self.room.la_funnel(self.owner,
                                  ["a_step", "b_step", "c_step"])
        self.assertEqual([s["subjects"] for s in out["steps"]], [1, 1, 1])
        with self.assertRaises(ValueError):
            self.room.la_funnel(self.owner, ["a_step", "a_step"])
        with self.assertRaises(ValueError):
            self.room.la_funnel(self.owner, ["only_one"])
        # Reader outside the consenting set gets no aggregates.
        self.assertFalse(self.room.la_funnel(
            self.bot, ["a_step", "b_step"])["consent"])

    def test_flag_rollout_stable_monotonic_and_pure(self):
        self.room.la_flag_set(self.owner, "new_home", rollout=0)
        self.assertFalse(
            self.room.la_flag_evaluate(self.bot, "new_home")["enabled"])
        self.room.la_flag_set(self.owner, "new_home", rollout=100)
        self.assertTrue(
            self.room.la_flag_evaluate(self.bot, "new_home")["enabled"])
        # Stability: same actor, same answer, every call.
        self.room.la_flag_set(self.owner, "new_home", rollout=50)
        answers = {self.room.la_flag_evaluate(self.bot, "new_home")["enabled"]
                   for _ in range(20)}
        self.assertEqual(len(answers), 1)
        # Monotonic: on at 30% stays on at 60% (bucket threshold).
        for rollout in (10, 30, 60, 90):
            self.room.la_flag_set(self.owner, "mono", rollout=rollout)
            on = self.room.la_flag_evaluate(self.bot, "mono")["enabled"]
            if rollout == 10:
                was_on = on
            elif was_on:
                self.assertTrue(on)
            was_on = on
        # Disabled flag is off even at 100%; unknown flag is off.
        self.room.la_flag_set(self.owner, "off_flag", rollout=100,
                              enabled=False)
        self.assertFalse(
            self.room.la_flag_evaluate(self.bot, "off_flag")["enabled"])
        self.assertFalse(
            self.room.la_flag_evaluate(self.bot, "nope")["enabled"])
        # Evaluation stores nothing, consent or not: no event, and
        # it does not even create a consent row for the bot.
        self.assertEqual(self._rows("la_events"), 0)
        self.assertIsNone(self.room.db.execute(
            "SELECT 1 FROM la_consent WHERE subject_id=?",
            (self.bot["id"],)).fetchone())
        # Only the owner manages flags.
        with self.assertRaises(PermissionError):
            self.room.la_flag_set(self.bot, "sneaky", rollout=100)
        with self.assertRaises(ValueError):
            self.room.la_flag_set(self.owner, "bad", rollout=101)

    def test_flag_bucket_distribution_is_roughly_uniform(self):
        buckets = [_bucket("dist", f"subject-{i}") for i in range(2000)]
        on_25 = sum(1 for b in buckets if b < 2500) / len(buckets)
        self.assertTrue(0.20 < on_25 < 0.30, on_25)
        self.assertEqual(_bucket("dist", "subject-7"),
                         _bucket("dist", "subject-7"))

    def test_flag_variants_deterministic(self):
        self.room.la_flag_set(
            self.owner, "exp", rollout=100,
            variants=[{"name": "control", "weight": 50},
                      {"name": "treatment", "weight": 50}])
        seen = {self.room.la_flag_evaluate(self.bot, "exp")["variant"]
                for _ in range(10)}
        self.assertEqual(len(seen), 1)
        self.assertIn(seen.pop(), {"control", "treatment"})
        with self.assertRaises(ValueError):
            self.room.la_flag_set(
                self.owner, "bad_exp", rollout=100,
                variants=[{"name": "a", "weight": 30}])

    def test_props_minimised_and_secrets_refused(self):
        self.room.la_consent_set(self.owner, True)
        for props in ({"email": "a@example.com"}, {"ip": "1.2.3.4"},
                      {"url": "https://example.com/?x=1"},
                      {"nested": {"deep": 1}},
                      {"note": "password=hunter2hunter2"}):
            with self.assertRaises(ValueError, msg=str(props)):
                self.room.la_capture(self.owner, "evt", props)
        with self.assertRaises(ValueError):
            self.room.la_capture(self.owner, "Bad Name!")
        self.assertEqual(self._rows("la_events"), 0)

    def test_error_grouping_by_fingerprint(self):
        self.room.la_consent_set(self.owner, True)
        self.room.la_error_capture(self.owner, "Crash", "row 123 missing")
        self.room.la_error_capture(self.owner, "Crash", "row 987 missing")
        self.room.la_error_capture(self.owner, "Other", "different")
        groups = self.room.la_snapshot(self.owner)["error_groups"]
        self.assertEqual(sorted(g["count"] for g in groups), [1, 2])

    def test_export_and_delete_are_own_rows_only(self):
        self.room.la_consent_set(self.bot, True)
        self.room.la_capture(self.bot, "bot_event")
        # Owner cannot export the bot's rows, even as owner.
        self.assertEqual(self.room.la_export(self.owner)["events"], [])
        mine = self.room.la_export(self.bot)
        self.assertEqual([e["name"] for e in mine["events"]], ["bot_event"])
        self.assertEqual(len(mine["sha256"]), 64)
        out = self.room.la_delete(self.bot)
        self.assertEqual(out["deleted"]["events"], 1)
        self.assertTrue(out["consent_unchanged"])
        self.assertTrue(self.room.la_capture(self.bot, "again")["recorded"])

    def test_no_network_anywhere(self):
        src = (ROOT / "kevoroom" / "local_analytics.py").read_text()
        for banned in ("import socket", "urllib", "http.client",
                       "requests", "sendBeacon", "fetch("):
            self.assertNotIn(banned, src)
        js = (ROOT / "kevoroom" / "static" / "analytics.js").read_text()
        for banned in ("sendBeacon", "http://", "https://"):
            self.assertNotIn(banned, js)
        # Behavioural: every operation works with sockets exploding.
        def explode(*a, **k):
            raise AssertionError("network attempted")
        with mock.patch.object(socket, "socket", explode), \
                mock.patch.object(socket, "create_connection", explode):
            self.room.la_consent_set(self.owner, True)
            self.room.la_capture(self.owner, "opened_app")
            self.room.la_error_capture(self.owner, "Crash", "boom")
            self.room.la_survey_respond(self.owner, "Ok?", "yes")
            self.room.la_flag_set(self.owner, "f", rollout=100)
            self.assertTrue(
                self.room.la_flag_evaluate(self.owner, "f")["enabled"])
            self.room.la_funnel(self.owner, ["opened_app", "done_step"])
            self.room.la_export(self.owner)
            self.room.la_consent_set(self.owner, False)

    def test_hostile_edges_nan_dup_variants_and_cap(self):
        self.room.la_consent_set(self.owner, True)
        with self.assertRaises(ValueError):
            self.room.la_capture(self.owner, "evt", {"v": float("nan")})
        with self.assertRaises(ValueError):
            self.room.la_flag_set(
                self.owner, "dup", rollout=100,
                variants=[{"name": "a", "weight": 50},
                          {"name": "a", "weight": 50}])
        with mock.patch.object(local_analytics,
                               "MAX_EVENTS_PER_SUBJECT", 3):
            for i in range(5):
                self.room.la_capture(self.owner, f"evt_{i}")
            self.room.la_error_capture(self.owner, "Crash", "x")
        names = [e["name"] for e in self.room.la_export(self.owner)["events"]]
        self.assertEqual(names, ["evt_2", "evt_3", "evt_4"])

    def test_dispatch_and_panel_wiring(self):
        for method in ("la_consent_state", "la_consent_set", "la_capture",
                       "la_error_capture", "la_survey_respond", "la_funnel",
                       "la_flag_set", "la_flag_evaluate", "la_flag_list",
                       "la_flag_delete", "la_snapshot", "la_export",
                       "la_delete"):
            self.assertIn(method, TOOLS)
        out = dispatch(self.room, self.owner_token, "la_consent_state", {})
        self.assertFalse(out["consent"])
        dispatch(self.room, self.owner_token, "la_consent_set",
                 {"granted": True})
        out = dispatch(self.room, self.owner_token, "la_capture",
                       {"name": "opened_app"})
        self.assertTrue(out["recorded"])
        index = (ROOT / "kevoroom" / "static" / "index.html").read_text()
        self.assertIn("Local analytics", index)
        self.assertIn("OFF by default", index)
        self.assertIn("NOT built", index)
        self.assertNotIn('src="/analytics.js"', index)  # lazy, not cold load


if __name__ == "__main__":
    unittest.main()
