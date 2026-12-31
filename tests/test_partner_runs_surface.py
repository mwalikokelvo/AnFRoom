"""Partner-runs surface: house identity + functioning honesty.

Regression pins from the anti-slop audit (cream ground 60-69% of
pixels, off house identity) and hostile review: primary buttons
rendered as secondary, the one-per-line script field was a
single-line input, Complete/Fail/Pause acted on an unnamed mission,
and a double tap could double-dispatch.
"""
import re
import unittest
from pathlib import Path

from kevoroom.design_gate import contrast

STATIC = Path(__file__).resolve().parent.parent / "kevoroom" / "static"
CSS = (STATIC / "styles.css").read_text()
JS = (STATIC / "partner-runs.js").read_text()
HTML = (STATIC / "index.html").read_text()
_panel_start = CSS.index("/* Partner runs:")
# Panel block only: later form-UX CSS (parchment save bar) is not
# partner-runs ground and must not pollute this guard.
PANEL = CSS[_panel_start:CSS.index("/* Mobile form UX", _panel_start)]


class T(unittest.TestCase):
    def test_panel_class_on_section(self):
        self.assertIn('class="work-panel pr-panel"', HTML)

    def test_ground_is_deep_green_not_cream(self):
        grounds = re.findall(r"background:([^;]+);", PANEL)
        self.assertTrue(grounds)
        joined = " ".join(grounds)
        self.assertIn("#082e22", joined)  # deep green ground
        for cream in ("#f7f1e3", "#fffdf7", "#efe6d0", "var(--cream)",
                      "var(--paper)"):
            self.assertNotIn(cream, joined,
                             f"cream ground {cream} back on partner runs")

    def test_text_contrast_on_ground(self):
        for fg, bg in [("#ffffff", "#082e22"), ("#dbe5dc", "#082e22"),
                       ("#f1d681", "#082e22"), ("#241a02", "#d9b64a"),
                       ("#c9d8cc", "#06231b"), ("#ffffff", "#06231b")]:
            self.assertGreaterEqual(contrast(fg, bg), 4.5, (fg, bg))
            self.assertIn(bg, PANEL)

    def test_touch_targets_and_contrast_mode(self):
        self.assertIn("button,.button-link,input,select,textarea{min-height:3rem}", CSS)
        self.assertIn("body.contrast .pr-panel button.primary", PANEL)

    def test_primary_buttons_are_primary(self):
        self.assertNotIn('cls || "secondary"', JS)
        for label in ("Dispatch mission", "Approve this edit",
                      "Start session"):
            self.assertIn(f'button("{label}", "primary")', JS)
        self.assertIn(".pr-panel button.primary", PANEL)
        self.assertIn(".pr-panel button.secondary", PANEL)

    def test_script_field_is_multiline(self):
        self.assertIn('multiline ? "textarea" : "input"', JS)
        self.assertRegex(JS, r'(?s)pr-session-script".*?true\)')

    def test_selected_mission_is_named_on_screen(self):
        self.assertIn('"pr-selected"', JS)
        # updated on dispatch, list, session view and clear
        self.assertGreaterEqual(JS.count("showSelected()"), 4)

    def test_double_tap_cannot_double_dispatch(self):
        self.assertIn("if (busy) return;", JS)
        self.assertIn("b.disabled = v", JS)
        self.assertIn("set(true)", JS)
        self.assertIn("set(false)", JS)


if __name__ == "__main__":
    unittest.main()
