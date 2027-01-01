"""Live board: real dashboard data only, lazy, primary, no fake
figures. Static assertions + node-run pure helpers."""
import json
import pathlib
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATIC = ROOT / "anfroom" / "static"


class LiveBoardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = (STATIC / "live-board.js").read_text(encoding="utf-8")
        cls.css = (STATIC / "live-board.css").read_text(encoding="utf-8")
        cls.index = (STATIC / "index.html").read_text(encoding="utf-8")
        cls.app = (STATIC / "app.js").read_text(encoding="utf-8")
        cls.server = (ROOT / "anfroom" / "server.py").read_text(encoding="utf-8")
        cls.sw = (STATIC / "sw.js").read_text(encoding="utf-8")

    def test_wired_primary_lazy_not_precached(self):
        self.assertIn('id="live-board-h"', self.index)
        self.assertIn('id="live-board-app"', self.index)
        self.assertNotIn('<script src="/live-board.js" defer>', self.index)
        self.assertNotIn("live-board", self.sw)
        self.assertIn('js.src = "/live-board.js"', self.app)
        self.assertIn('css.href = "/live-board.css"', self.app)
        self.assertIn("globalThis.renderLiveBoard(d)", self.app)
        self.assertIn("globalThis.clearLiveBoard?.()", self.app)
        self.assertIn('"/live-board.js"', self.server)
        self.assertIn('"/live-board.css"', self.server)

    def test_real_data_only_no_fake_figures(self):
        for fake in ("revenue today", "riders on", "avg basket", "orders in flight"):
            self.assertNotIn(fake, self.js.lower())
        for real in ("d.counts", "d.activity", "d.presence",
                     "d.generated_at", "d.global_paused"):
            self.assertIn(real, self.js)
        self.assertNotIn("innerHTML", self.js)
        self.assertIn("Sign in to load the board.", self.js)

    def test_touch_and_keyboard(self):
        self.assertIn("min-height:48px", self.css)
        self.assertIn("min-width:640px", self.css)  # map scrolls, dots stay big
        self.assertIn("r: 27", self.js)  # 54-unit hit area at >=640px wide
        self.assertIn("ArrowRight", self.js)  # roving dot focus
        self.assertIn("data-focus-key", self.js)  # focus survives refresh
        self.assertIn("aria-pressed", self.js)

    def test_no_invented_numbers_or_stale_detail(self):
        self.assertNotIn("Math.random", self.js)
        self.assertIn("detailId", self.js)
        self.assertIn('p.role !== "owner"', self.js)
        self.assertIn("partnerState", self.js)
        self.assertIn("DOT_CAP", self.js)

    @unittest.skipUnless(shutil.which("node"), "node not available")
    def test_pure_helpers_in_node(self):
        script = """
globalThis.document = {getElementById: () => null,
  querySelector: () => null, head: {append() {}},
  createElement: () => ({})};
globalThis.el = () => ({});
""" + self.js + """
const b = globalThis.__liveBoard;
const now = 1000000;
const items = [{at: now}, {at: now - 3600}, {at: now - 13 * 3600}, {}];
console.log(JSON.stringify({
  buckets: b.hourBuckets(items, now),
  ages: [b.age(30), b.age(120), b.age(7200), b.age(90000)],
  hashStable: b.hash("task-1") === b.hash("task-1"),
  hashRange: b.hash("task-2") >= 0 && b.hash("task-2") < 1,
  states: b.STATES.map((s) => s[0]),
  partner: [b.partnerState({paused: true, online: true}),
            b.partnerState({stale: true}),
            b.partnerState({online: true}), b.partnerState({})]}));
"""
        out = subprocess.run(["node", "-e", script], capture_output=True,
                             text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertEqual(got["buckets"], [0] * 10 + [1, 1])
        self.assertEqual(got["ages"], ["30s", "2m", "2h", "1d"])
        self.assertTrue(got["hashStable"] and got["hashRange"])
        self.assertEqual(got["states"],
                         ["waiting", "working", "blocked", "done"])
        self.assertEqual(got["partner"],
                         ["paused", "stale", "online", "offline"])

    @unittest.skipUnless(shutil.which("node"), "node not available")
    def test_render_in_fake_dom(self):
        """Executable render: bar/district labels, partner
        denominator, single roving tab stop after arrow + refresh."""
        script = r"""
class N {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {};
    this.dataset = {}; this.style = {}; this.listeners = {};
    this.textContent = ""; this.className = ""; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k]; }
  append(...kids) { this.children.push(...kids); }
  replaceChildren(...kids) { this.children = [...kids]; }
  addEventListener(k, fn) { (this.listeners[k] ||= []).push(fn); }
  fire(k, e = {}) { (this.listeners[k] || []).forEach((f) => f(e)); }
  focus() { document.activeElement = this; }
  scrollIntoView() {}
  walk(out = []) { out.push(this);
    this.children.forEach((c) => { if (c instanceof N) c.walk(out); });
    return out; }
  querySelectorAll(sel) { return this.walk().filter((n) =>
    sel === 'circle[role="button"]'
      ? n.tag === "circle" && n.attrs.role === "button"
      : n.dataset.focusKey === sel.match(/"([^"]+)"/)[1]); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
const host = new N("div"), meta = new N("p");
globalThis.document = {activeElement: null,
  getElementById: (id) => id === "live-board-app" ? host
    : id === "live-board-meta" ? meta : null,
  querySelector: () => null, head: {append() {}},
  createElement: (t) => new N(t), createElementNS: (ns, t) => new N(t),
  createTextNode: (t) => ({textContent: t})};
globalThis.CSS = {escape: (s) => s};
globalThis.el = (tag, text, cls) => { const n = new N(tag);
  n.textContent = text || ""; n.className = cls || ""; return n; };
""" + self.js + r"""
const now = 1000000;
const d = {generated_at: now, global_paused: false,
  counts: {decisions: 1, needs_tasks: 0, done_today: 2,
    activity_waiting: 5, activity_working: 5, activity_blocked: 2,
    activity_done: 9},
  activity: [
    {id: "t1", kind: "task", title: "Alpha", state: "waiting",
     room: "ops", agent: "a", at: now - 60, age_seconds: 60},
    {id: "t2", kind: "task", title: "Beta", state: "working",
     room: "ops", agent: "b", at: now - 120, age_seconds: 120},
    {id: "t3", kind: "task", title: "Gamma", state: "done",
     room: "ops", agent: "a", at: now - 180, age_seconds: 180},
    {id: "a1", kind: "agent", title: "partner", state: "working",
     at: now, age_seconds: 0}],
  presence: [
    {name: "owner", role: "owner", online: true},
    {name: "paused-one", role: "builder", online: true, paused: true},
    {name: "gone", role: "builder", revoked: true, online: true}]};
globalThis.renderLiveBoard(d);
const all = host.walk();
const texts = all.map((n) => n.textContent).filter(Boolean);
const bar = all.find((n) => n.className === "lb-bar");
let dots = host.querySelectorAll('circle[role="button"]');
const stops1 = dots.filter((n) => n.attrs.tabindex === "0").length;
dots[0].focus();
dots[0].fire("keydown", {key: "ArrowRight", preventDefault() {}});
const stops2 = dots.filter((n) => n.attrs.tabindex === "0").length;
globalThis.renderLiveBoard(d);  // 15s refresh under focus
dots = host.querySelectorAll('circle[role="button"]');
const stops3 = dots.filter((n) => n.attrs.tabindex === "0").length;
console.log(JSON.stringify({
  barLabel: bar.attrs["aria-label"],
  districtDone: texts.includes("Done shown"),
  partnersKpi: texts.includes("0/1"),
  dots: dots.length, stops: [stops1, stops2, stops3],
  focusKept: document.activeElement?.dataset?.focusKey || null}));
"""
        out = subprocess.run(["node", "-e", script], capture_output=True,
                             text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = json.loads(out.stdout.strip().splitlines()[-1])
        # Bar uses dashboard totals with its own Done label;
        # district keeps Done shown for rows sent. No collision.
        self.assertEqual(got["barLabel"],
                         "Waiting 5, Working 5, Blocked 2, Done 9")
        self.assertTrue(got["districtDone"])
        self.assertTrue(got["partnersKpi"])  # owner+revoked excluded
        self.assertEqual(got["dots"], 3)  # agent row not dotted
        self.assertEqual(got["stops"], [1, 1, 1])
        self.assertEqual(got["focusKept"], "dot-t2")


if __name__ == "__main__":
    unittest.main()
