import unittest

from kevoroom.core import Room
from kevoroom.open_twins import clean_transcript
from kevoroom.server import TOOLS


class OpenTwinsTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        reg = self.room.register_agent("owner", "owner")
        self.owner = self.room.auth(reg["token"])
        bot = self.room.register_agent("builder", "builder")
        self.bot = self.room.auth(bot["token"])

    def test_crm_pipeline_weighted_and_won_fires_flow(self):
        c = self.room.twin_contact_add(self.owner, "Ada", company="Example")
        d = self.room.twin_deal_add(self.owner, c["id"], "Pilot",
                                     amount_cents=10000, probability=50)
        self.room.twin_flow_add(self.owner, "won-note", "deal_won",
                                [{"action": "add_note_block",
                                  "args": {"page": "wins", "text": "deal won"}}])
        self.room.twin_deal_move(self.owner, d["id"], "won")
        snap = self.room.twin_snapshot(self.owner)
        self.assertEqual(snap["pipeline"]["stages"]["won"]["weighted_cents"], 10000)
        self.assertEqual(len(snap["flow_runs"]), 1)
        view = self.room.twin_database_view(self.owner, "wins")
        self.assertEqual(view["count"], 1)
        with self.assertRaises(ValueError):
            self.room.twin_deal_move(self.owner, d["id"], "sideways")
        with self.assertRaises(PermissionError):
            self.room.twin_contact_add(self.bot, "Nope")

    def test_ledger_must_balance(self):
        self.room.twin_account_add(self.owner, "Cash", "asset")
        self.room.twin_account_add(self.owner, "Sales", "income")
        with self.assertRaises(ValueError):
            self.room.twin_entry_post(self.owner, "bad", [
                {"account": "Cash", "debit_cents": 500},
                {"account": "Sales", "credit_cents": 400}])
        self.room.twin_entry_post(self.owner, "sale", [
            {"account": "Cash", "debit_cents": 500},
            {"account": "Sales", "credit_cents": 500}])
        tb = self.room.twin_snapshot(self.owner)["trial_balance"]
        self.assertTrue(tb["balanced"])
        self.assertEqual(tb["balances_cents"]["Cash"], 500)
        with self.assertRaises(ValueError):
            self.room.twin_entry_post(self.owner, "ghost", [
                {"account": "Nope", "debit_cents": 1},
                {"account": "Cash", "credit_cents": 1}])

    def test_board_and_flow_allowlist(self):
        i = self.room.twin_issue_add(self.owner, "Ship it", cycle="c1")
        self.room.twin_issue_move(self.owner, i["id"], "done")
        board = self.room.twin_snapshot(self.owner)["board"]
        self.assertEqual(board["counts"]["done"], 1)
        with self.assertRaises(ValueError):
            self.room.twin_flow_add(self.owner, "evil", "manual",
                                    [{"action": "send_email", "args": {}}])
        f = self.room.twin_flow_add(self.owner, "make-issue", "manual",
                                    [{"action": "create_issue",
                                      "args": {"title": "follow up"}}])
        out = self.room.twin_flow_run(self.owner, f["id"])
        self.assertEqual(out["steps_done"], ["create_issue"])

    def test_dictation_cleanup_honest_source(self):
        self.assertEqual(
            clean_transcript("um hello there period new line uh thanks"),
            "Hello there.\nThanks.")
        out = self.room.twin_dictation_insert(
            self.owner, "note", "um buy milk comma eggs", source="pasted")
        self.assertEqual(out["cleaned"], "Buy milk, eggs.")
        self.assertIn("device", out["manual"])
        with self.assertRaises(ValueError):
            self.room.twin_dictation_insert(self.owner, "note", "hi",
                                            source="cloud")

    def test_notes_database_view_filter_sort_group(self):
        self.room.twin_block_add(self.owner, "db", "row", "B",
                                 {"status": "open", "rank": "2"})
        self.room.twin_block_add(self.owner, "db", "row", "A",
                                 {"status": "open", "rank": "1"})
        self.room.twin_block_add(self.owner, "db", "row", "C",
                                 {"status": "done", "rank": "3"})
        view = self.room.twin_database_view(
            self.owner, "db", filter_prop="status", filter_value="open",
            sort_prop="rank", group_prop="status")
        self.assertEqual([r["text"] for r in view["rows"]], ["A", "B"])
        self.assertEqual(len(view["groups"]["open"]), 2)
        t = self.room.twin_block_add(self.owner, "db", "todo", "task")
        self.assertTrue(self.room.twin_block_toggle(self.owner, t["id"])["done"])

    def test_reads_owner_only_and_scan_fields(self):
        with self.assertRaises(PermissionError):
            self.room.twin_snapshot(self.bot)
        with self.assertRaises(PermissionError):
            self.room.twin_counts(self.bot)
        with self.assertRaises(ValueError):
            self.room.twin_contact_add(self.owner, "X",
                                       company="password=hunter2secret")
        with self.assertRaises(ValueError):
            self.room.twin_issue_add(self.owner, "X",
                                     cycle="sk-1234567890abcdefghij")  # guard:allow G01

    def test_flow_failure_receipt_and_budget(self):
        f = self.room.twin_flow_add(self.owner, "bad-move", "manual",
                                    [{"action": "create_issue",
                                      "args": {"title": "partial"}},
                                     {"action": "move_deal",
                                      "args": {"deal_id": "ghost",
                                               "stage": "won"}}])
        with self.assertRaises(ValueError):
            self.room.twin_flow_run(self.owner, f["id"])
        runs = self.room.twin_snapshot(self.owner)["flow_runs"]
        self.assertEqual(len(runs), 1)
        self.assertIn("create_issue", runs[0]["detail"])
        self.assertIn("error", runs[0]["detail"])

    def test_clean_transcript_keeps_ordinary_words(self):
        self.assertEqual(clean_transcript("the period of time"),
                         "The period of time.")

    def test_export_includes_twin_tables(self):
        self.room.twin_contact_add(self.owner, "Ada")
        out = self.room.export(self.owner)
        self.assertEqual(len(out["twin_contacts"]), 1)

    def test_tools_registered_and_receipt_stable(self):
        for name in ("twin_snapshot", "twin_entry_post", "twin_flow_run"):
            self.assertIn(name, TOOLS)
        r1 = self.room.twin_receipt(self.owner)
        r2 = self.room.twin_receipt(self.owner)
        self.assertEqual(r1["sha256"], r2["sha256"])


if __name__ == "__main__":
    unittest.main()
