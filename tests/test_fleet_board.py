"""Fleet Board slice: thread routing modes, project match, access gate,
manual last-seen honesty, and the wired panel.

Adopted pattern (original implementation): threads routed to any
machine/project, work on always-on workers, Linux box for VM/CI, Apple
silicon for macOS/iOS, full vs read-only access with approval. No
private-network app is installed or retried here; last-seen is manual
entry, labelled as such, never a live heartbeat.
"""
import json
import pathlib
import shutil
import subprocess
import unittest

from kevoroom.core import Room
from kevoroom.fleet import (Job, Machine, NodeRegistry, fleet_summary,
                            manual_health, render_board, route)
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

    def test_panel_wired(self):
        self.assertIn("/fleet-board.js", STATIC_FILES)
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="fleet-h"', html)
        self.assertIn('id="fleet-app"', html)
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn('"fleet-h"', app)
        self.assertIn('lazy("fleet-board.js","fleet-app"', app)
        js = (STATIC / "fleet-board.js").read_text(encoding="utf-8")
        self.assertIn('api("fleet_route"', js)
        self.assertNotIn("innerHTML", js)


class FleetBoardRendered(unittest.TestCase):
    """Functioning proof: execute fleet-board.js against a DOM stub
    and assert what a person actually sees/gets — rendered heartbeat
    label, empty-start registry, sample only on tap, manual last-seen
    persisted as an absolute timestamp across route + reopen, and
    init retry after a failed lazy load. Each assert fails on the
    pre-fix panel (example fleet preloaded, minutes-ago refreshed
    per route, firstChild guard blocking retry)."""

    def test_rendered_panel_behaviour(self):
        if not shutil.which("node"):
            self.skipTest("Node unavailable")
        source = (STATIC / "fleet-board.js").read_text(encoding="utf-8")
        script = "const source=" + json.dumps(source) + ";\n" + r"""
const a = require('node:assert/strict');
class Node {
  constructor(tag, text, cls) {
    this.tag = tag; this.children = []; this._text = text || "";
    this.className = cls || ""; this.attrs = {}; this.listeners = {};
    this.value = ""; this.hidden = false; this.checked = false;
  }
  get firstChild() { return this.children[0] || null; }
  append(...ns) { this.children.push(...ns); }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener(k, f) { this.listeners[k] = f; }
  set textContent(v) { this._text = v; if (v === "") this.children = []; }
  get textContent() {
    return this._text + this.children.map((c) => c.textContent).join("");
  }
  querySelector(sel) {
    const id = sel.slice(1);
    for (const c of this.children) {
      if (c.id === id) return c;
      const r = c.querySelector(sel); if (r) return r;
    }
    return null;
  }
  countId(id) {
    return this.children.reduce(
      (n, c) => n + (c.id === id ? 1 : 0) + c.countId(id), 0);
  }
  button(text) {
    for (const c of this.children) {
      if (c.tag === "button" && c.textContent.startsWith(text)) return c;
      const r = c.button(text); if (r) return r;
    }
    return null;
  }
}
const el = (tag, text, cls) => new Node(tag, text, cls);
let clock = 1000000000;  // ms; now = 1,000,000 s
const FakeDate = {now: () => clock};
const payloads = [];
const api = async (name, args) => {
  a.equal(name, "fleet_route");
  payloads.push(JSON.parse(JSON.stringify(args)));
  return {decisions: [{job_id: "thread-1", machine_id: "box",
    status: "placed", routing_mode: "normal", access: "read-only",
    project: "", reasons: ["ok"], rejected: {}}],
    health: {box: {state: "online",
      source: "manual entry — not a live heartbeat"}}, note: "note"};
};
function store() {
  const m = new Map();
  return {getItem: (k) => (m.has(k) ? m.get(k) : null),
          setItem: (k, v) => m.set(k, v), _m: m};
}
function run(host, ls) {
  new Function("$", "el", "localStorage", "api", "Date", source)(
    () => host, el, ls, api, FakeDate);
}
(async () => {
  // Fresh install: registry empty, rendered label honest, sample
  // machines appear only after the explicit sample tap.
  let host = new Node("div"); let ls = store();
  run(host, ls);
  let registry = host.querySelector("#fleet-registry");
  a.ok(registry, "panel rendered");
  a.equal(registry.value, "[]", "registry starts empty");
  a.ok(host.textContent.includes(
    "manual entry — not a live heartbeat"), "rendered heartbeat label");
  a.ok(!registry.value.includes("linux-box"), "no example fleet");
  await host.button("Route thread").listeners.click();
  a.ok(host.textContent.includes("registry is empty"),
    "empty route explains itself, no fake placement");
  a.equal(payloads.length, 0, "empty registry never routed");
  host.button("Load sample").listeners.click();
  a.ok(registry.value.includes("linux-box"), "sample on explicit tap");
  a.equal(ls._m.size, 0, "sample not saved until route");

  // Add a machine by hand: minutes-ago becomes one absolute
  // last_seen, persisted; routing again 2h later and reopening
  // must send the same timestamp (age 7200s, not refreshed to 0).
  host = new Node("div"); ls = store();
  run(host, ls);
  registry = host.querySelector("#fleet-registry");
  registry.value = JSON.stringify([{id: "box", always_on: true,
    capabilities: ["agent-thread"], projects: [],
    last_seen_minutes_ago: 0}]);
  await host.button("Route thread").listeners.click();
  a.equal(payloads.at(-1).machines[0].last_seen, 1000000);
  a.equal(payloads.at(-1).machines[0].last_seen_minutes_ago, undefined);
  a.ok(registry.value.includes('"last_seen": 1000000'),
    "absolute timestamp written back");
  a.ok(!registry.value.includes("last_seen_minutes_ago"));
  a.equal(ls.getItem("kevoroom-fleet-registry"), registry.value);
  clock += 2 * 3600 * 1000;
  await host.button("Route thread").listeners.click();
  a.equal(payloads.at(-1).machines[0].last_seen, 1000000,
    "second route does not refresh last-seen");
  a.equal(payloads.at(-1).now - payloads.at(-1).machines[0].last_seen,
    7200, "entry aged honestly to offline");
  const host2 = new Node("div");
  run(host2, ls);  // reopen / navigate back with saved registry
  const registry2 = host2.querySelector("#fleet-registry");
  a.ok(registry2.value.includes('"last_seen": 1000000'),
    "reopen preserves absolute last-seen");
  await host2.button("Route thread").listeners.click();
  a.equal(payloads.at(-1).machines[0].last_seen, 1000000);

  // Failed lazy load leaves a "could not load" text node; the retry
  // download must still initialize, exactly once.
  host = new Node("div"); ls = store();
  host.append(new Node("#text",
    "Fleet Board could not load (offline?). Reopen this group to retry."));
  run(host, ls);
  a.ok(host.querySelector("#fleet-registry"),
    "init succeeds after failed lazy load");
  a.ok(!host.textContent.includes("could not load"), "error cleared");
  run(host, ls);
  a.equal(host.countId("fleet-registry"), 1, "no duplicate panel");
  console.log("rendered-proof OK last_seen=" +
    payloads.map((p) => p.machines[0].last_seen).join(","));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        result = subprocess.run(["node", "-e", script],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("rendered-proof OK", result.stdout)
        # The aged absolute entry is offline => zero jobs (bands).
        self.assertEqual(manual_health(NOW, NOW + 7200), "offline")


class BalanceOftenOfflinePower(unittest.TestCase):
    """Deep-mine slice: per-machine balance weight, often-offline
    last-resort, declared-watts power estimate. Each test fails on
    the pre-slice fleet (no such fields/semantics)."""

    def box(self, mid, **kw):
        kw.setdefault("always_on", True)
        kw.setdefault("capabilities", frozenset({"agent-thread"}))
        return Machine(mid, **kw)

    def test_manual_only_never_auto_picked_but_pin_honours_it(self):
        machines = [self.box("a", balance="manual-only"), self.box("b")]
        d = route(Job("t", "agent-thread"), machines)
        self.assertEqual(d.machine_id, "b")
        self.assertIn("manual-only", d.rejected["a"])
        d = route(Job("t", "agent-thread", routing_mode="manual",
                      pinned_machine="a"), machines)
        self.assertEqual(d.machine_id, "a")
        only = route(Job("t", "agent-thread"), machines[:1])
        self.assertIsNone(only.machine_id)  # queues, never auto-picks

    def test_less_often_takes_overflow_prefer_wins_ties(self):
        busy = [self.box("a", load=3), self.box("b", balance="less-often")]
        self.assertEqual(route(Job("t", "agent-thread"), busy).machine_id,
                         "b")  # effective 3 vs 2
        tied = [self.box("a"), self.box("b", balance="prefer")]
        d = route(Job("t", "agent-thread"), tied)
        self.assertEqual(d.machine_id, "b")
        self.assertIn("balance weight: prefer", " ".join(d.reasons))

    def test_often_offline_is_last_resort_with_reason(self):
        machines = [self.box("lap", often_offline=True), self.box("box")]
        d = route(Job("t", "agent-thread"), machines)
        self.assertEqual(d.machine_id, "box")
        self.assertIn("often offline", d.rejected["lap"])
        alone = route(Job("t", "agent-thread"), machines[:1])
        self.assertEqual(alone.machine_id, "lap")
        self.assertIn("nothing steadier", " ".join(alone.reasons))

    def test_power_estimate_declared_only_partial_labelled(self):
        machines = [self.box("a", watts=100), self.box("b"),
                    self.box("lap", always_on=False, watts=65)]
        power = fleet_summary(machines)["power"]
        self.assertEqual(power["declared_watts"], 100.0)
        self.assertEqual(power["est_kwh_month"], 73.0)
        self.assertEqual(power["unknown_always_on"], ["b"])
        self.assertTrue(power["partial"])
        none = fleet_summary([self.box("b")])["power"]
        self.assertIsNone(none["est_kwh_month"])  # unknown, not invented
        html = render_board(machines, [])
        self.assertIn("73.0 kWh/month", html)
        self.assertIn("partial", html)

    def test_balance_and_watts_validation_and_registry_round_trip(self):
        for kw in ({"balance": "sometimes"}, {"watts": -1},
                   {"watts": "100"}, {"watts": True},
                   {"often_offline": "yes"}):
            with self.assertRaises(ValueError, msg=str(kw)):
                self.box("a", **kw)
        reg = NodeRegistry()
        reg.register(self.box("a", balance="less-often",
                              often_offline=True, watts=42), now=NOW)
        back = NodeRegistry.from_dict(reg.to_dict()).get("a")
        self.assertEqual((back.balance, back.often_offline, back.watts),
                         ("less-often", True, 42.0))


if __name__ == "__main__":
    unittest.main()
