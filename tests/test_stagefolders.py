import json
import os
import tempfile
import time
import unittest

from kevoroom import stagefolders as sf


class BuildValidateRoute(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "ws")
        sf.build(self.root, "release-notes",
                 ["intake", "draft", "review"],
                 gates={"review": "human"})

    def test_scaffold_shape_and_walk_test(self):
        for rel in ("AGENTS.md", "CONTEXT.md", "_shared/rules.md",
                    "01_intake/CONTEXT.md", "02_draft/output",
                    "03_review/CONTEXT.md"):
            self.assertTrue(os.path.exists(os.path.join(self.root, rel)), rel)
        report = sf.validate(self.root)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["stages"],
                         ["01_intake", "02_draft", "03_review"])

    def test_route_pack_is_minimal_and_layered(self):
        pack = sf.route(self.root, "draft")
        paths = [p["path"] for p in pack["pack"]]
        self.assertIn("AGENTS.md", paths)
        self.assertIn("02_draft/CONTEXT.md", paths)
        self.assertNotIn("03_review/CONTEXT.md", paths)
        self.assertFalse(pack["over_budget"])
        self.assertTrue(sf.route(self.root, "draft", budget=1)
                        ["over_budget"])

    def test_build_refuses_nonempty_and_bad_stages(self):
        with self.assertRaises(sf.StageError):
            sf.build(self.root, "again", ["x"])
        with self.assertRaises(sf.StageError):
            sf.build(os.path.join(self.tmp, "w2"), "x", ["a", "a"])
        with self.assertRaises(sf.StageError):
            sf.build(os.path.join(self.tmp, "w3"), "x", ["../evil"])

    def test_other_forms_scaffold(self):
        for form in ("record_library", "knowledge_bundle", "context_map"):
            root = os.path.join(self.tmp, form)
            sf.build(root, form, [], form=form)
            self.assertTrue(os.path.isfile(
                os.path.join(root, "_templates/record.md")))

    def test_validator_catches_broken_contract_and_drift(self):
        os.remove(os.path.join(self.root, "02_draft/CONTEXT.md"))
        open(os.path.join(self.root, "01_intake/stray.md"), "w").write("x")
        report = sf.validate(self.root)
        self.assertFalse(report["ok"])
        self.assertTrue(any("drift" in w for w in report["warnings"]))


class GatesAndDrift(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "ws")
        sf.build(self.root, "ws", ["draft", "review"],
                 gates={"review": "human"})
        for stage in ("01_draft", "02_review"):
            with open(os.path.join(self.root, stage, "output/result.md"),
                      "w") as fh:
                fh.write("done\n")

    def test_human_gate_blocks_then_approval_opens(self):
        self.assertFalse(sf.advance(self.root, "review")["can_advance"])
        sf.approve(self.root, "review", "owner")
        self.assertTrue(sf.advance(self.root, "review")["can_advance"])

    def test_output_changed_after_approval_reblocks(self):
        sf.approve(self.root, "review", "owner")
        with open(os.path.join(self.root, "02_review/output/result.md"),
                  "a") as fh:
            fh.write("tampered\n")
        result = sf.advance(self.root, "review")
        self.assertFalse(result["can_advance"])
        self.assertTrue(any("changed since approval" in b
                            for b in result["blockers"]))

    def test_stale_input_blocks(self):
        time.sleep(1.1)
        with open(os.path.join(self.root, "01_draft/output/result.md"),
                  "a") as fh:
            fh.write("newer input\n")
        result = sf.advance(self.root, "review")
        self.assertTrue(any("stale" in b for b in result["blockers"]))

    def test_unnamed_approval_refused(self):
        with self.assertRaises(sf.StageError):
            sf.approve(self.root, "review", "  ")


class Restructure(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "messy")
        os.makedirs(self.root)
        files = {"AGENTS.md": "# entry\n", "notes.md": "rules\n",
                 "data.xlsx": "sheet", "old.tmp": "junk",
                 ".env": "SECRET=1", "copy.md": "rules\n"}
        for name, text in files.items():
            with open(os.path.join(self.root, name), "w") as fh:
                fh.write(text)

    def test_audit_classifies_and_never_proposes_secrets(self):
        report = sf.audit(self.root)
        by_path = {f["path"]: f for f in report["files"]}
        self.assertEqual(by_path[".env"]["role"], "keep-out")
        self.assertIsNone(by_path[".env"]["proposed"])
        self.assertEqual(by_path["data.xlsx"]["role"], "product")
        self.assertEqual(by_path["old.tmp"]["role"], "dead")
        # audit alone moves nothing
        self.assertTrue(os.path.isfile(os.path.join(self.root, "old.tmp")))

    def test_apply_requires_approval_and_never_deletes(self):
        report = sf.audit(self.root)
        with self.assertRaises(sf.StageError):
            sf.apply_map(self.root, report, "")
        manifest = sf.apply_map(self.root, report, "owner")
        self.assertTrue(manifest["moves"])
        self.assertTrue(os.path.isfile(
            os.path.join(self.root, "_archive/old.tmp")))
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".env")))
        self.assertTrue(os.path.isfile(
            os.path.join(self.root, "01_intake/input/data.xlsx")))

    def test_apply_refuses_escape_and_collision(self):
        evil = {"moves": [{"path": "notes.md",
                           "proposed": "../outside.md"}]}
        with self.assertRaises(sf.StageError):
            sf.apply_map(self.root, evil, "owner")
        clash = {"moves": [{"path": "notes.md", "proposed": "AGENTS.md"}]}
        with self.assertRaises(sf.StageError):
            sf.apply_map(self.root, clash, "owner")
        secret = {"moves": [{"path": ".env", "proposed": "_archive/.env"}]}
        with self.assertRaises(sf.StageError):
            sf.apply_map(self.root, secret, "owner")


if __name__ == "__main__":
    unittest.main()
