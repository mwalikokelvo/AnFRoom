import json
import unittest

from anfroom.core import Room
from anfroom.picture_review import (add_note, add_version, answer_note,
                                    export_json, gate_action, snapshot,
                                    scope_intersection)
from anfroom.server import TOOLS, dispatch


class PictureReviewTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        reg = self.room.register_agent("owner", "owner")
        self.owner = self.room.auth(reg["token"])
        self.owner_token = reg["token"]
        bot = self.room.register_agent("builder", "builder")
        self.bot = self.room.auth(bot["token"])
        self.bot_token = bot["token"]
        self.a = add_version(self.room, self.bot, "Cut A",
                             {"opening": "hook", "size": "9:16",
                              "length": "15s"})
        self.b = add_version(self.room, self.bot, "Cut B",
                             {"opening": "hook", "size": "1:1",
                              "length": "15s"})
        self.c = add_version(self.room, self.bot, "Cut C",
                             {"opening": "hook", "size": "9:16",
                              "length": "30s"})

    def test_scope_is_factor_intersection(self):
        self.assertEqual(
            scope_intersection([{"opening": "hook", "size": "9:16"},
                                {"opening": "hook", "size": "1:1"}]),
            {"opening": "hook"})
        self.assertEqual(scope_intersection([]), {})
        note = add_note(self.room, self.owner,
                        [self.a["id"], self.b["id"]],
                        "Opening lands, keep it")
        self.assertEqual(note["scope"],
                         {"opening": "hook", "length": "15s"})
        # Derived: every version matching the scope, incl. unpicked
        # ones that share it; C (30s) is out.
        self.assertEqual(set(note["applies_to"]),
                         {self.a["id"], self.b["id"]})
        single = add_note(self.room, self.owner, [self.a["id"]],
                          "Tall crop is tight")
        self.assertEqual(single["scope"], self.a["factors"])

    def test_note_with_no_shared_factor_is_exact_versions_only(self):
        d = add_version(self.room, self.bot, "Cut D",
                        {"opening": "cold", "size": "16:9",
                         "length": "60s"})
        note = add_note(self.room, self.owner,
                        [self.a["id"], d["id"]], "Compare these two")
        self.assertEqual(note["scope"], {})
        self.assertIn("exact versions only", note["scope_label"])
        self.assertEqual(set(note["applies_to"]),
                         {self.a["id"], d["id"]})

    def test_answer_with_before_after_records_only(self):
        note = add_note(self.room, self.owner, [self.a["id"]],
                        "Logo covers the face")
        out = answer_note(self.room, self.bot, note["id"],
                          "Logo over the face at 0:02",
                          "Logo moved to the corner")
        self.assertTrue(out["answered"])
        self.assertEqual(out["before"], "Logo over the face at 0:02")
        self.assertEqual(out["after"], "Logo moved to the corner")
        # Answering performed no gate verb.
        snap = snapshot(self.room, self.owner)
        self.assertEqual(snap["receipts"], [])
        self.assertEqual(snap["versions"][0]["state"], "open")

    def test_agent_gate_verbs_blocked_with_receipt_human_performs(self):
        for verb in ("approve", "share", "post", "delete"):
            out = gate_action(self.room, self.bot, verb, self.a["id"])
            self.assertEqual(out["outcome"], "blocked")
            self.assertFalse(out["performed"])
            self.assertIn("human-only", out["detail"])
            self.assertEqual(out["version"]["state"], "open")
        snap = snapshot(self.room, self.owner)
        self.assertEqual(len(snap["receipts"]), 4)
        self.assertTrue(all(r["outcome"] == "blocked"
                            for r in snap["receipts"]))
        done = gate_action(self.room, self.owner, "approve",
                           self.a["id"])
        self.assertEqual(done["outcome"], "performed")
        self.assertTrue(done["performed"])
        self.assertEqual(done["version"]["state"], "approved")
        gone = gate_action(self.room, self.owner, "delete",
                           self.b["id"])
        self.assertEqual(gone["version"]["state"], "deleted")
        ids = [v["id"] for v in snapshot(self.room, self.owner)
               ["versions"]]
        self.assertNotIn(self.b["id"], ids)

    def test_validation_and_export_json(self):
        with self.assertRaises(ValueError):
            add_version(self.room, self.bot, "No factors", {})
        with self.assertRaises(ValueError):
            add_version(self.room, self.bot, "Wrong factors",
                        {"mood": "calm"})
        with self.assertRaises(ValueError):
            add_note(self.room, self.owner, [], "nowhere")
        with self.assertRaises(ValueError):
            gate_action(self.room, self.owner, "publish", self.a["id"])
        add_note(self.room, self.owner, [self.a["id"]], "Keep")
        out = export_json(self.room, self.owner)
        data = json.loads(out["json"])
        self.assertEqual(data["kind"], "picture-review")
        self.assertEqual(data["signature"], "AnF")
        self.assertEqual(out["versions"], 3)
        self.assertEqual(out["notes"], 1)

    def test_dispatch_wiring_and_tools(self):
        for name in ("picture_snapshot", "picture_version_add",
                     "picture_note_add", "picture_note_answer",
                     "picture_gate", "picture_export"):
            self.assertIn(name, TOOLS)
        blocked = dispatch(self.room, self.bot_token, "picture_gate",
                           {"verb": "post", "version_id": self.a["id"]})
        self.assertEqual(blocked["outcome"], "blocked")
        snap = dispatch(self.room, self.owner_token,
                        "picture_snapshot", {})
        self.assertEqual(len(snap["versions"]), 3)


if __name__ == "__main__":
    unittest.main()
