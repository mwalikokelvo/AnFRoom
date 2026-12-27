import unittest

from kevoroom.fleet import (Decision, Job, Machine, NodeRegistry,
                            access_matrix, fleet_summary, issue_approval,
                            render_board, route, route_all,
                            validate_approval)


def fleet():
    return [
        Machine("laptop", role="controller", os="macos", arch="arm64",
                apple_silicon=True, awake=False,
                capabilities=frozenset({"agent-thread", "ios-build"})),
        Machine("mini", os="macos", arch="arm64", apple_silicon=True,
                always_on=True,
                capabilities=frozenset({"agent-thread", "ios-build",
                                        "macos-vm", "overflow-compute"})),
        Machine("linux-box", always_on=True,
                capabilities=frozenset({"agent-thread", "ci", "windows-vm",
                                        "linux-vm", "overflow-compute"})),
        Machine("win-vm", kind="virtual", os="windows",
                capabilities=frozenset({"ci"})),
    ]


class FleetRouting(unittest.TestCase):
    def test_sleeping_controller_gets_zero_jobs(self):
        d = route(Job("t1", "agent-thread"), fleet())
        self.assertNotEqual(d.machine_id, "laptop")
        self.assertIn("asleep", d.rejected["laptop"])

    def test_ci_and_vms_go_to_linux_box(self):
        for kind in ("ci", "windows-vm", "linux-vm"):
            self.assertEqual(route(Job("j", kind), fleet()).machine_id,
                             "linux-box", kind)

    def test_apple_work_needs_apple_silicon_even_if_claimed(self):
        liar = Machine("linux-box", always_on=True,
                       capabilities=frozenset({"ios-build", "macos-vm"}))
        d = route(Job("j", "ios-build"), [liar])
        self.assertIsNone(d.machine_id)
        self.assertIn("Apple-silicon", d.rejected["linux-box"])
        self.assertEqual(route(Job("j", "ios-build"), fleet()).machine_id, "mini")

    def test_worker_reading_controller_needs_approval(self):
        d = route(Job("j", "ci", needs_controller_data=True), fleet())
        self.assertTrue(d.approval_required)
        self.assertFalse(route(Job("j", "ci"), fleet()).approval_required)

    def test_no_eligible_machine_queues_instead_of_misplacing(self):
        only_asleep = [Machine("laptop", role="controller", awake=False,
                               capabilities=frozenset({"ci"}))]
        d = route(Job("j", "ci"), only_asleep)
        self.assertIsNone(d.machine_id)
        self.assertIn("queued", d.reasons[0])
        self.assertIsNone(route(Job("j", "ci"), []).machine_id)

    def test_batch_balances_load_and_is_deterministic(self):
        jobs = [Job(f"j{i}", "overflow-compute") for i in range(4)]
        first = [d.machine_id for d in route_all(jobs, fleet())]
        again = [d.machine_id for d in route_all(jobs, fleet())]
        self.assertEqual(first, again)
        self.assertEqual(sorted(first), ["linux-box", "linux-box", "mini", "mini"])

    def test_access_is_asymmetric(self):
        m = access_matrix(fleet())
        self.assertEqual(m["laptop"]["linux-box"], "full")
        self.assertEqual(m["linux-box"]["laptop"], "read-only+approval")
        self.assertEqual(m["linux-box"]["mini"], "none")
        self.assertEqual(m["mini"]["mini"], "full")

    def test_summary_counts_real_virtual_and_asleep(self):
        s = fleet_summary(fleet())
        self.assertEqual((s["total"], s["real"], s["virtual"]), (4, 3, 1))
        self.assertEqual(s["asleep"], ["laptop"])

    def test_validation_rejects_unknowns(self):
        with self.assertRaises(ValueError):
            Machine("x", capabilities=frozenset({"teleport"}))
        with self.assertRaises(ValueError):
            Job("j", "teleport")
        with self.assertRaises(ValueError):
            Machine("x", role="boss")

    def test_board_renders_escaped_and_honest(self):
        machines = fleet() + [Machine("<script>", capabilities=frozenset({"ci"}))]
        board = render_board(machines, [route(Job("j", "ci"), fleet()),
                                        Decision("lost", None, reasons=["queued"])])
        self.assertIn("Fleet board", board)
        self.assertIn("asleep · 0 jobs", board)
        self.assertIn("queued — no eligible machine", board)
        self.assertNotIn("<script>", board)
        self.assertIn("&lt;script&gt;", board)


if __name__ == "__main__":
    unittest.main()


class FleetHardening(unittest.TestCase):
    """Independent-review holds: identity, malformed state, approvals."""

    def test_duplicate_and_blank_ids_rejected_everywhere(self):
        dup = [Machine("box", capabilities=frozenset({"ci"})),
               Machine("box", role="controller",
                       capabilities=frozenset({"ci"}))]
        for fn in (lambda: route(Job("j", "ci"), dup),
                   lambda: route_all([Job("j", "ci")], dup),
                   lambda: access_matrix(dup),
                   lambda: fleet_summary(dup),
                   lambda: render_board(dup, [])):
            with self.assertRaises(ValueError):
                fn()
        for bad in ("", "  ", None, 7):
            with self.assertRaises(ValueError):
                Machine(bad)
            with self.assertRaises(ValueError):
                Job(bad, "ci")

    def test_serialized_false_is_not_awake_or_approved(self):
        for kw in ({"awake": "false"}, {"always_on": "true"},
                   {"apple_silicon": 1}, {"load": True}, {"load": "0"}):
            with self.assertRaises(ValueError, msg=str(kw)):
                Machine("x", **kw)
        with self.assertRaises(ValueError):
            Job("j", "ci", needs_controller_data="false")
        with self.assertRaises(ValueError):
            NodeRegistry.from_dict({"nodes": [
                {"id": "a", "awake": "false", "address": "100.64.0.2"}]})

    def test_approval_receipt_is_target_bound_and_expiring(self):
        f = fleet()
        d = route(Job("j", "ci", needs_controller_data=True), f)
        r = issue_approval(d, f, now=1000, ttl_seconds=60, nonce="n1")
        ok, _ = validate_approval(r, job_id="j", worker_id=d.machine_id,
                                  controller_id="laptop", now=1030)
        self.assertTrue(ok)
        for kw in ({"job_id": "other"}, {"worker_id": "mini"},
                   {"controller_id": "mini"}, {"scope": "write"}):
            args = dict(job_id="j", worker_id=d.machine_id,
                        controller_id="laptop", now=1030)
            args.update(kw)
            self.assertFalse(validate_approval(r, **args)[0], kw)
        self.assertFalse(validate_approval(
            r, job_id="j", worker_id=d.machine_id,
            controller_id="laptop", now=2000)[0], "expired refused")
        plain = route(Job("j", "ci"), f)
        with self.assertRaises(ValueError):
            issue_approval(plain, f, now=1000)


class NodeRegistryTests(unittest.TestCase):
    def registry(self):
        reg = NodeRegistry()
        for m in fleet():
            reg.register(m, now=1000)
        return reg

    def test_stable_private_addresses_and_collisions(self):
        reg = self.registry()
        addrs = [reg.get(i).address for i in reg.ids()]
        self.assertEqual(len(set(addrs)), 4)
        self.assertTrue(all(a.startswith("100.64.") for a in addrs))
        with self.assertRaises(ValueError):
            reg.register(Machine("extra"), address=addrs[0])
        with self.assertRaises(ValueError):
            reg.register(Machine("extra"), address="192.168.1.5")
        with self.assertRaises(ValueError):
            reg.register(Machine("mini"))
        reg.unregister("win-vm")
        self.assertNotIn("win-vm", reg.ids())

    def test_health_gates_routing(self):
        reg = self.registry()
        self.assertEqual(reg.health("mini", 1010), "online")
        self.assertEqual(reg.health("mini", 1200), "stale")
        self.assertEqual(reg.health("mini", 5000), "offline")
        reg.register(Machine("new", capabilities=frozenset({"ci"})))
        self.assertEqual(reg.health("new", 1010), "unknown")
        # Only linux-box heartbeats recently: CI lands there; when it
        # goes stale too, the job queues instead of misplacing.
        reg.heartbeat("linux-box", 2000)
        live = reg.machines(2010)
        self.assertEqual(route(Job("j", "ci"), live).machine_id, "linux-box")
        stale = reg.machines(2200)
        self.assertIsNone(route(Job("j", "ci"), stale).machine_id)
        with self.assertRaises(ValueError):
            reg.heartbeat("ghost", 1)

    def test_idle_nodes_and_persistence_round_trip(self):
        import os, tempfile
        reg = self.registry()
        self.assertEqual(sorted(reg.idle_nodes(1010)),
                         ["linux-box", "mini"])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "fleet.json")
            reg.save(path)
            back = NodeRegistry.load(path)
        self.assertEqual(back.ids(), reg.ids())
        self.assertEqual(back.get("mini").address, reg.get("mini").address)
        self.assertEqual(back.health("mini", 1010), "online")
        with self.assertRaises(ValueError):
            NodeRegistry.from_dict({"nodes": [
                {"id": "a", "address": "100.64.0.2"},
                {"id": "b", "address": "100.64.0.2"}]})
        with self.assertRaises(ValueError):
            Machine("x", capabilities=frozenset({"subscription-pool"}))
