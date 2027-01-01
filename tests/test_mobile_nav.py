"""Mobile bottom tab bar + fast-scroll top-actions hide.

The bar is the existing rail (same five groups, same uiShell mapping
in app.js) restyled fixed at the bottom under 820px; no desk moves.
Hiding needs a fast downward scroll past the top; restoring needs a
longer scroll up, near-top, focus, or scroll stop (hysteresis).
No animation is added, so reduced-motion is safe by construction.
Device/screenshot proof stays UNVERIFIED until seen on a phone.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

STATIC = pathlib.Path(__file__).resolve().parents[1] / "anfroom" / "static"


class MobileNavTests(unittest.TestCase):
    def test_rail_groups_unchanged_and_wired(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        rail = html[html.index('<nav class="rail"'):html.index("</nav>", html.index('<nav class="rail"'))]
        self.assertEqual(
            re.findall(r'data-group="([^"]+)"', rail),
            ["overview", "work", "partners", "code", "more"])
        self.assertIn('<script src="/mobile-nav.js" defer>', html)
        sw = (STATIC / "sw.js").read_text(encoding="utf-8")
        self.assertIn('"/mobile-nav.js"', sw)
        self.assertIn("anfroom-shell-v21", sw)
        server = (STATIC.parent / "server.py").read_text(encoding="utf-8")
        self.assertIn('"/mobile-nav.js": ("mobile-nav.js"', server)

    def test_bottom_bar_css_and_desktop_rail_kept(self):
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        # Desktop: sticky top rail untouched.
        self.assertIn(".rail{position:sticky;top:5.2rem", css)
        block = css[css.index("Mobile bottom tab bar"):]
        for needle in ("@media (max-width:820px)",
                       'body[data-nav="bar"] .rail{position:fixed',
                       "grid-template-columns:repeat(5,minmax(0,1fr))",
                       "env(safe-area-inset-bottom)",
                       "min-height:3.5rem",
                       'body[data-nav="bar"] #pill{bottom:calc(env(safe-area-inset-bottom) + 5.4rem)}',
                       'body[data-nav="bar"] .form-actions{bottom:calc(env(safe-area-inset-bottom) + 15.4rem)}',
                       "body.top-actions-hidden .top-actions:not(:focus-within){display:none}"):
            self.assertIn(needle, block)
        # Thumb floor, computed: 5 columns, 8px gaps. At 320px the
        # <=820px insets (8+8 sides, 4.8+4.8 padding, 32 gaps) leave
        # (320-57.6)/5 = 52.5px per tab; at 280px the <=340px guard
        # drops side insets/padding, leaving (280-32)/5 = 49.6px.
        self.assertGreaterEqual((320 - 57.6) / 5, 48)
        self.assertIn("@media (max-width:340px)", block)
        self.assertIn('body[data-nav="bar"] .rail{left:0;right:0;padding-inline:0}', block)
        self.assertGreaterEqual((280 - 32) / 5, 48)
        self.assertIn("overflow-wrap:anywhere", block)
        # Reduced motion: nothing animates in this block, and the
        # global reduced-motion rule still stands.
        self.assertNotIn("transition", block)
        self.assertNotIn("animation", block)
        self.assertIn("@media (prefers-reduced-motion:reduce)", css)


    def test_styles_braces_balanced_and_hero_rule_intact(self):
        # Dead-declaration offsets must never eat a selector: an
        # orphan declaration block unbalances the sheet and drops
        # the rule it belonged to.
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        self.assertEqual(css.count("{"), css.count("}"))
        self.assertIn(".hero{border-color:rgba(184,134,11,.5)", css)

    def test_non_bar_drawer_not_tab_grid_and_rail_sub_hidden_in_bar(self):
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        block = css[css.index("Mobile bottom tab bar"):]
        # Every tab-grid rule is Bar-scoped (explicit bar or no
        # data-nav yet); no bare .rail grid rule a drawer inherits.
        self.assertNotIn("\n  .rail{position:fixed", block)
        self.assertNotIn("\n  .rail button{", block)
        self.assertIn('body:not([data-nav]) .rail,body[data-nav="bar"] .rail{', block)
        # rail-sub is not a sixth tab cell in Bar mode.
        self.assertIn('body:not([data-nav]) .rail-sub,body[data-nav="bar"] .rail-sub{display:none}', block)
        self.assertIn("#nav-toggle,.rail-sub{display:none}", css)
        # nav.css drawer rules stay the non-Bar authority.
        navcss = (STATIC / "nav.css").read_text(encoding="utf-8")
        self.assertIn(':where(body[data-nav]:not([data-nav="bar"])) .rail{', navcss)

    def test_scroll_hide_hysteresis_behaviour(self):
        source = (STATIC / "mobile-nav.js").read_text(encoding="utf-8")
        for needle in ('matchMedia("(max-width: 820px)")', "passive: true",
                       "top-actions-hidden", "focusin"):
            self.assertIn(needle, source)
        if not shutil.which("node"):
            self.skipTest("Node unavailable; source guards checked, "
                          "behaviour UNVERIFIED")
        script = "const source=" + json.dumps(source) + ";\n" + r"""
const a = require('node:assert/strict');
let now = 1000; Date.now = () => now;
const classes = new Set();
let scroll, focusin, timerFn;
const bar = { contains: e => e === 'inside',
              addEventListener: (t, f) => { focusin = f; } };
global.document = { querySelector: () => bar, activeElement: null,
  body: { classList: { add: c => classes.add(c),
                       remove: c => classes.delete(c) } } };
const mq = { matches: true, addEventListener: () => {} };
global.window = { scrollY: 0, matchMedia: () => mq,
  addEventListener: (t, f, o) => { scroll = f; a.equal(o.passive, true); } };
global.setTimeout = f => { timerFn = f; return 1; };
global.clearTimeout = () => {};
eval(source);
const hidden = () => classes.has('top-actions-hidden');
const go = (y, dt) => { now += dt; window.scrollY = y; scroll(); };
// Slow downward scroll never hides.
go(300, 1000); go(340, 100); a.equal(hidden(), false);
// Fast downward scroll past the top hides.
go(340, 200); go(430, 50); a.equal(hidden(), true);
// Hysteresis: a small scroll up does not restore...
go(400, 50); a.equal(hidden(), true);
// ...a longer deliberate scroll up does.
go(350, 50); a.equal(hidden(), false);
// Fast again hides; scrolling stopping restores.
go(350, 200); go(460, 50); a.equal(hidden(), true);
timerFn(); a.equal(hidden(), false);
// Focus inside the actions blocks hiding.
document.activeElement = 'inside';
go(460, 200); go(580, 50); a.equal(hidden(), false);
document.activeElement = null;
// Desktop width never hides.
mq.matches = false;
go(580, 200); go(700, 50); a.equal(hidden(), false);
// Near the top always restores; shallow fast scroll never hides.
mq.matches = true;
go(700, 200); go(820, 50); a.equal(hidden(), true);
go(100, 50); a.equal(hidden(), false);
go(0, 200); go(150, 50); a.equal(hidden(), false);
// Continuous 16ms events: restore must stick against jitter down.
go(0, 200);
for (const y of [80, 160, 240, 320]) go(y, 16);
a.equal(hidden(), true);
for (const y of [400, 370, 340, 320]) go(y, 16);
a.equal(hidden(), false); // longer up restored
go(325, 16); a.equal(hidden(), false); // +5px jitter: no re-hide
go(330, 16); a.equal(hidden(), false);
console.log('mobile-nav hysteresis ok');
"""
        result = subprocess.run(["node", "-e", script],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("hysteresis ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
