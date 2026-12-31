"""Fleet Board slice: thread routing modes, project match, access gate,
manual last-seen honesty, and the wired panel.

Adopted pattern (original implementation): threads routed to any
machine/project, work on always-on workers, Linux box for VM/CI, Apple
silicon for macOS/iOS, full vs read-only access with approval. No
private-network app is installed or retried here; last-seen is manual
entry, labelled as such, never a live heartbeat.
"""
import pathlib
import unittest

from kevoroom.core import Room
from kevoroom.fleet import Job, Machine, manual_health, route
from kevoroom.server import STATIC_FILES, dispatch

STATIC = pathlib.Path(__file__).resolve().parents[1] / "kevoroom" / "static"
NOW = 1_000_000.0


def fleet():
    return [
        Machine("laptop", role="controller", os="windows", awake=False,
                capabilities=frozenset({"agent-thread"}),
                projects=frozenset({"KevoRoom"})),
        Machine("linux-box", always_on=True, load=3,
                capabilities=frozenset({"agent-thread", "ci", "linux-vm",
                                        "windows-vm"}),
                projects=frozenset({"KevoRoom"})),
        Machine("mini", os="macos", arch="arm64", apple_silicon=True,
                always_on=True,
                capabilities=frozenset({"agent-thread", "ios-build",
                                        "macos-vm"}),
                projects=frozenset({"KevoRoom", "AnFBooks"})),
    ]


class ThreadRouting(unittest.TestCase):
    def test_normal_prefers_always_on_worker_and_project_match(self):
        d = route(Job("t", "agent-thread", project="AnFBooks"), fleet())
        self.assertEqual(d.machine_id, "mini")  # only AnFBooks checkout
        self.assertIn("checkout", " ".join(d.reasons))
        self.assertIn("does not declare a AnFBooks checkout",
                      d.rejected["linux-box"])

    def test_prefer_wins_when_eligible_even_if_busier(self):
        d = route(Job("t", "agent-thread", project="KevoRoom",
                      routing_mode="prefer",
                      preferred_machine="linux-box"), fleet())
        self.assertEqual(d.machine_id, "linux-box")
        self.assertIn("preferred machine", " ".join(d.reasons))

    def test_prefer_falls_back_honestly_when_preferred_asleep(self):
        d = route(Job("t", "agent-thread", routing_mode="prefer",
                      preferred_machine="laptop"), fleet())
        self.assertIn(d.machine_id, {"linux-box", "mini"})
        self.assertIn("fell back", " ".join(d.reasons))

    def test_manual_pin_honoured_and_never_falls_back(self):
        d = route(Job("t", "ci", routing_mode="manual",
                      pinned_machine="linux-box"), fleet())
        self.assertEqual(d.machine_id, "linux-box")
        d = route(Job("t", "ci", routing_mode="manual",
                      pinned_machine="mini"), fleet())
        self.assertIsNone(d.machine_id)
        self.assertIn("no fallback in manual mode", " ".join(d.reasons))
        d = route(Job("t", "ci", routing_mode="manual",
                      pinned_machine="ghost"), fleet())
        self.assertIsNone(d.machine_id)
        self.assertIn("not in the fleet", " ".join(d.reasons))

    def test_mode_and_access_validation(self):
        for kw in ({"routing_mode": "manual"},
                   {"routing_mode": "prefer"},
                   {"routing_mode": "normal", "pinned_machine": "mini"},
                   {"routing_mode": "sideways"},
                   {"access": "root"}):
            with self.assertRaises(ValueError, msg=str(kw)):
                Job("t", "ci", **kw)

    def test_full_access_waits_for_approval_read_only_does_not(self):
        full = route(Job("t", "ci", access="full"), fleet())
        self.assertTrue(full.approval_required)
        self.assertIn("full access", " ".join(full.reasons))
        ro = route(Job("t", "ci", access="read-only"), fleet())
        self.assertFalse(ro.approval_required)
        # Read-only that must read the controller still gates.
        gated = route(Job("t", "ci", needs_controller_data=True), fleet())
        self.assertTrue(gated.approval_required)

    def test_apple_work_still_needs_apple_silicon_in_manual(self):
        d = route(Job("t", "ios-build", routing_mode="manual",
                      pinned_machine="linux-box"), fleet())
        self.assertIsNone(d.machine_id)
        self.assertIn("Apple-silicon", d.rejected["linux-box"])


class ManualLastSeen(unittest.TestCase):
    def test_health_bands_and_future_is_unknown(self):
        self.assertEqual(manual_health(NOW - 60, NOW), "online")
        self.assertEqual(manual_health(NOW - 1800, NOW), "stale")
        self.assertEqual(manual_health(NOW - 7200, NOW), "offline")
        self.assertEqual(manual_health(NOW + 60, NOW), "unknown")
        self.assertEqual(manual_health("soon", NOW), "unknown")


class FleetBoardWired(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner = self.room.register_agent("Owner", "owner")

    def args(self, last_seen):
        return {"now": NOW, "machines": [
            {"id": "linux-box", "always_on": True,
             "capabilities": ["agent-thread", "ci"],
             "projects": ["KevoRoom"], "last_seen": last_seen},
            {"id": "mini", "os": "macos", "arch": "arm64",
             "apple_silicon": True, "always_on": True,
             "capabilities": ["agent-thread", "ios-build"],
             "projects": ["KevoRoom"], "last_seen": NOW - 30}],
            "jobs": [{"id": "thread-1", "kind": "agent-thread",
                      "project": "KevoRoom", "routing_mode": "prefer",
                      "preferred_machine": "linux-box",
                      "access": "full"}]}

    def test_stale_manual_entry_gets_zero_jobs_and_is_labelled(self):
        out = dispatch(self.room, self.owner["token"], "fleet_route",
                       self.args(NOW - 1800))
        d = out["decisions"][0]
        self.assertEqual(d["machine_id"], "mini")  # honest fallback
        self.assertEqual(d["status"], "awaiting-approval")  # full access
        self.assertIn("manual last-seen is stale",
                      d["rejected"]["linux-box"])
        self.assertEqual(out["health"]["linux-box"]["state"], "stale")
        self.assertIn("not a live heartbeat",
                      out["health"]["linux-box"]["source"])

    def test_fresh_manual_entry_routes_to_preferred(self):
        out = dispatch(self.room, self.owner["token"], "fleet_route",
                       self.args(NOW - 60))
        self.assertEqual(out["decisions"][0]["machine_id"], "linux-box")

    def test_last_seen_without_now_refused(self):
        args = self.args(NOW)
        del args["now"]
        with self.assertRaises(ValueError):
            dispatch(self.room, self.owner["token"], "fleet_route", args)

    def test_board_labels_manual_entry(self):
        out = dispatch(self.room, self.owner["token"], "fleet_board",
                       self.args(NOW - 1800))
        self.assertIn("manual entry — not a live heartbeat", out["html"])
        self.assertIn("prefer", out["html"])
        self.assertIn("full access", out["html"])

    def test_panel_wired_and_honest(self):
        self.assertIn("/fleet-board.js", STATIC_FILES)
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="fleet-h"', html)
        self.assertIn('id="fleet-app"', html)
        self.assertIn("manual entry — not a live heartbeat", html)
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn('"fleet-h"', app)
        self.assertIn('lazy("fleet-board.js","fleet-app"', app)
        js = (STATIC / "fleet-board.js").read_text(encoding="utf-8")
        self.assertIn('api("fleet_route"', js)
        self.assertIn("not a live heartbeat", js)
        self.assertNotIn("innerHTML", js)


if __name__ == "__main__":
    unittest.main()
