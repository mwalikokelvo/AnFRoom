import hashlib
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kevoroom import backup_verify as bv

try:
    from kevoroom import encrypted_backup as eb
except ImportError:  # cryptography is installed by CI (requirements-e2ee.txt)
    eb = None


def write(root, name, data):
    path = Path(root) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class ManifestVerifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        write(self.root, "a.txt", b"hello")
        write(self.root, "sub/photo.jpg", b"jpeg-ish")
        write(self.root, "empty", b"")

    def tearDown(self):
        self.tmp.cleanup()

    def test_roundtrip_and_receipt(self):
        manifest = bv.manifest_for_dir(self.root)
        self.assertEqual([f["name"] for f in manifest["files"]],
                         ["a.txt", "empty", "sub/photo.jpg"])
        self.assertEqual(manifest["totalBytes"], 13)
        result = bv.verify_dir(json.dumps(manifest), self.root)
        self.assertTrue(result["ok"])
        self.assertEqual(result["matched"], 3)

    def test_missing_changed_extra_named(self):
        manifest = bv.manifest_for_dir(self.root)
        write(self.root, "a.txt", b"HELLO")
        (self.root / "empty").unlink()
        write(self.root, "surprise.txt", b"x")
        result = bv.verify_dir(manifest, self.root)
        self.assertFalse(result["ok"])
        self.assertEqual(result["changed"], ["a.txt"])
        self.assertEqual(result["missing"], ["empty"])
        self.assertEqual(result["extra"], ["surprise.txt"])

    def test_forged_root_and_edited_list_caught(self):
        manifest = bv.manifest_for_dir(self.root)
        forged = dict(manifest, root="0" * 64)
        result = bv.verify_dir(forged, self.root)
        self.assertFalse(result["ok"])
        self.assertFalse(result["rootOk"])
        edited = json.loads(json.dumps(manifest))
        edited["files"][0]["sha256"] = hashlib.sha256(b"forged").hexdigest()
        result = bv.verify_dir(edited, self.root)
        self.assertFalse(result["rootOk"])
        self.assertEqual(result["changed"], ["a.txt"])

    def test_hostile_manifests_fail_closed(self):
        manifest = bv.manifest_for_dir(self.root)
        with self.assertRaises(ValueError):
            bv.verify_dir("not json", self.root)
        with self.assertRaises(ValueError):
            bv.verify_dir({"format": "other", "version": 1, "files": []}, self.root)
        with self.assertRaises(ValueError):
            bv.verify_dir(dict(manifest, version=99), self.root)
        with self.assertRaises(ValueError):
            bv.verify_dir(dict(manifest, totalBytes=1), self.root)
        for bad in ("../evil", "/abs", "a//b", "a/./b", "C:\\evil", "a\\b", ""):
            entry = {"name": bad, "size": 1, "sha256": "a" * 64}
            with self.assertRaises(ValueError, msg=bad):
                bv.dedupe_report([entry])
        dup = {"name": "same.txt", "size": 1, "sha256": "a" * 64}
        with self.assertRaises(ValueError):
            bv.dedupe_report([dup, dict(dup)])
        with self.assertRaises(ValueError):
            bv.dedupe_report([{"name": "x", "size": True, "sha256": "a" * 64}])
        with self.assertRaises(ValueError):
            bv.dedupe_report([{"name": "x", "size": 1, "sha256": "ZZZ"}])

    def test_symlink_refused_not_followed(self):
        try:
            os.symlink(self.root / "a.txt", self.root / "link.txt")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable here")
        with self.assertRaises(ValueError):
            bv.scan_dir(self.root)

    def test_empty_dir_manifest(self):
        with tempfile.TemporaryDirectory() as empty:
            manifest = bv.manifest_for_dir(empty)
            self.assertEqual(manifest["root"],
                             hashlib.sha256(b"").hexdigest())
            self.assertTrue(bv.verify_dir(manifest, empty)["ok"])


class DedupeAndStatusTests(unittest.TestCase):
    def test_dedupe_exact_only(self):
        def entry(name, data):
            return {"name": name, "size": len(data),
                    "sha256": hashlib.sha256(data).hexdigest()}
        report = bv.dedupe_report([
            entry("one.jpg", b"same-bytes"), entry("copy/two.jpg", b"same-bytes"),
            entry("three.jpg", b"same-bytes"), entry("different.jpg", b"same-byteS"),
        ])
        self.assertEqual((report["files"], report["uniqueFiles"],
                          report["duplicateFiles"], report["wastedBytes"]),
                         (4, 2, 2, 20))
        self.assertTrue(report["exactOnly"])

    def test_three_two_one_counts_only_verified_fresh(self):
        now = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
        root, fresh = "a" * 64, "2026-12-20T12:00:00+00:00"
        status = bv.three_two_one([
            {"label": "this device", "medium": "This device", "offsite": False,
             "verifiedAt": fresh, "root": root},
            {"label": "usb", "medium": "external drive", "offsite": False,
             "verifiedAt": fresh, "root": root},
            {"label": "cloud", "medium": "cloud", "offsite": True,
             "verifiedAt": fresh, "root": root},
        ], root=root, now=now)
        self.assertTrue(status["metAll"])
        status = bv.three_two_one([
            {"label": "this device", "medium": "this device", "offsite": False,
             "verifiedAt": fresh, "root": root},
            {"label": "stale", "medium": "cloud", "offsite": True,
             "verifiedAt": "2026-01-01T00:00:00+00:00", "root": root},
            {"label": "wrong root", "medium": "external drive", "offsite": True,
             "verifiedAt": fresh, "root": "0" * 64},
            {"label": "never", "medium": "cloud", "offsite": True,
             "verifiedAt": None, "root": root},
            {"label": "future", "medium": "cloud", "offsite": True,
             "verifiedAt": "2027-06-01T00:00:00+00:00", "root": root},
            {"label": "no medium", "medium": "", "offsite": True,
             "verifiedAt": fresh, "root": root},
            "not-an-object",
        ], root=root, now=now)
        self.assertFalse(status["metAll"])
        self.assertEqual(len(status["counted"]), 1)
        self.assertEqual(len(status["excluded"]), 6)
        self.assertIn("cannot see external drives", status["honest"])

    def test_same_medium_is_one_medium(self):
        now = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
        root, fresh = "a" * 64, "2026-12-20T12:00:00Z"
        copies = [{"label": label, "medium": medium, "offsite": True,
                   "verifiedAt": fresh, "root": root}
                  for label, medium in (("a", "cloud"), ("b", "Cloud "), ("c", "cloud"))]
        status = bv.three_two_one(copies, root=root, now=now)
        self.assertTrue(status["rules"]["copies"]["met"])
        self.assertFalse(status["rules"]["media"]["met"])
        self.assertFalse(status["metAll"])


class DrillAndCliTests(unittest.TestCase):
    def test_restore_drill(self):
        result = bv.restore_drill()
        self.assertTrue(result["ok"])
        self.assertTrue(result["synthetic"])
        self.assertTrue(result["restoredByteExact"])
        self.assertTrue(result["tamperDetected"])
        self.assertTrue(result["forgedRootDetected"])
        self.assertIn("No real backup was touched", result["label"])

    def test_cli_manifest_verify_status_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            write(root, "a.txt", b"hello")
            manifest_path = Path(tmp) / "manifest.json"
            self.assertEqual(bv.main(["manifest", str(root), "--out",
                                      str(manifest_path)]), 0)
            # Refuses to overwrite an existing manifest.
            self.assertEqual(bv.main(["manifest", str(root), "--out",
                                      str(manifest_path)]), 2)
            self.assertEqual(bv.main(["verify", str(manifest_path), str(root)]), 0)
            write(root, "a.txt", b"tampered")
            self.assertEqual(bv.main(["verify", str(manifest_path), str(root)]), 1)
            self.assertEqual(bv.main(["dedupe", str(root)]), 0)
            self.assertEqual(bv.main(["drill"]), 0)
            copies = Path(tmp) / "copies.json"
            copies.write_text("[]")
            self.assertEqual(bv.main(["status", str(copies)]), 1)
            self.assertEqual(bv.main(["verify", str(manifest_path),
                                      str(Path(tmp) / "missing")]), 2)


@unittest.skipUnless(eb is not None,
                     "cryptography not installed locally; CI installs it")
class EncryptedVerifyTests(unittest.TestCase):
    def test_verify_receipt_writes_no_plaintext(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = write(tmp, "room.db", b"synthetic room bytes")
            sealed = Path(tmp) / "room.db.enc"
            eb.encrypt_backup(source, sealed, "correct horse battery")
            before = sorted(p.name for p in Path(tmp).iterdir())
            receipt = bv.check_encrypted_backup(sealed, "correct horse battery")
            self.assertTrue(receipt["ok"])
            self.assertEqual(receipt["name"], "room.db")
            self.assertEqual(receipt["plaintextBytes"], len(b"synthetic room bytes"))
            self.assertEqual(receipt["plaintextSha256"],
                             hashlib.sha256(b"synthetic room bytes").hexdigest())
            self.assertFalse(receipt["plaintextWritten"])
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), before)
            with self.assertRaises(ValueError):
                bv.check_encrypted_backup(sealed, "wrong passphrase here")
            damaged = bytearray(sealed.read_bytes())
            damaged[-1] ^= 0xFF
            write(tmp, "damaged.enc", bytes(damaged))
            with self.assertRaises(ValueError):
                bv.check_encrypted_backup(Path(tmp) / "damaged.enc",
                                          "correct horse battery")
            # Restore path still works after the shared-decrypt refactor.
            restored = Path(tmp) / "restored.db"
            eb.decrypt_backup(sealed, restored, "correct horse battery")
            self.assertEqual(restored.read_bytes(), b"synthetic room bytes")


if __name__ == "__main__":
    unittest.main()
