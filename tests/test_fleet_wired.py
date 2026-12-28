"""Fleet routing wired into the room dispatch (owner-only).

The routing core existed but no room tool reached it; these tests prove
the core journey through dispatch: declare fleet + jobs, get placements
with reasons, sleeping controller gets zero, Apple work gated, flagged
controller reads, board HTML escaped, guests refused, junk refused.
"""
import unittest

from kevoroom.core import Room
from kevoroom.server import TOOLS, dispatch

FLEET = {
    "machines": [
        {"id": "laptop", "role": "controller", "os": "macos", "arch": "arm64",
         "apple_silicon": True, "awake": False,
         "capabilities": ["agent-thread", "ios-build"]},
        {"id": "mini", "os": "macos", "arch": "arm64", "apple_silicon": True,
         "always_on": True,
         "capabilities": ["agent-thread", "ios-build", "macos-vm",
                          "overflow-compute"]},
        {"id": "linux-box", "always_on": True,
         "capabilities": ["agent-thread", "ci", "windows-vm", "linux-vm",
                          "overflow-compute"]},
        {"id": "win-vm", "kind": "virtual", "os": "windows",
         "capabilities": ["ci"]},
    ],
    "jobs": [
        {"id": "thread-1", "kind": "agent-thread"},
        {"id": "ci-1", "kind": "ci", "needs_controller_data": True},
        {"id": "ios-1", "kind": "ios-build"},
        {"id": "macvm-1", "kind": "macos-vm"},
    ],
}


class FleetWired(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner = self.room.register_agent("Owner", "owner")

    def route(self, args=FLEET, token=None):
        return dispatch(self.room, token or self.owner["token"],
                        "fleet_route", args)

    def test_tools_registered(self):
        self.assertIn("fleet_route", TOOLS)
        self.assertIn("fleet_board", TOOLS)

    def test_core_journey_placements(self):
        out = self.route()
        by_job = {d["job_id"]: d for d in out["decisions"]}
        self.assertNotEqual(by_job["thread-1"]["machine_id"], "laptop")
        self.assertIn("asleep", by_job["thread-1"]["rejected"]["laptop"])
        self.assertEqual(by_job["ci-1"]["machine_id"], "linux-box")
        self.assertTrue(by_job["ci-1"]["approval_required"])
        self.assertEqual(by_job["ios-1"]["machine_id"], "mini")
        self.assertEqual(by_job["macvm-1"]["machine_id"], "mini")
        self.assertEqual(out["queued"], 0)
        self.assertEqual(out["summary"]["total"], 4)
        self.assertEqual(out["summary"]["virtual"], 1)
        self.assertEqual(out["access"]["linux-box"]["laptop"],
                         "read-only+approval")
        self.assertEqual(out["access"]["linux-box"]["mini"], "none")
        self.assertIn("mini", out["idle_workers"])
        self.assertIn("placement only", out["note"])

    def test_no_apple_silicon_queues_never_misplaces(self):
        args = {"machines": [{"id": "linux-box", "always_on": True,
                              "capabilities": ["ios-build", "ci"]}],
                "jobs": [{"id": "ios-1", "kind": "ios-build"}]}
        out = self.route(args)
        self.assertIsNone(out["decisions"][0]["machine_id"])
        self.assertEqual(out["queued"], 1)

    def test_guest_refused(self):
        guest = self.room.register_agent("guest", "agent")
        for method in ("fleet_route", "fleet_board"):
            with self.assertRaises(PermissionError):
                dispatch(self.room, guest["token"], method, FLEET)

    def test_junk_refused(self):
        bad = [
            {},
            {"machines": []},
            {"machines": [{"id": "a", "shell": "rm -rf /"}]},
            {"machines": [{"id": "a", "awake": "false"}]},
            {"machines": [{"id": "a"}, {"id": "a"}]},
            {"machines": [{"id": "a", "capabilities": ["ci"]}],
             "jobs": [{"id": "j", "kind": "ci"}, {"id": "j", "kind": "ci"}]},
            {"machines": [{"id": "a"}], "jobs": [{"id": "j", "kind": "nope"}]},
            {"machines": [{"id": "a", "address": "8.8.8.8"}]},
            {"machines": [{"id": "a", "role": "controller"},
                          {"id": "b", "role": "controller"}]},
            {"machines": [{"id": "a", "address": "100.64.0.2"},
                          {"id": "b", "address": "100.64.0.2"}]},
        ]
        for args in bad:
            with self.assertRaises(ValueError, msg=str(args)):
                self.route(args)

    def test_board_html_escaped(self):
        args = {"machines": [{"id": "<script>x</script>", "always_on": True,
                              "capabilities": ["ci"]}],
                "jobs": [{"id": "ci-1", "kind": "ci"}]}
        out = dispatch(self.room, self.owner["token"], "fleet_board", args)
        self.assertIn("Fleet board", out["html"])
        self.assertNotIn("<script>x</script>", out["html"])
        self.assertIn("&lt;script&gt;", out["html"])


if __name__ == "__main__":
    unittest.main()


class FleetHoldRegressions(unittest.TestCase):
    """Typed machine fields and controller-data authority: junk that
    used to route (then crash the board) is refused up front."""

    def setUp(self):
        self.room = Room(":memory:")
        self.owner = self.room.register_agent("Owner", "owner")

    def route(self, machines, jobs, tool="fleet_route"):
        return dispatch(self.room, self.owner["token"], tool,
                        {"machines": machines, "jobs": jobs})

    def test_typed_os_arch_address_refused_route_and_board(self):
        job = [{"id": "j1", "kind": "ci"}]
        for machine in (
                {"id": "w", "os": [], "capabilities": ["ci"]},
                {"id": "w", "arch": 64, "capabilities": ["ci"]},
                {"id": "w", "address": 1681915905,
                 "capabilities": ["ci"]},
                {"id": "w", "os": "plan9", "capabilities": ["ci"]},
                {"id": "w", "arch": "riscv", "capabilities": ["ci"]}):
            for tool in ("fleet_route", "fleet_board"):
                with self.assertRaises(ValueError, msg=(machine, tool)):
                    self.route([machine], job, tool)

    def test_apple_hardware_consistency(self):
        job = [{"id": "j1", "kind": "ios-build"}]
        for machine in (
                {"id": "w", "os": "linux", "arch": "x86_64",
                 "apple_silicon": True, "capabilities": ["ios-build"]},
                {"id": "w", "os": "macos", "arch": "x86_64",
                 "apple_silicon": True, "capabilities": ["ios-build"]},
                ):
            with self.assertRaises(ValueError, msg=machine):
                self.route([machine], job)
        # Declaring the capability without the hardware routes nowhere.
        out = self.route(
            [{"id": "w", "os": "macos", "arch": "arm64",
              "capabilities": ["ios-build"]}], job)
        self.assertIsNone(out["decisions"][0]["machine_id"])
        out = self.route(
            [{"id": "mini", "os": "macos", "arch": "arm64",
              "apple_silicon": True, "capabilities": ["ios-build"]}],
            job)
        self.assertEqual(out["decisions"][0]["machine_id"], "mini")

    def test_controller_data_without_controller_queues(self):
        out = self.route(
            [{"id": "linux-box", "always_on": True,
              "capabilities": ["ci"]}],
            [{"id": "ci-1", "kind": "ci",
              "needs_controller_data": True}])
        decision = out["decisions"][0]
        self.assertIsNone(decision["machine_id"])
        self.assertFalse(decision["approval_required"])
        self.assertIn("no controller", decision["reasons"][0])
        self.assertEqual(out["queued"], 1)
