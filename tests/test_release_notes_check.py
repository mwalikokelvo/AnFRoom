"""Correction -> check: a wall of release notes fails naming the
replacement; the short download-first form passes."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKER = ROOT / "tools/release_notes_check.py"

GOOD = """# AnFRoom 0.0.0

## Download

**Android:** `app.apk` — install over the old copy; do not uninstall.

## What's new

- One plain change.

Full details: [FULL-CHANGELOG-v0.0.0.md](https://example.invalid/x)

## Limits

Device install-over and E2EE on phone are UNVERIFIED.

— AnF
"""


def run(text):
    with tempfile.NamedTemporaryFile(
            "w", suffix=".md", delete=False, encoding="utf-8") as fh:
        fh.write(text)
        path = fh.name
    return subprocess.run([sys.executable, str(CHECKER), path],
                          capture_output=True, text=True)


class ReleaseNotesCheckTest(unittest.TestCase):
    def test_short_download_first_passes(self):
        result = run(GOOD)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_shipped_v022_notes_pass(self):
        result = subprocess.run(
            [sys.executable, str(CHECKER),
             str(ROOT / "docs/release-notes/v0.2.2.md")],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_wall_over_2500_fails_naming_replacement(self):
        result = run(GOOD + "\n" + "detail " * 400)
        self.assertEqual(result.returncode, 1)
        self.assertIn("FULL-CHANGELOG", result.stdout)

    def test_jargon_fails_naming_replacement(self):
        result = run(GOOD.replace("One plain change.",
                                  "Verifier smoke test passed."))
        self.assertEqual(result.returncode, 1)
        self.assertIn("basic start-up check", result.stdout)

    def test_too_many_bullets_fails(self):
        result = run(GOOD.replace("- One plain change.",
                                  "\n".join("- change" for _ in range(9))))
        self.assertEqual(result.returncode, 1)
        self.assertIn("bullets", result.stdout)

    def test_whats_new_before_download_fails(self):
        swapped = GOOD.replace("## Download", "## What's new", 1).replace(
            "## What's new\n\n- One", "## Download\n\n- One", 1)
        result = run(swapped)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Download section must come first", result.stdout)


if __name__ == "__main__":
    unittest.main()
