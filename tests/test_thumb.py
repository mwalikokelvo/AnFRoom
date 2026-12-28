"""Thumb-test gate: 48px target, 44px labelled floor, never 24px.

Static half (tools/thumb_check.py) runs here; the runtime DOM half is
tools/thumb_audit.mjs (headless Chromium, desktop + mobile, toolbox
and dialogs revealed). Device thumb proof stays UNVERIFIED.
"""
import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "thumb_check", ROOT / "tools" / "thumb_check.py")
thumb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(thumb)

FLOOR = ('button,.button-link,a[href],input,select,textarea,summary,'
         '[role="button"]{min-height:3rem}'
         'label:has(>input[type="checkbox"]),.segmented label,'
         '.intake-drop{min-height:3rem}'
         'button,.button-link,[role="button"],a[href]'
         '{min-width:3rem}')


class RepoGate(unittest.TestCase):
    def test_shipped_css_and_js_pass(self):
        failures, reported = thumb.audit()
        self.assertEqual(failures, [])
        # Small glyphs are reported with reasons, never silently skipped.
        self.assertTrue(reported)
        self.assertTrue(all("label" in r for r in reported))

    def test_motion_floor_is_48_not_44(self):
        css = (ROOT / "kevoroom/static/motion.css").read_text(
            encoding="utf-8")
        self.assertNotIn("44px", css)
        self.assertIn("min-height:48px", css)


class SeededFailures(unittest.TestCase):
    """The gate must actually bite: seeded small targets fail."""

    def test_24px_icon_button_fails(self):
        failures, _ = thumb.audit_css(
            {"seed.css": FLOOR + "button.icon{min-height:24px;width:24px}"})
        self.assertTrue(any("24px" in f and "floor" in f
                            for f in failures), failures)

    def test_44px_without_reason_fails_as_floor_not_target(self):
        failures, _ = thumb.audit_css(
            {"seed.css": FLOOR + ".view-chip{min-height:44px}"})
        self.assertTrue(any("44-47" in f for f in failures), failures)

    def test_unitless_zero_and_max_cap_fail(self):
        failures, _ = thumb.audit_css(
            {"seed.css": FLOOR + ".seat{min-height:0}"
                                 "button{max-height:30px}"})
        self.assertEqual(len(failures), 2, failures)

    def test_missing_floor_coverage_fails(self):
        failures, _ = thumb.audit_css({"seed.css": "button{min-height:3rem}"})
        self.assertTrue(any("no longer covers" in f for f in failures))

    def test_checkbox_glyph_allowlisted_with_reason(self):
        failures, reported = thumb.audit_css(
            {"seed.css": FLOOR +
             'input[type="checkbox"]{width:1.5rem;height:1.5rem}'})
        self.assertEqual(failures, [])
        self.assertTrue(any("label is the hit area" in r
                            for r in reported), reported)

    def test_class_only_small_button_fails(self):
        failures, _ = thumb.audit_css(
            {"seed.css": FLOOR + ".icon-btn{height:24px;cursor:pointer}"})
        self.assertTrue(failures, failures)

    def test_js_inline_shrink_fails(self):
        failures = thumb.audit_js(
            {"seed.js": 'b.style.minHeight = "24px";'})
        self.assertEqual(len(failures), 1, failures)


if __name__ == "__main__":
    unittest.main()
