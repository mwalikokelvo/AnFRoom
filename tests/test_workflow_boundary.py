import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from kevoroom import Room
from kevoroom import workflow_files as wf


class BoundaryTest(unittest.TestCase):
    def test_e2ee_start_and_existing_reads_writes_refused(self):
        room = Room(":memory:")
        actor = room.auth(room.register_agent("owner", "owner")["token"])
        room.create_room(actor, "encrypted", e2ee=True)
        room.create_room(actor, "private")
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            with patch.object(wf, "scaffold") as scaffold:
                with self.assertRaises(PermissionError):
                    wf.start(room, actor, "encrypted", "Synthetic", base=base)
                scaffold.assert_not_called()
            job = wf.start(room, actor, "private", "Synthetic", base=base)
            # Simulate legacy row associated with an E2EE room; no private
            # information or real workflow is involved.
            encrypted = room._room("encrypted")["id"]
            room.db.execute("UPDATE wf_jobs SET room_id=?", (encrypted,))
            room.db.commit()
            wid = job["workflow_id"]
            queries = []
            room.db.set_trace_callback(queries.append)
            with patch.object(wf, "walk") as walk:
                self.assertEqual(wf.list_jobs(room, actor), [])
                for operation in (
                    lambda: wf.get(room, actor, wid),
                    lambda: wf.fill(room, actor, wid, {}),
                    lambda: wf.advance_job(room, actor, wid, "intake", "x"),
                ):
                    with self.assertRaises(PermissionError):
                        operation()
                walk.assert_not_called()
            self.assertFalse(any("SELECT * FROM wf_jobs" in q for q in queries))

    def archive(self, plan, extra=()):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("plan.json", json.dumps(plan))
            for path, data in extra:
                z.writestr(path, data)
        return buf.getvalue()

    def test_metadata_validation_before_extraction(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            for field, value in (("folder", "../outside"), ("writes", "01_intake/../outside"), ("review_gate", False)):
                p = wf.plan("Synthetic")
                p["stages"][-1][field] = value
                with self.assertRaises(ValueError):
                    wf.import_zip(base, "invalid", self.archive(p))
                self.assertFalse((base / "invalid").exists())
            p = wf.plan("Synthetic")
            with patch.object(wf, "MAX_ZIP_FILES", 1):
                with self.assertRaises(ValueError):
                    wf.import_zip(base, "oversize", self.archive(p, [("extra", "x")]))
            self.assertFalse((base / "oversize").exists())

    def test_import_does_not_trust_approval(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "source"
            wf.scaffold(root, wf.plan("Synthetic"))
            wf.advance(root, "intake", "")
            wf.advance(root, "work", "draft")
            wf.advance(root, "review", "approved", approved=True)
            self.assertTrue(wf.walk(root)["complete"])
            w = wf.import_zip(Path(temp), "copy", wf.export_zip(root))
            self.assertFalse(w["complete"])
            self.assertEqual(w["resume_stage"], "intake")
            self.assertEqual((Path(temp)/"copy/02_work/output/result.md").read_text(), "draft\n")

    def test_symlink_path_refused_before_read(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "job"
            wf.scaffold(root, wf.plan("Synthetic"))
            status = root / "01_intake/STATUS.md"
            status.unlink()  # only the generated synthetic fixture
            target = Path(temp) / "sentinel"
            try:
                status.symlink_to(target)
            except OSError:
                self.skipTest("symlink creation unavailable")
            with self.assertRaises(ValueError):
                wf.walk(root)
            self.assertFalse(target.exists())

    def test_missing_hash_never_done(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "job"
            wf.scaffold(root, wf.plan("Synthetic"))
            wf.advance(root, "intake", "")
            (root / "01_intake/STATUS.md").write_text("Status: done\n")
            self.assertNotEqual(wf.walk(root)["stages"][0]["state"], "done")
