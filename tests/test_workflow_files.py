import tempfile
import unittest
import zipfile
import io
from pathlib import Path
from unittest.mock import patch

from kevoroom import Room
from kevoroom.server import dispatch
from kevoroom import workflow_files as wf


class ReframeGapPlanTest(unittest.TestCase):
    def test_reframe_flags_agent_framing(self):
        r = wf.reframe("Build an AI agent bot for reports",
                       "Weekly report from partner notes")
        self.assertTrue(r["agent_framing"])
        self.assertEqual(r["suggested_workflow_name"],
                         "Weekly report from partner notes")
        self.assertIn("not a measured", r["weinberg_note"])
        self.assertTrue(r["removable_if_reframed"])

    def test_gap_check_blocks_missing_and_filler(self):
        g = wf.gap_check(
            [{"key": "source", "label": "Source notes"},
             {"key": "deadline", "label": "Deadline"}],
            {"source": "tbd"})
        self.assertFalse(g["ready"])
        self.assertEqual({x["key"] for x in g["gaps"]},
                         {"source", "deadline"})
        self.assertIn("BLOCKED", g["gaps_md"])
        ok = wf.gap_check(["source"], {"source": "notes.md"})
        self.assertTrue(ok["ready"])

    def test_plan_graph_every_arrow_has_verb(self):
        p = wf.plan("Weekly report", "Report sent",
                    required=["source"], provided={})
        self.assertFalse(p["ready"])
        self.assertTrue(all(e["verb"] in wf.VERBS for e in p["edges"]))
        self.assertTrue(any("—writes→" in line
                            for line in p["graph_lines"]))
        kinds = [s["kind"] for s in p["stages"]]
        self.assertEqual(kinds, ["script", "model", "human"])
        self.assertIn("not", p["determinism"])

    def test_plan_rejects_traversal_and_bad_check(self):
        with self.assertRaises(ValueError):
            wf.plan("X job", stages=[{"name": "a", "writes": "../evil.md"}])
        with self.assertRaises(ValueError):
            wf.plan("X job", stages=[{"name": "a", "check": "looks fine"}])
        with self.assertRaises(ValueError):
            wf.plan("X job", stages=[{"name": "a"}, {"name": "a"}])


def _legacy_text_open(self, mode="r", buffering=-1, encoding=None,
                      errors=None, newline=None):
    # Reproduce a Windows legacy ACP even on UTF-8 CI runners. pathlib
    # can pass "locale" for omitted encoding on modern Python.
    if "b" not in mode and encoding in (None, "locale"):
        encoding = "cp1252"
    return _path_open(self, mode, buffering, encoding, errors, newline)


_path_open = Path.open


class FolderJourneyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        legacy = patch.object(Path, "open", _legacy_text_open)
        legacy.start()
        self.addCleanup(legacy.stop)
        self.root = Path(self.tmp.name) / "job"

    def tearDown(self):
        self.tmp.cleanup()

    def _scaffold(self, provided):
        p = wf.plan("Weekly report", "Report approved",
                    required=[{"key": "source", "label": "Source notes"}],
                    provided=provided)
        return wf.scaffold(self.root, p)

    def test_blocked_folder_refuses_advance(self):
        out = self._scaffold({})
        self.assertFalse(out["ready"])
        self.assertTrue((self.root / "01_intake/gaps.md").is_file())
        self.assertTrue((self.root / "AGENTS.md").is_file())
        w = wf.walk(self.root)
        self.assertTrue(w["blocked"])
        self.assertIsNone(w["resume_stage"])
        with self.assertRaises(PermissionError):
            wf.advance(self.root, "intake", "Status: READY")

    def test_full_journey_order_check_review_and_edit_surface(self):
        self._scaffold({"source": "notes.md"})
        with self.assertRaises(PermissionError):  # out of order
            wf.advance(self.root, "work", "draft")
        with self.assertRaises(ValueError):  # exit check can fail
            wf.advance(self.root, "intake", "no status here")
        wf.advance(self.root, "intake", "Status: READY")
        wf.advance(self.root, "work", "The report body.")
        with self.assertRaises(PermissionError):  # owner gate
            wf.advance(self.root, "review", "approved")
        done = wf.advance(self.root, "review", "approved by owner",
                          approved=True)
        self.assertTrue(done["complete"])
        self.assertTrue(wf.walk(self.root)["complete"])
        # Edit surface: changing a checked output is detected, not hidden.
        (self.root / "02_work/output/result.md").write_text("tampered\n", encoding="utf-8")
        states = {s["name"]: s["state"] for s in wf.walk(self.root)["stages"]}
        self.assertEqual(states["work"], "edited")

    def test_scaffold_refuses_overwrite_and_zip_roundtrip(self):
        self._scaffold({"source": "notes.md"})
        with self.assertRaises(ValueError):
            self._scaffold({"source": "notes.md"})
        data = wf.export_zip(self.root)
        base = Path(self.tmp.name) / "imports"
        w = wf.import_zip(base, "copy", data)
        self.assertEqual(w["title"], "Weekly report")
        self.assertEqual(w["resume_stage"], "intake")

    def test_script_intake_auto_output_and_downstream_invalidation(self):
        self._scaffold({"source": "notes.md"})
        wf.advance(self.root, "intake", "")  # script writes its own output
        wf.advance(self.root, "work", "v1")
        wf.advance(self.root, "review", "approved", approved=True)
        self.assertTrue(wf.walk(self.root)["complete"])
        # Edit work output, re-advance: review must not bless v2.
        (self.root / "02_work/output/result.md").write_text("v2\n", encoding="utf-8")
        self.assertEqual(wf.walk(self.root)["resume_stage"], "work")
        wf.advance(self.root, "work", "v2")
        w = wf.walk(self.root)
        self.assertFalse(w["complete"])
        self.assertEqual(w["resume_stage"], "review")

    def test_gaps_tamper_detected(self):
        self._scaffold({})
        (self.root / "01_intake/gaps.md").write_text("Status: READY\n", encoding="utf-8")
        w = wf.walk(self.root)
        self.assertTrue(w["blocked"])
        self.assertTrue(w["problems"])

    def test_unicode_scaffold_advance_and_archive_roundtrip(self):
        title = "Revisión → 読書"
        supplied = "Résumé — 学習"
        p = wf.plan(title, "Report approved",
                    required=[{"key": "source", "label": "Notas"},
                              {"key": "date", "label": "Fecha"}],
                    provided={"source": supplied, "date": "mañana"})
        wf.scaffold(self.root, p)
        self.assertIn(title, (self.root / "01_intake/request.md")
                      .read_text(encoding="utf-8"))
        self.assertIn(supplied, (self.root / "01_intake/required-information.md")
                      .read_text(encoding="utf-8"))
        wf.advance(self.root, "intake", "")
        output = "Sí → 読書"
        result = wf.advance(self.root, "work", output)
        dest = self.root / result["wrote"]
        self.assertEqual(dest.read_text(encoding="utf-8"), output + "\n")
        wf.advance(self.root, "review", "approved", approved=True)
        self.assertTrue(wf.walk(self.root)["complete"])
        data = wf.export_zip(self.root)
        restored = wf.import_zip(Path(self.tmp.name) / "imports", "copy", data)
        # Imported approvals are untrusted on this branch: outputs are
        # kept for local review, never marked complete on import.
        self.assertFalse(restored["complete"])
        self.assertEqual(restored["title"], title)
        self.assertEqual((Path(restored["root"]) / result["wrote"]).read_bytes(),
                         dest.read_bytes())

    def test_import_zip_refuses_traversal(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("../evil.md", "x")
            z.writestr("plan.json", "{}")
        with self.assertRaises(ValueError):
            wf.import_zip(Path(self.tmp.name) / "b", "evil", buf.getvalue())


class RoomJourneyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        legacy = patch.object(Path, "open", _legacy_text_open)
        legacy.start()
        self.addCleanup(legacy.stop)
        self.r = Room(":memory:")
        k = self.r.register_agent("owner", "owner")
        self.owner = self.r.auth(k["token"]); self.owner_token = k["token"]
        c = self.r.register_agent("builder", "builder",
                                  ["read", "post", "claim"])
        self.builder = self.r.auth(c["token"])
        self.r.create_room(self.owner, "ops")
        self.r.add_member(self.owner, "ops", c["agent_id"])
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_start_blocked_fill_advance_complete_via_dispatch(self):
        job = wf.start(self.r, self.owner, "ops",
                       "AI agent for weekly report", "Report approved",
                       required=[{"key": "source", "label": "Source"}],
                       provided={}, base=self.base)
        self.assertEqual(job["state"], "blocked")
        self.assertTrue(job["reframe"]["agent_framing"])
        # Linked task is intake only: unclaimable without prompt gate.
        with self.assertRaises(PermissionError):
            self.r.claim_task(self.builder, job["task_id"])
        with self.assertRaises(PermissionError):
            wf.advance_job(self.r, self.owner, job["workflow_id"],
                           "intake", "Status: READY")
        job = dispatch(self.r, self.owner_token, "workflow_fill",
                       {"workflow_id": job["workflow_id"],
                        "provided": {"source": "Résumé → 読書"}})
        self.assertTrue(job["ready"])
        self.assertIn("Résumé → 読書",
                      (Path(job["walk"]["root"]) / "01_intake/required-information.md")
                      .read_text(encoding="utf-8"))
        wid = job["workflow_id"]
        wf.advance_job(self.r, self.builder, wid, "intake", "Status: READY")
        with self.assertRaises(PermissionError):  # inputs frozen mid-run
            wf.fill(self.r, self.owner, wid, {"source": "other.md"})
        wf.advance_job(self.r, self.builder, wid, "work", "Report body.")
        with self.assertRaises(PermissionError):  # only owner reviews
            wf.advance_job(self.r, self.builder, wid, "review",
                           "approved", approved=True)
        out = wf.advance_job(self.r, self.owner, wid, "review",
                             "approved", approved=True)
        self.assertTrue(out["complete"])
        listed = wf.list_jobs(self.r, self.owner, "ops")
        self.assertEqual(listed[0]["state"], "complete")

    def test_public_room_and_nonmember_refused(self):
        self.r.create_room(self.owner, "pub", visibility="public-read")
        with self.assertRaises(PermissionError):
            wf.start(self.r, self.owner, "pub", "Job", base=self.base)
        outsider = self.r.register_agent("outsider", "builder")
        actor = self.r.auth(outsider["token"])
        with self.assertRaises(PermissionError):
            wf.start(self.r, actor, "ops", "Job", base=self.base)
        self.assertEqual(wf.list_jobs(self.r, actor), [])


if __name__ == "__main__":
    unittest.main()
