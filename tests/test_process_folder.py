#!/usr/bin/env python3
"""Tests for process_folder.py — run: python3 -m unittest tools.test_process_folder
or python3 tools/test_process_folder.py from the spine root."""
import hashlib, json, sys, tempfile, unittest, zipfile
from pathlib import Path

from kevoroom import process_folder as pf


class ProcessFolder(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name) / "weekly-review"
        pf.init(self.root, "Weekly review")

    def tearDown(self):
        self.td.cleanup()

    def test_init_never_overwrites(self):
        with self.assertRaises(SystemExit):
            pf.init(self.root, "Again")


    def test_fresh_init_lints_clean_with_todo_warning(self):
        errors, warnings, stats = pf.lint(self.root)
        self.assertEqual(errors, [])
        self.assertTrue(any("TODO" in w for w in warnings))
        self.assertGreaterEqual(stats["files"], 8)

    def test_missing_section_and_broken_link_are_errors(self):
        agents = self.root / "AGENTS.md"
        agents.write_text(agents.read_text().replace("## Judgment", "## Taste")
                          + "\n[nope](nope.md)\n")
        errors, _, _ = pf.lint(self.root)
        self.assertTrue(any("Judgment" in e for e in errors))
        self.assertTrue(any("broken link" in e for e in errors))

    def test_secret_flagged_without_value(self):
        (self.root / "examples" / "good.md").write_text(
            "api_key = 'abcd1234efgh5678'\n")  # guard:allow G01
        errors, _, _ = pf.lint(self.root)
        hits = [e for e in errors if "secret" in e]
        self.assertTrue(hits)
        self.assertNotIn("abcd1234", " ".join(hits))

    def test_raw_drift_detected(self):
        src = self.root / "raw" / "source.txt"
        src.write_text("original\n")
        digest = hashlib.sha256(src.read_bytes()).hexdigest()
        (self.root / "raw" / "MANIFEST.sha256").write_text(f"{digest}  source.txt\n")
        self.assertEqual(pf.lint(self.root)[0], [])
        src.write_text("tampered\n")
        self.assertTrue(any("drifted" in e for e in pf.lint(self.root)[0]))

    def test_packet_levels_budget_and_receipt(self):
        text0, receipt0 = pf.packet(self.root, level=0)
        self.assertIn("[index.md]", text0)
        self.assertNotIn("[AGENTS.md] ---", text0)
        text, receipt = pf.packet(self.root, query="judgment examples", budget=900)
        self.assertIn("packet receipt:", receipt)
        self.assertLessEqual(len(text) - len(receipt), 900 + 30)
        self.assertIn("[AGENTS.md]", text)

    def test_pack_verify_roundtrip_and_tamper(self):
        out = Path(self.td.name) / "pack.zip"
        info = pf.pack(self.root, out)
        self.assertGreater(info["files"], 5)
        with zipfile.ZipFile(out) as z:
            manifest = json.loads(z.read("weekly-review/MANIFEST.json"))
        self.assertTrue(all("\\" not in k for k in manifest["files"]), manifest["files"])
        errors, vinfo = pf.verify(out)
        self.assertEqual(errors, [])
        # Tamper: rewrite one file inside the zip.
        bad = Path(self.td.name) / "bad.zip"
        with zipfile.ZipFile(out) as zin, zipfile.ZipFile(bad, "w") as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename.endswith("log.md"):
                    data = b"tampered"
                zout.writestr(item.filename, data)
        errors, _ = pf.verify(bad)
        self.assertTrue(any("hash mismatch" in e for e in errors))

    def test_verify_rejects_zip_slip(self):
        evil = Path(self.td.name) / "evil.zip"
        with zipfile.ZipFile(evil, "w") as z:
            z.writestr("../escape.md", "x")
            z.writestr("p/MANIFEST.json", '{"format":"process-folder/1","files":{}}')
        errors, _ = pf.verify(evil)
        self.assertTrue(any("unsafe path" in e for e in errors))

    def test_regen_index_covers_files(self):
        (self.root / "notes.md").write_text("# Notes\nhello\n")
        n = pf.regen_index(self.root)
        self.assertGreaterEqual(n, 5)
        self.assertIn("notes.md", (self.root / "index.md").read_text())
        errors, warnings, _ = pf.lint(self.root)
        self.assertEqual(errors, [])
        self.assertFalse(any("notes.md" in w for w in warnings))

    def test_verify_accepts_app_zip_without_manifest_lint_only(self):
        out = Path(self.td.name) / "app.zip"
        with zipfile.ZipFile(out, "w") as z:
            for p in sorted(self.root.rglob("*")):
                if p.is_file():
                    z.write(p, f"weekly-review/{p.relative_to(self.root)}")
        errors, info = pf.verify(out)
        self.assertEqual(errors, [])
        self.assertIn("absent", info["manifest"])


if __name__ == "__main__":
    unittest.main()
