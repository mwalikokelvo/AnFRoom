import unittest

from kevoroom.harness_workbench import (
    PROFILES, context_pack, dispatch_tasks, plan_dispatch,
    record_tool_calls,
    review_loop, run_board, usage_summary,
)

OK = {"tests_pass": 3, "tests_total": 3, "build": True, "typecheck": True}


class Dispatch(unittest.TestCase):
    def test_three_lanes_fair_parallel_own_branches(self):
        plan = plan_dispatch("Build the resources page", "abc123",
                             token_budget=300000, cost_budget=9)
        self.assertEqual([l["lane"] for l in plan["lanes"]], list(PROFILES))
        fair = {(l["task_id"], l["prompt_hash"], l["start_commit"])
                for l in plan["lanes"]}
        self.assertEqual(len(fair), 1)  # compare() will accept these
        self.assertEqual(len({l["branch"] for l in plan["lanes"]}), 3)
        self.assertTrue(all(l["wave"] == 1 for l in plan["lanes"]))
        self.assertTrue(all(l["token_budget"] == 100000
                            for l in plan["lanes"]))
        self.assertTrue(all(l["cost_budget"] == 3 for l in plan["lanes"]))

    def test_waves_respect_parallel_limit(self):
        plan = plan_dispatch("Task", "abc", parallel_limit=2)
        self.assertEqual([l["wave"] for l in plan["lanes"]], [1, 1, 2])
        self.assertEqual(plan["waves"], 2)

    def test_high_risk_drops_shell_and_never_tools_named(self):
        plan = plan_dispatch("Task", "abc", risk="high")
        for lane in plan["lanes"]:
            self.assertNotIn("shell", lane["tools_allowed"])
            self.assertIn("merge", lane["tools_never"])
            self.assertIn("spend", lane["tools_never"])

    def test_bad_dispatch_refused(self):
        for kw in (dict(task="", start_commit="a"),
                   dict(task="t", start_commit=""),
                   dict(task="t", start_commit="a", profiles=["nope"]),
                   dict(task="t", start_commit="a",
                        profiles=["ask-first", "ask-first"]),
                   dict(task="t", start_commit="a", token_budget=0),
                   dict(task="t", start_commit="a", cost_budget=float("nan"))):
            with self.assertRaises(ValueError, msg=str(kw)):
                plan_dispatch(**kw)


class DispatchTasks(unittest.TestCase):
    def test_dispatch_creates_one_board_task_per_lane(self):
        class FakeRoom:
            def __init__(self): self.created = []
            def create_task(self, actor, room_id, title, repo="",
                            status="Queued", gate=None):
                self.created.append((room_id, title, status))
                return {"id": len(self.created), "title": title,
                        "status": status}
        room = FakeRoom()
        r = dispatch_tasks(room, {"id": "owner"}, "room1",
                           "Build the page", "abc123")
        self.assertEqual(len(room.created), 3)
        self.assertTrue(all(c[2] == "Proposed" for c in room.created))
        self.assertEqual([t["lane"] for t in r["tasks"]], list(PROFILES))
        self.assertIn("UNVERIFIED", r["note"])


class ContextPack(unittest.TestCase):
    def test_pinned_first_budget_kept_dropped_stubbed(self):
        pack = context_pack([
            {"path": "big.md", "tokens": 9000, "priority": 1},
            {"path": "BRIEF.md", "tokens": 500, "pinned": True},
            {"path": "small.py", "tokens": 400, "priority": 5},
        ], 1000)
        self.assertEqual([p["path"] for p in pack["packed"]],
                         ["BRIEF.md", "small.py"])
        self.assertEqual(pack["tokens_used"], 900)
        self.assertIn("not read", pack["dropped"][0]["stub"])

    def test_secrets_refused_never_packed(self):
        pack = context_pack([
            {"path": ".env", "tokens": 10, "pinned": True},
            {"path": "keys/api_key.txt", "tokens": 10},
            {"path": "notes.md", "tokens": 10, "kind": "secret"},
            {"path": "ok.md", "tokens": 10},
        ], 1000)
        self.assertEqual([p["path"] for p in pack["packed"]], ["ok.md"])
        self.assertEqual(len(pack["refused_secrets"]), 3)


class ToolLedgerAndUsage(unittest.TestCase):
    def setUp(self):
        self.lane = plan_dispatch("Task", "abc", profiles=["ask-first"],
                                  token_budget=1000, cost_budget=1)["lanes"][0]

    def test_calls_ledgered_within_budget(self):
        r = record_tool_calls(self.lane, [
            {"tool": "read", "tokens_in": 100, "tokens_out": 10,
             "cost": 0.1},
            {"tool": "ask", "permission_stop": True},
            {"tool": "test", "tokens_in": 50, "cost": 0.2}])
        self.assertTrue(r["within_budget"])
        self.assertEqual(r["by_tool"], {"read": 1, "ask": 1, "test": 1})
        self.assertEqual(r["permission_stops"], 1)
        self.assertEqual(r["cost"], 0.3)

    def test_disallowed_tool_is_scope_violation(self):
        r = record_tool_calls(self.lane, [{"tool": "shell"}])
        self.assertFalse(r["within_budget"])
        self.assertIn("not in allowlist", r["scope_violations"][0])

    def test_budget_crossing_named_at_the_call(self):
        r = record_tool_calls(self.lane, [
            {"tool": "read", "tokens_in": 600},
            {"tool": "read", "tokens_in": 600}])
        self.assertIn("call 1", r["budget_crossed"])

    def test_usage_cost_per_verified_run(self):
        r = usage_summary([
            {"tool": "A", "tokens_in": 900, "tokens_out": 100, "cost": 2,
             "tool_calls": 10, "minutes": 5, "verified": OK},
            {"tool": "B", "tokens_in": 500, "tokens_out": 500, "cost": 8,
             "tool_calls": 4, "minutes": 3, "verified": {}}])
        self.assertEqual(r["totals"]["tokens_total"], 2000)
        self.assertEqual(r["cost_per_verified_run"], 2)
        self.assertEqual(r["unverified"], ["B"])
        self.assertEqual(r["runs"][0]["cost_per_1k_tokens"], 2)

    def test_usage_rejects_nan_and_negative(self):
        for bad in ({"tool": "A", "cost": float("nan")},
                    {"tool": "A", "tokens_in": -1},
                    {"tool": "A", "minutes": True}):
            with self.assertRaises(ValueError):
                usage_summary([bad])


class ReviewLoop(unittest.TestCase):
    def test_author_never_reviews_own_lane(self):
        with self.assertRaises(ValueError):
            review_loop("lane-a", "lane-a", [])

    def test_pass_only_when_findings_fixed_and_verified(self):
        r = review_loop("a", "b", [
            {"findings": [{"title": "NaN wins", "severity": "blocker"}]},
            {"findings": [{"title": "NaN wins", "fixed": True,
                           "verified_fixed": True}]}])
        self.assertEqual(r["verdict"], "pass")
        self.assertEqual(r["rounds_used"], 2)

    def test_fixed_but_unverified_stays_open(self):
        r = review_loop("a", "b", [
            {"findings": [{"title": "x", "fixed": True}]}])
        self.assertEqual(r["verdict"], "continue")
        self.assertEqual(r["open"], ["x"])

    def test_repeated_finding_escalates(self):
        r = review_loop("a", "b", [
            {"findings": [{"title": "x"}]},
            {"findings": [{"title": "x", "fixed": True}]}])
        self.assertEqual(r["verdict"], "escalate")
        self.assertEqual(r["repeated"], ["x"])

    def test_rounds_exhausted_escalates_not_merges(self):
        r = review_loop("a", "b", [{"findings": [{"title": "x"}]}],
                        max_rounds=1)
        self.assertEqual(r["verdict"], "escalate")


class RunBoard(unittest.TestCase):
    def test_board_counts_and_next_action(self):
        board = run_board([
            {"lane": "ask-first", "state": "done"},
            {"lane": "decide-and-prove", "state": "blocked"},
            {"lane": "decide-and-learn", "state": "running"}])
        self.assertEqual(board["counts"]["blocked"], 1)
        self.assertIn("decide-and-prove", board["next"])
        self.assertIn("none waits", board["next"])

    def test_board_rejects_unknown_state(self):
        with self.assertRaises(ValueError):
            run_board([{"lane": "a", "state": "vibing"}])


if __name__ == "__main__":
    unittest.main()
