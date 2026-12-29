"""Correction -> check: deliberate violations fail naming rule +
replacement; removing them passes. Fixtures are synthetic trees;
the checker under test is tools/correction_to_check.py."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_checker(root, added=()):
    return subprocess.run(
        [sys.executable, str(ROOT / "tools/correction_to_check.py"),
         "--root", str(root), "--added", *added],
        capture_output=True, text=True)


class CorrectionToCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "tools").mkdir()
        (self.tmp / "kevoroom").mkdir()
        shutil.copy(ROOT / "tools/c2c_bans.json",
                    self.tmp / "tools/c2c_bans.json")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, rel, text):
        path = self.tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_bans_carry_replacement_and_source(self):
        bans = json.loads((ROOT / "tools/c2c_bans.json")
                          .read_text(encoding="utf-8"))["bans"]
        self.assertGreaterEqual(len(bans), 3)
        for ban in bans:
            for key in ("id", "why", "replacement", "source"):
                self.assertTrue(ban[key], f"{ban['id']} missing {key}")

    def test_old_behaviour_fails_new_behaviour_passes(self):
        # Old: explaining-away comment + hand-flipped verified +
        # plaintext payload (the corrections behind C2C-001..003).
        self.write("kevoroom/bad.py",
                   "# workaround: skip the check for now\n"
                   "lead.verified = True\n"
                   "payload = {'plaintext': body}\n")
        bad = run_checker(self.tmp)
        self.assertEqual(bad.returncode, 1, bad.stdout)
        for rule in ("C2C-001", "C2C-002", "C2C-003"):
            self.assertIn(rule, bad.stdout)
        self.assertIn("use instead:", bad.stdout)
        # New: root-cause fix, receipt-backed verified, envelope.
        self.write("kevoroom/bad.py",
                   "# Why: receipt proves the address check ran.\n"
                   "lead.verified = receipt.ok\n"
                   "payload = {'ciphertext': envelope}\n")
        good = run_checker(self.tmp)
        self.assertEqual(good.returncode, 0, good.stdout)

    def test_escape_needs_reason(self):
        self.write("kevoroom/demo.py",
                   "lead.verified = True  # c2c-allow: C2C-003\n")
        self.assertEqual(run_checker(self.tmp).returncode, 1)
        self.write("kevoroom/demo.py",
                   "lead.verified = True  # c2c-allow: C2C-003 "
                   "synthetic demo, example.test only, no send path\n")
        self.assertEqual(run_checker(self.tmp).returncode, 0)

    def test_unreachable_new_module_fails_until_wired(self):
        self.write("kevoroom/orphan_slice.py", "VALUE = 1\n")
        bad = run_checker(self.tmp, added=["kevoroom/orphan_slice.py"])
        self.assertEqual(bad.returncode, 1, bad.stdout)
        self.assertIn("C2C-004", bad.stdout)
        self.write("kevoroom/app.py",
                   "from . import orphan_slice\n")
        good = run_checker(self.tmp, added=["kevoroom/orphan_slice.py"])
        self.assertEqual(good.returncode, 0, good.stdout)

    def test_repo_itself_passes(self):
        result = run_checker(ROOT)
        self.assertEqual(result.returncode, 0, result.stdout)


if __name__ == "__main__":
    unittest.main()
