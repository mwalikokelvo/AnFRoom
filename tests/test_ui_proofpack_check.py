"""UI proof-pack checker: every rule proven by a failing fixture,
not just a passing one (correction -> check)."""
import importlib.util
import json
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "ui_proofpack_check", ROOT / "tools" / "ui_proofpack_check.py")
CHECK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECK)

GOOD_CSS = """
:root{--radius:1rem;--radius-gap:.35rem;
  --radius-s:calc(var(--radius) - var(--radius-gap))}
button,input,select,textarea{min-height:3rem;border-radius:var(--radius-s)}
button.ghost{min-height:3rem;min-width:3rem}
input[type=checkbox]{width:1.5rem;min-height:1.5rem}
"""
GOOD_JS = """
// gesture-alternative: tap the drop zone or press Enter to pick files
drop.addEventListener("drop", onDrop);
"""


def make_root(css=GOOD_CSS, js=GOOD_JS, manifest=None):
    tmp = tempfile.TemporaryDirectory()
    root = pathlib.Path(tmp.name)
    static = root / "anfroom" / "static"
    static.mkdir(parents=True)
    (static / "styles.css").write_text(css, encoding="utf-8")
    (static / "app.js").write_text(js, encoding="utf-8")
    if manifest is not None:
        pack = root / "docs" / "proof-pack"
        pack.mkdir(parents=True)
        if manifest != "EMPTY":
            (pack / "shell.json").write_text(
                json.dumps(manifest), encoding="utf-8")
    return tmp, root


GOOD_MANIFEST = {
    "surface": "shell", "maker": "slice author",
    "checker": "tools/ui_proofpack_check.py in CI",
    "targets": [{"name": "primary button", "width": 48, "height": 48}],
    "gestures": [{"name": "file drop",
                  "alternative": "tap drop zone / Enter picker"}],
}


class UiProofpackCheck(unittest.TestCase):
    def run_check(self, **kw):
        tmp, root = make_root(**kw)
        self.addCleanup(tmp.cleanup)
        return CHECK.check(root)

    def test_good_tree_passes_with_counts(self):
        problems, counts = self.run_check(manifest=GOOD_MANIFEST)
        self.assertEqual(problems, [])
        self.assertEqual(counts["gesture_handlers"], 1)
        self.assertEqual(counts["radius_pairs"], 1)
        self.assertEqual(counts["manifests"], 1)
        self.assertGreaterEqual(counts["tap_target_decls"], 3)

    def test_gesture_without_alternative_fails(self):
        problems, _ = self.run_check(
            js='el.addEventListener("touchstart", onSwipe);\n')
        self.assertTrue(any(p.startswith("UIP-001") for p in problems),
                        problems)

    def test_bare_marker_fails(self):
        problems, _ = self.run_check(
            js='// gesture-alternative: yes\n'
               'el.addEventListener("contextmenu", onLongPress);\n')
        self.assertTrue(any(p.startswith("UIP-001") for p in problems),
                        problems)

    def test_equal_radii_fail(self):
        problems, _ = self.run_check(css=GOOD_CSS.replace(
            "--radius-s:calc(var(--radius) - var(--radius-gap))",
            "--radius-s:1rem"))
        self.assertTrue(any(p.startswith("UIP-002") for p in problems),
                        problems)

    def test_wrong_radius_gap_math_fails(self):
        # Literal inner that ignores the declared gap: 1rem - .1rem
        # must be .9rem, not the copied .65rem.
        css = GOOD_CSS.replace("--radius-gap:.35rem",
                               "--radius-gap:.1rem").replace(
            "--radius-s:calc(var(--radius) - var(--radius-gap))",
            "--radius-s:.65rem")
        problems, _ = self.run_check(css=css)
        self.assertTrue(any(p.startswith("UIP-002") for p in problems),
                        problems)

    def test_small_tap_target_fails(self):
        problems, _ = self.run_check(
            css=GOOD_CSS + "\nbutton.tiny{min-height:2rem}\n")
        self.assertTrue(any(p.startswith("UIP-003") for p in problems),
                        problems)

    def test_no_base_target_rule_fails_vacuous(self):
        problems, _ = self.run_check(css=":root{--radius:1rem;"
                                         "--radius-s:.65rem}\n")
        self.assertTrue(any(p.startswith("UIP-003") for p in problems),
                        problems)

    def test_manifest_maker_equals_checker_fails(self):
        bad = dict(GOOD_MANIFEST, checker=GOOD_MANIFEST["maker"])
        problems, _ = self.run_check(manifest=bad)
        self.assertTrue(any(p.startswith("UIP-004") for p in problems),
                        problems)

    def test_manifest_small_target_and_no_alternative_fail(self):
        bad = dict(GOOD_MANIFEST,
                   targets=[{"name": "chip", "width": 32, "height": 48}],
                   gestures=[{"name": "swipe", "alternative": ""}])
        problems, _ = self.run_check(manifest=bad)
        self.assertGreaterEqual(
            sum(p.startswith("UIP-004") for p in problems), 2, problems)

    def test_manifest_without_targets_fails(self):
        bad = dict(GOOD_MANIFEST, targets=[])
        problems, _ = self.run_check(manifest=bad)
        self.assertTrue(any(p.startswith("UIP-004") for p in problems),
                        problems)

    def test_important_small_tap_target_fails(self):
        # !important is priority, not size: 20px!important must
        # not slip past UIP-003 unparsed.
        problems, _ = self.run_check(
            css=GOOD_CSS + "\nbutton.tiny{min-height:20px!important}\n",
            manifest=GOOD_MANIFEST)
        self.assertTrue(any(p.startswith("UIP-003") for p in problems),
                        problems)

    def test_important_large_tap_target_passes(self):
        problems, _ = self.run_check(
            css=GOOD_CSS + "\nbutton.big{min-height:3rem !important}\n",
            manifest=GOOD_MANIFEST)
        self.assertEqual(problems, [])

    def test_checkbox_exemption_does_not_cover_selector_list(self):
        # The checkbox exempts only itself, never the button
        # sharing its rule.
        problems, _ = self.run_check(
            css=GOOD_CSS +
            "\nbutton.tiny,input[type=checkbox]{min-height:20px}\n",
            manifest=GOOD_MANIFEST)
        self.assertTrue(any(p.startswith("UIP-003") for p in problems),
                        problems)

    def test_checkbox_radio_only_list_still_exempt(self):
        problems, _ = self.run_check(
            css=GOOD_CSS +
            "\ninput[type=checkbox],input[type=radio]"
            "{min-height:20px}\n",
            manifest=GOOD_MANIFEST)
        self.assertEqual(problems, [])

    def test_multiline_gesture_without_alternative_fails(self):
        # Ordinary formatting must not drop the handler count
        # to zero.
        for js in ('el.addEventListener(\n  "touchstart", onTap);\n',
                   'el.addEventListener\n  ("touchstart", onTap);\n'):
            problems, counts = self.run_check(
                js=js, manifest=GOOD_MANIFEST)
            self.assertEqual(counts["gesture_handlers"], 1, js)
            self.assertTrue(
                any(p.startswith("UIP-001") for p in problems),
                (js, problems))

    def test_multiline_gesture_with_marker_passes(self):
        problems, counts = self.run_check(
            js='// gesture-alternative: tap the drop zone or '
               'press Enter to pick files\n'
               'drop.addEventListener(\n  "drop", onDrop);\n',
            manifest=GOOD_MANIFEST)
        self.assertEqual(problems, [])
        self.assertEqual(counts["gesture_handlers"], 1)

    def test_commented_radius_token_is_not_live(self):
        # A commented token must neither false-fail the real
        # value nor hide a real violation.
        problems, _ = self.run_check(
            css=GOOD_CSS + "\n/* --radius-s:1rem; */\n",
            manifest=GOOD_MANIFEST)
        self.assertEqual(problems, [])
        bad = GOOD_CSS.replace(
            "--radius-s:calc(var(--radius) - var(--radius-gap))",
            "--radius-s:1rem") + "\n/* --radius-s:.65rem; */\n"
        problems, _ = self.run_check(css=bad, manifest=GOOD_MANIFEST)
        self.assertTrue(any(p.startswith("UIP-002") for p in problems),
                        problems)

    def test_missing_proof_pack_fails(self):
        problems, counts = self.run_check()
        self.assertEqual(counts["manifests"], 0)
        self.assertTrue(any(p.startswith("UIP-004") for p in problems),
                        problems)

    def test_empty_proof_pack_fails(self):
        problems, counts = self.run_check(manifest="EMPTY")
        self.assertEqual(counts["manifests"], 0)
        self.assertTrue(any(p.startswith("UIP-004") for p in problems),
                        problems)

    def test_renamed_radius_tokens_fail_vacuous(self):
        problems, counts = self.run_check(
            css="button{min-height:3rem}\n", manifest=GOOD_MANIFEST)
        self.assertEqual(counts["radius_pairs"], 0)
        self.assertTrue(any(p.startswith("UIP-002") for p in problems),
                        problems)

    def test_real_repo_passes(self):
        problems, counts = CHECK.check(ROOT)
        self.assertEqual(problems, [])
        self.assertGreaterEqual(counts["manifests"], 1)
        self.assertGreaterEqual(counts["radius_pairs"], 1)


if __name__ == "__main__":
    unittest.main()
