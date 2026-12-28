import json
import tempfile
import unittest
from pathlib import Path

from kevoroom.core import Room
from kevoroom.security_desk import (LABEL, main, panel_snapshot,
                                    receipt_md, scan_for_actor, scan_repo)
from kevoroom.server import TOOLS, dispatch


def write(root, rel, text):
    p = Path(root, rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


class SecurityDeskTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def kinds(self, receipt):
        return [f["kind"] for f in receipt["findings"]]

    def test_clean_repo_passes_static_only(self):
        write(self.root, "package.json", json.dumps(
            {"dependencies": {"left-pad": "1.3.0"}}))
        write(self.root, "package-lock.json", "{}")
        write(self.root, "index.html",
              "<meta http-equiv=\"Content-Security-Policy\" "
              "content=\"default-src 'self'; script-src 'self'\">"
              "<script src=\"/app.js\"></script>")
        write(self.root, "app.js", "console.log('hi');")
        r = scan_repo(self.root)
        self.assertEqual(r["verdict"], "pass_static_only")
        self.assertEqual(r["exit_code"], 0)
        self.assertEqual(r["counts"]["dependencies"], 1)
        self.assertEqual(r["counts"]["unpinned"], 0)
        self.assertIn("not a penetration test", r["label"])

    def test_planted_secret_detected_and_redacted(self):
        fake = "ghp_" + "A" * 36
        write(self.root, "config.py", f'TOKEN = "{fake}"\n')
        generic = "api_" + "key"
        write(self.root, "settings.py",
              f'{generic} = "value-1234567890abcdef"\n')
        r = scan_repo(self.root)
        self.assertEqual(r["verdict"], "fail")
        self.assertEqual(r["exit_code"], 1)
        self.assertIn("secret-shaped", self.kinds(r))
        blob = json.dumps(r) + receipt_md(r)
        self.assertNotIn(fake, blob)
        self.assertNotIn("value-1234567890abcdef", blob)
        self.assertIn("redacted", blob)

    def test_placeholder_assignment_not_flagged(self):
        write(self.root, "settings.py",
              'api_key = "your-api-key-here"\n'
              'password = "changeme-please"\n')
        r = scan_repo(self.root)
        self.assertNotIn("secret-shaped", self.kinds(r))

    def test_tracker_and_csp_gate(self):
        write(self.root, "index.html",
              "<script src=\"https://www.googletagmanager.com/gtag/js\">"
              "</script><script>fbq('init','1')</script>")
        r = scan_repo(self.root)
        self.assertIn("tracker-present", self.kinds(r))
        self.assertIn("csp-missing", self.kinds(r))
        details = " ".join(f["detail"] for f in r["findings"])
        self.assertIn("google-tag-manager", details)
        self.assertIn("meta-pixel", details)
        self.assertIn("consent", details)

    def test_weak_csp_flagged(self):
        write(self.root, "index.html",
              "<meta http-equiv=\"Content-Security-Policy\" "
              "content=\"default-src *; script-src 'unsafe-inline' "
              "'unsafe-eval'\">")
        r = scan_repo(self.root)
        weak = [f for f in r["findings"] if f["kind"] == "csp-weak"]
        self.assertGreaterEqual(len(weak), 3)

    def test_unpinned_deps_and_missing_lockfile(self):
        write(self.root, "package.json", json.dumps({"dependencies": {
            "a": "^1.0.0", "b": "*", "c": "2.0.0"}}))
        write(self.root, "requirements.txt",
              "requests>=2.0\nflask==3.0.0\n# comment\n")
        r = scan_repo(self.root)
        self.assertEqual(r["counts"]["dependencies"], 5)
        self.assertEqual(r["counts"]["unpinned"], 3)
        self.assertIn("lockfile-missing", self.kinds(r))
        self.assertIn("unpinned-dependency", self.kinds(r))

    def test_env_file_flagged_without_reading_values(self):
        write(self.root, ".env", "SOMETHING=whatever\n")
        write(self.root, ".env.example", "SOMETHING=\n")
        r = scan_repo(self.root)
        env = [f for f in r["findings"] if f["kind"] == "env-file"]
        self.assertEqual([f["path"] for f in env], [".env"])

    def test_symlink_escape_not_followed(self):
        outside = Path(self.tmp.name).parent
        write(self.root, "ok.txt", "hello")
        try:
            Path(self.root, "escape").symlink_to(outside)
        except OSError:
            self.skipTest("symlinks unavailable")
        r = scan_repo(self.root)
        self.assertTrue(all("escape" not in f["path"]
                            for f in r["findings"]))

    def test_bad_paths_refused(self):
        for bad in ("", "/etc", "/nonexistent-dir-xyz"):
            with self.assertRaises(ValueError):
                scan_repo(bad)
        with self.assertRaises(ValueError):
            scan_repo(self.root, max_files=0)

    def test_truncation_is_named_not_silent(self):
        for i in range(5):
            write(self.root, f"f{i}.txt", "x")
        r = scan_repo(self.root, max_files=2)
        self.assertIn("scan-truncated", self.kinds(r))
        self.assertEqual(r["counts"]["files_truncated"], 3)

    def test_panel_snapshot_honest_labels(self):
        snap = panel_snapshot()
        self.assertEqual(snap["label"], LABEL)
        self.assertTrue(any("penetration" in x
                            for x in snap["not_built"]))
        self.assertTrue(snap["functioning"] and snap["manual"])

    def test_cli_exit_codes(self):
        write(self.root, "a.txt", "clean")
        self.assertEqual(main([self.root]), 0)
        self.assertEqual(main([]), 2)
        self.assertEqual(main(["/etc"]), 2)

    def test_owner_only_and_dispatch(self):
        write(self.root, "a.txt", "clean")
        with self.assertRaises(PermissionError):
            scan_for_actor({"role": "agent"}, self.root)
        room = Room(":memory:")
        owner = room.register_agent("owner", "owner", kind="human")
        partner = room.register_agent("partner")
        self.assertIn("security_scan", TOOLS)
        self.assertIn("security_panel", TOOLS)
        out = dispatch(room, owner["token"], "security_scan",
                       {"path": self.root})
        self.assertEqual(out["verdict"], "pass_static_only")
        panel = dispatch(room, owner["token"], "security_panel", {})
        self.assertIn("not a penetration test", panel["label"])
        with self.assertRaises(PermissionError):
            dispatch(room, partner["token"], "security_scan",
                     {"path": self.root})


if __name__ == "__main__":
    unittest.main()
