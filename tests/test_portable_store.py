import hashlib
import json
import unittest

from kevoroom import portable_records as pr
from kevoroom.core import Room
from kevoroom.portable_store import (export_bundle, import_bundle,
                                     list_records, put)
from kevoroom.server import TOOLS, dispatch


class PortableStoreTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner_reg = self.room.register_agent("owner", "owner")
        self.owner = self.room.auth(self.owner_reg["token"])
        self.bot = self.room.register_agent("builder", "builder",
                                            ["read", "post"])
        self.builder = self.room.auth(self.bot["token"])
        self.room.create_room(self.owner, "ops")
        self.room.create_room(self.owner, "vault")
        self.room.add_member(self.owner, "ops", self.bot["agent_id"])
        self.room.add_member(self.owner, "vault", self.bot["agent_id"])

    def test_put_export_import_round_trip_with_receipts(self):
        out = put(self.room, self.builder, "ops", "context",
                  {"title": "Handover", "body": "State lives here",
                   "scope": "shared"}, visibility="shared")
        self.assertEqual(out["receipt"]["count"], 1)
        exp = export_bundle(self.room, self.owner, "ops")
        self.assertEqual(exp["receipt"]["count"], 1)
        self.assertEqual(
            exp["receipt"]["bundle_sha256"],
            hashlib.sha256(exp["bundle"].encode()).hexdigest())
        imp = import_bundle(self.room, self.owner, "vault",
                            exp["bundle"])
        self.assertEqual(imp["receipt"]["count"], 1)
        self.assertEqual(imp["receipt"]["skipped"], [])
        listed = list_records(self.room, self.owner, "vault")
        self.assertEqual([r["id"] for r in listed["records"]],
                         [out["record"]["id"]])
        # Idempotent re-import skips by name, never duplicates.
        again = import_bundle(self.room, self.owner, "vault",
                              exp["bundle"])
        self.assertEqual(again["receipt"]["count"], 0)
        self.assertEqual(again["receipt"]["skipped"],
                         [out["record"]["id"]])

    def test_conflict_refused_whole_nothing_overwritten(self):
        rec = pr.make_record(
            "context", {"title": "A", "body": "one", "scope": "shared"},
            "agent-x", "agent-x", visibility="shared",
            record_id="ctx-fixed")
        import_bundle(self.room, self.owner, "ops",
                      pr.export_bundle([rec]))
        evil = pr.make_record(
            "context", {"title": "A", "body": "two", "scope": "shared"},
            "agent-x", "agent-x", visibility="shared",
            record_id="ctx-fixed")
        with self.assertRaisesRegex(ValueError, "different content"):
            import_bundle(self.room, self.owner, "ops",
                          pr.export_bundle([evil]))
        exp = export_bundle(self.room, self.owner, "ops")
        self.assertIn('"one"', exp["bundle"])
        self.assertNotIn('"two"', exp["bundle"])

    def test_private_record_hidden_from_other_agent(self):
        put(self.room, self.builder, "ops", "context",
            {"title": "Mine", "body": "secret", "scope": "agent"})
        other_reg = self.room.register_agent("other", "other",
                                             ["read", "post"])
        other = self.room.auth(other_reg["token"])
        self.room.add_member(self.owner, "ops", other_reg["agent_id"])
        self.assertEqual(list_records(self.room, other, "ops")
                         ["records"], [])
        self.assertEqual(export_bundle(self.room, other, "ops")
                         ["receipt"]["count"], 0)
        # Human owner sees it; author sees it.
        self.assertEqual(len(list_records(self.room, self.owner, "ops")
                             ["records"]), 1)
        self.assertEqual(len(list_records(self.room, self.builder,
                                          "ops")["records"]), 1)

    def test_tampered_signed_bundle_refused(self):
        try:
            ident = pr.new_identity("agent-x", "agent-x")
        except RuntimeError:
            self.skipTest("cryptography not installed")
        rec = pr.sign(pr.make_record(
            "chat", {"need": "ask", "body": "help"}, "agent-x",
            "agent-x", visibility="shared"), ident)
        bundle = json.loads(pr.export_bundle([rec]))
        bundle["records"][0]["body"]["body"] = "tampered"
        with self.assertRaisesRegex(ValueError, "does not verify"):
            import_bundle(self.room, self.owner, "ops",
                          json.dumps(bundle))
        self.assertEqual(list_records(self.room, self.owner, "ops")
                         ["records"], [])

    def test_dispatch_tools_reachable(self):
        for tool in ("portable_put", "portable_import",
                     "portable_export", "portable_list"):
            self.assertIn(tool, TOOLS)
        out = dispatch(self.room, self.owner_reg["token"],
                       "portable_put",
                       {"room": "ops", "kind": "project",
                        "body": {"title": "Ship", "status": "open"},
                        "visibility": "shared"})
        self.assertEqual(out["receipt"]["kinds"], {"project": 1})
        exp = dispatch(self.room, self.owner_reg["token"],
                       "portable_export", {"room": "ops"})
        self.assertIn("kevoroom.records/1", exp["bundle"])


if __name__ == "__main__":
    unittest.main()


class PortableStoreHardeningTest(unittest.TestCase):
    def test_public_import_downgraded_to_shared(self):
        room = Room(":memory:")
        reg = room.register_agent("owner", "owner")
        owner = room.auth(reg["token"])
        room.create_room(owner, "ops")
        rec = pr.make_record(
            "context", {"title": "T", "body": "b", "scope": "shared"},
            "agent-x", "agent-x", visibility="public",
            record_id="ctx-pub")
        out = import_bundle(room, owner, "ops",
                            pr.export_bundle([rec]))
        self.assertEqual(out["receipt"]["downgraded_public_to_shared"],
                         ["ctx-pub"])
        listed = list_records(room, owner, "ops")["records"]
        self.assertEqual(listed[0]["visibility"], "shared")
