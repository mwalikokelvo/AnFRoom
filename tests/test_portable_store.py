import hashlib
import json
import unittest
from unittest.mock import patch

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


class PortableStoreBoundaryTest(unittest.TestCase):
    setUp = PortableStoreTest.setUp
    # The existing suite's ordinary paths remain exercised. These extra
    # cases use only benign, synthetic records in an in-memory database.
    def test_required_capabilities_for_all_operations(self):
        body = {"title": "Synthetic", "body": "A fixture", "scope": "shared"}
        record = pr.make_record("context", body, "fixture", "fixture",
                                visibility="shared")
        bundle = pr.export_bundle([record])
        methods = [
            ("portable_list", {"room": "ops"}, "read"),
            ("portable_export", {"room": "ops"}, "read"),
            ("portable_put", {"room": "ops", "kind": "context",
                              "body": body, "visibility": "shared"}, "post"),
            ("portable_import", {"room": "ops", "bundle": bundle}, "post"),
        ]
        for name, caps in (("none", []), ("reader", ["read"]),
                           ("writer", ["post"])):
            reg = self.room.register_agent(name, "builder", caps)
            self.room.add_member(self.owner, "ops", reg["agent_id"])
            for method, args, required in methods:
                with self.subTest(actor=name, method=method):
                    if required in caps:
                        result = dispatch(self.room, reg["token"], method, args)
                        self.assertIn("receipt", result)
                    else:
                        count_before = list_records(self.room, self.owner, "ops")["receipt"]["count"]
                        with self.assertRaisesRegex(PermissionError, required + " capability"):
                            dispatch(self.room, reg["token"], method, args)
                        self.assertEqual(list_records(self.room, self.owner, "ops")["receipt"]["count"],
                                         count_before)
        outsider = self.room.register_agent("outside", "builder", ["read", "post"])
        for method, args, _ in methods:
            with self.assertRaisesRegex(PermissionError, "not a room member"):
                dispatch(self.room, outsider["token"], method, args)
        self.assertEqual(list_records(self.room, self.owner, "ops")["receipt"]["count"], 2)

    def test_existing_room_boundaries_remain_in_force(self):
        body = {"title": "Synthetic", "body": "A fixture", "scope": "shared"}
        bundle = pr.export_bundle([pr.make_record(
            "context", body, "fixture", "fixture", visibility="shared")])
        self.room.create_room(self.owner, "public-fixture", "public-read")
        self.room.create_room(self.owner, "encrypted-fixture", e2ee=True)
        self.room.set_pause(self.owner, "room", "ops")
        for room_id, message in (("public-fixture", "private room"),
                                 ("encrypted-fixture", "E2EE rooms"),
                                 ("ops", "paused by emergency stop")):
            methods = [
                ("portable_put", {"room": room_id, "kind": "context", "body": body}),
                ("portable_import", {"room": room_id, "bundle": bundle}),
                ("portable_list", {"room": room_id}),
                ("portable_export", {"room": room_id}),
            ]
            for method, args in methods:
                with self.subTest(room=room_id, method=method):
                    with self.assertRaisesRegex(PermissionError, message):
                        dispatch(self.room, self.owner_reg["token"], method, args)
        self.room.set_pause(self.owner, "room", "ops", False)
        self.assertEqual(list_records(self.room, self.owner, "ops")["receipt"]["count"], 0)


    def test_dispatch_serializes_portable_auth_and_operation(self):
        # Wrap the actual reentrant room lock to confirm authentication
        # occurs under it, including the rejected synthetic request.
        real_lock = self.room.lock
        class ObservedLock:
            depth = 0
            def __enter__(self):
                real_lock.acquire()
                self.depth += 1
                return self
            def __exit__(self, *_):
                self.depth -= 1
                real_lock.release()
        observed = ObservedLock()
        auth = self.room.auth
        def observed_auth(token):
            self.assertGreater(observed.depth, 0)
            return auth(token)
        body = {"title": "Synthetic", "body": "A fixture", "scope": "shared"}
        bundle = pr.export_bundle([pr.make_record(
            "context", body, "fixture", "fixture", visibility="shared")])
        denied = self.room.register_agent("denied", "builder", [])
        self.room.add_member(self.owner, "ops", denied["agent_id"])
        methods = [
            ("portable_put", {"room": "ops", "kind": "context", "body": body}),
            ("portable_import", {"room": "ops", "bundle": bundle}),
            ("portable_list", {"room": "ops"}),
            ("portable_export", {"room": "ops"}),
        ]
        with patch.object(self.room, "lock", observed), patch.object(
                self.room, "auth", side_effect=observed_auth) as authenticate:
            for method, args in methods:
                with self.subTest(method=method):
                    self.assertIn("receipt", dispatch(self.room, self.owner_reg["token"],
                                                      method, args))
                    self.assertEqual(observed.depth, 0)
                    with self.assertRaises(PermissionError):
                        dispatch(self.room, denied["token"], method, args)
                    self.assertEqual(observed.depth, 0)
            self.assertEqual(authenticate.call_count, 8)


    def test_complete_record_passes_content_validation_before_storage(self):
        body = {"title": "Synthetic", "body": "A fixture", "scope": "shared"}
        record = pr.make_record("context", body, "fixture", "fixture",
                                visibility="shared")
        record["extension"] = {"note": "fixture extension"}
        record["author"]["label"] = "fixture author label"
        bundle = pr.export_bundle([record])
        # A benign classifier stand-in proves every record field is passed
        # to the existing policy check and that rejection leaves no writes.
        def refuse_extension(encoded):
            if "fixture extension" in encoded:
                raise ValueError("synthetic policy refusal")
        with patch("kevoroom.portable_store._scan", side_effect=refuse_extension) as scan:
            with self.assertRaisesRegex(ValueError, "synthetic policy refusal"):
                import_bundle(self.room, self.owner, "ops", bundle)
            actual = json.loads(scan.call_args.args[0])
            self.assertEqual(actual, record)
        self.assertEqual(list_records(self.room, self.owner, "ops")["receipt"]["count"], 0)
        def refuse_body(encoded):
            if "A fixture" in encoded:
                raise ValueError("synthetic policy refusal")
        with patch("kevoroom.portable_store._scan", side_effect=refuse_body) as scan:
            with self.assertRaisesRegex(ValueError, "synthetic policy refusal"):
                put(self.room, self.owner, "ops", "context", body)
            actual = json.loads(scan.call_args.args[0])
            self.assertEqual(actual["body"], body)
            self.assertEqual(actual["author"]["agent_id"], self.owner["id"])
        self.assertEqual(list_records(self.room, self.owner, "ops")["receipt"]["count"], 0)
        out = import_bundle(self.room, self.owner, "ops", bundle)
        self.assertEqual(out["receipt"]["count"], 1)
        self.assertEqual(pr.import_bundle(export_bundle(self.room, self.owner, "ops")["bundle"]),
                         [record])

    def test_signed_public_receipt_preserves_envelope_and_local_scope(self):
        try:
            identity = pr.new_identity("fixture", "fixture")
        except RuntimeError:
            self.skipTest("cryptography not installed")
        signed = pr.sign(pr.make_record(
            "context", {"title": "Synthetic", "body": "A fixture", "scope": "shared"},
            "fixture", "fixture", visibility="public"), identity)
        bundle = pr.export_bundle([signed])
        first = import_bundle(self.room, self.owner, "ops", bundle)
        self.assertEqual(first["receipt"]["downgraded_public_to_shared"], [signed["id"]])
        listed = list_records(self.room, self.owner, "ops")["records"]
        self.assertEqual(listed[0]["visibility"], "shared")
        exported = export_bundle(self.room, self.owner, "ops")
        self.assertEqual(exported["receipt"]["hashes"], first["receipt"]["hashes"])
        self.assertEqual(pr.import_bundle(exported["bundle"]), [signed])
        self.assertTrue(pr.verify(pr.import_bundle(exported["bundle"])[0]))
        second = import_bundle(self.room, self.owner, "vault", exported["bundle"])
        self.assertEqual(second["receipt"]["count"], 1)
        self.assertEqual(list_records(self.room, self.owner, "vault")["records"][0]["visibility"],
                         "shared")
        again = import_bundle(self.room, self.owner, "ops", exported["bundle"])
        self.assertEqual(again["receipt"]["skipped"], [signed["id"]])

    def test_import_write_failure_does_not_leave_a_partial_bundle(self):
        from kevoroom import portable_store as store
        body = {"title": "Synthetic", "body": "A fixture", "scope": "shared"}
        records = [pr.make_record("context", body, "fixture", "fixture",
                                  visibility="shared") for _ in range(2)]
        first = store._store
        def interrupted(room, actor, rm, record, *args):
            if record["id"] == records[1]["id"]:
                raise ValueError("synthetic write interruption")
            return first(room, actor, rm, record, *args)
        with patch.object(store, "_store", side_effect=interrupted):
            with self.assertRaisesRegex(ValueError, "synthetic write interruption"):
                import_bundle(self.room, self.owner, "ops", pr.export_bundle(records))
        self.assertEqual(list_records(self.room, self.owner, "ops")["receipt"]["count"], 0)


    def test_compatible_legacy_record_and_policy_refusal_preserve_bytes(self):
        body = {"title": "Synthetic", "body": "A fixture", "scope": "shared"}
        legacy = pr.make_record("context", body, "fixture", "fixture",
                                visibility="shared")
        legacy["extension"] = {"note": "fixture extension"}
        out = import_bundle(self.room, self.owner, "ops", pr.export_bundle([legacy]))
        self.assertEqual(out["receipt"]["count"], 1)
        before = [tuple(r) for r in self.room.db.execute(
            "SELECT * FROM portable_records_store")]
        self.assertEqual(list_records(self.room, self.owner, "ops")["receipt"]["count"], 1)
        self.assertEqual(pr.import_bundle(export_bundle(self.room, self.owner, "ops")["bundle"]),
                         [legacy])
        def policy_refusal(encoded):
            if "fixture extension" in encoded:
                raise ValueError("fixture extension classification")
        with patch("kevoroom.portable_store._scan", side_effect=policy_refusal):
            for operation in (list_records, export_bundle):
                with self.subTest(operation=operation.__name__):
                    with self.assertRaisesRegex(ValueError, "^Stored portable records are incompatible; nothing returned$"):
                        operation(self.room, self.owner, "ops")
        self.assertEqual([tuple(r) for r in self.room.db.execute(
            "SELECT * FROM portable_records_store")], before)

    def test_incompatible_signed_and_malformed_rows_never_rewritten(self):
        try:
            identity = pr.new_identity("fixture", "fixture")
        except RuntimeError:
            self.skipTest("cryptography not installed")
        signed = pr.sign(pr.make_record(
            "context", {"title": "Synthetic", "body": "A fixture", "scope": "shared"},
            "fixture", "fixture", visibility="public"), identity)
        import_bundle(self.room, self.owner, "ops", pr.export_bundle([signed]))
        # Model a legacy stored envelope with the declaration changed.
        incompatible = dict(signed, visibility="shared")
        self.room.db.execute("UPDATE portable_records_store SET record_json=?, content_hash=?",
                             (json.dumps(incompatible), pr.content_hash(incompatible)))
        self.room.db.commit()
        for stored in (json.dumps(incompatible), "not JSON"):
            with self.subTest(stored_format=stored[:7]):
                self.room.db.execute("UPDATE portable_records_store SET record_json=?", (stored,))
                self.room.db.commit()
                before = [tuple(r) for r in self.room.db.execute(
                    "SELECT * FROM portable_records_store")]
                for operation in (list_records, export_bundle):
                    with self.assertRaisesRegex(ValueError, "^Stored portable records are incompatible; nothing returned$"):
                        operation(self.room, self.owner, "ops")
                self.assertEqual([tuple(r) for r in self.room.db.execute(
                    "SELECT * FROM portable_records_store")], before)


if __name__ == "__main__":
    unittest.main()
