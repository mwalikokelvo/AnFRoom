import unittest

from kevoroom.core import Room
from kevoroom.server import TOOLS


class TipLedgerTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        reg = self.room.register_agent("owner", "owner")
        self.owner = self.room.auth(reg["token"])
        bot = self.room.register_agent("builder", "builder")
        self.bot = self.room.auth(bot["token"])

    def test_everything_free_tip_changes_nothing(self):
        before = self.room.tip_features(self.owner)
        self.assertEqual(before["locked_count"], 0)
        self.assertGreater(before["free_count"], 0)
        self.assertFalse(before["tip_changes_access"])
        for f in before["features"]:
            for tipped in (False, True):
                out = self.room.tip_check_access(
                    self.owner, f["name"], has_tipped=tipped)
                self.assertTrue(out["allowed"])
        self.room.tip_add(self.owner, 500, supporter="Ada",
                          occurred="2026-12-27", thanks_opt_in=True)
        after = self.room.tip_features(self.owner)
        self.assertEqual(before["features"], after["features"])

    def test_locked_entitlement_refused_every_shape(self):
        for kwargs in ({"access": "paid"}, {"access": "premium"},
                       {"requires_tip": True}, {"price_cents": 500},
                       {"access": "free", "price_cents": 1}):
            with self.assertRaises(ValueError):
                self.room.tip_entitlement_create(
                    self.owner, "secret_feature", **kwargs)
        out = self.room.tip_entitlement_create(
            self.owner, "new_desk", "New desk")
        self.assertEqual(out["access"], "free")
        with self.assertRaises(ValueError):
            self.room.tip_entitlement_create(self.owner, "new_desk")

    def test_duplicate_tip_deduped_conflict_refused(self):
        a = self.room.tip_add(self.owner, 500, source="kofi",
                              external_ref="ref-1", occurred="2026-12-27")
        b = self.room.tip_add(self.owner, 500, source="kofi",
                              external_ref="ref-1", occurred="2026-12-27")
        self.assertFalse(a["deduped"]); self.assertTrue(b["deduped"])
        self.assertEqual(a["id"], b["id"])
        snap = self.room.tip_snapshot(self.owner)
        self.assertEqual(snap["totals_cents"], {"USD": 500})
        with self.assertRaises(ValueError):
            self.room.tip_add(self.owner, 900, source="kofi",
                              external_ref="ref-1", occurred="2026-12-27")
        self.assertEqual(
            self.room.tip_snapshot(self.owner)["totals_cents"],
            {"USD": 500})

    def test_csv_import_dedupe_and_junk_refused_atomically(self):
        csv_text = ("occurred,supporter,amount_cents,currency,source,"
                    "external_ref,note,thanks_opt_in\n"
                    "2026-12-27,Ada,500,USD,kofi,r1,thanks,true\n"
                    "2026-12-27,Ada,500,USD,kofi,r1,thanks,true\n"
                    "2026-12-26,,700,USD,manual,,anon,false\n")
        out = self.room.tip_import_csv(self.owner, csv_text)
        self.assertEqual((out["added"], out["deduped"]), (2, 1))
        junk = [
            "occurred,amount_cents\n2026-12-27,5.00\n",
            "occurred,amount_cents\n2026-12-27,-500\n",
            "occurred,amount_cents\nnot-a-date,500\n",
            "occurred,amount_cents,evil\n2026-12-27,500,x\n",
            "amount_cents\n500\n",
            "occurred,amount_cents\n2026-12-27,500,extra\n",
            "occurred,amount_cents,thanks_opt_in\n2026-12-27,500,maybe\n",
            "occurred,amount_cents\n2026-12-27,500\n2026-13-01,500\n",
            "occurred,amount_cents,amount_cents\n2026-12-27,500,900\n",
        ]
        for text in junk:
            with self.assertRaises(ValueError):
                self.room.tip_import_csv(self.owner, text)
        # Atomic: the valid first row of the last junk file never landed.
        self.assertEqual(
            self.room.tip_snapshot(self.owner)["totals_cents"],
            {"USD": 1200})

    def test_thanks_opt_in_only_and_export_safe(self):
        self.room.tip_add(self.owner, 500, supporter="Ada",
                          occurred="2026-12-27", thanks_opt_in=True)
        self.room.tip_add(self.owner, 500, supporter="Quiet",
                          occurred="2026-12-27", thanks_opt_in=False)
        self.room.tip_add(self.owner, 500, supporter="=2+2",
                          occurred="2026-12-27", thanks_opt_in=True)
        names = [s["supporter"]
                 for s in self.room.tip_thanks(self.owner)["supporters"]]
        self.assertEqual(names, ["=2+2", "Ada"])
        exported = self.room.tip_export_csv(self.owner)["csv"]
        self.assertIn("'=2+2", exported)
        self.assertNotIn("\n2026-12-27,=2+2", exported)

    def test_owner_only_secret_scan_and_honest_jar(self):
        with self.assertRaises(PermissionError):
            self.room.tip_snapshot(self.bot)
        with self.assertRaises(PermissionError):
            self.room.tip_add(self.bot, 500)
        with self.assertRaises(ValueError):
            self.room.tip_add(self.owner, 500,
                              note="password=<redacted>")
        with self.assertRaises(ValueError):
            self.room.tip_add(self.owner, True)
        with self.assertRaises(ValueError):
            self.room.tip_add(self.owner, 0)
        jar = self.room.tip_snapshot(self.owner)["tip_jar"]
        self.assertTrue(jar["external"])
        self.assertFalse(jar["in_app_payment"])
        self.assertIn("unlocks nothing", jar["label"])

    def test_receipt_export_and_tools(self):
        self.room.tip_add(self.owner, 500, occurred="2026-12-27")
        r1 = self.room.tip_receipt(self.owner)
        r2 = self.room.tip_receipt(self.owner)
        self.assertEqual(r1["sha256"], r2["sha256"])
        self.assertEqual(r1["locked_count"], 0)
        out = self.room.export(self.owner)
        self.assertEqual(len(out["tip_records"]), 1)
        self.assertTrue(all(f["access"] == "free"
                            for f in out["tip_features"]))
        for name in ("tip_snapshot", "tip_add", "tip_import_csv",
                     "tip_entitlement_create", "tip_check_access"):
            self.assertIn(name, TOOLS)


if __name__ == "__main__":
    unittest.main()
