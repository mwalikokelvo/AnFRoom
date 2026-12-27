import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

try:
    from kevoroom.session_plan import (
        audit_session, plan_session, recents, register_orchestrator,
        session_names, slugify)
except ImportError:  # synthetic local run before packaging
    from session_plan import (  # noqa
        audit_session, plan_session, recents, register_orchestrator,
        session_names, slugify)

REPOS = ["AnF", "AnFBooks", "AnFSpanish", "KevoRoom"]


class Names(unittest.TestCase):
    def test_slug_and_names(self):
        self.assertEqual(slugify("Next Shift Nursing!"),
                         "next-shift-nursing")
        n = session_names("NSN")
        self.assertEqual(n["tmux"], "proj-nsn")
        self.assertEqual(n["label"], "NSN")


class Plan(unittest.TestCase):
    def test_full_plan_remote_host(self):
        p = plan_session("NSN", "/home/u/studio", REPOS,
                         host="church", agent="claude",
                         present_repos=REPOS)
        self.assertEqual(p["warnings"], [])
        self.assertEqual(p["start_argv"][:2], ["ssh", "church"])
        joined = " ".join(p["start_argv"])
        self.assertIn("tmux", joined)
        self.assertIn("proj-nsn", joined)
        self.assertIn("/rename NSN", p["in_session_steps"])
        self.assertIn("/remote-control", p["in_session_steps"])
        self.assertEqual(len(p["pull_first"]), 4)
        self.assertTrue(p["audit"]["persistent"])
        self.assertIn("mobile app", p["steer_from"])

    def test_repo_root_start_flagged_not_blocked(self):
        p = plan_session("AnF", "/home/u/studio/AnF", REPOS)
        self.assertTrue(any("universal" in w for w in p["warnings"]))
        self.assertTrue(p["start_argv"])

    def test_missing_repos_named_and_skipped_in_pull(self):
        p = plan_session("X", "/w", REPOS, present_repos=["AnF"])
        self.assertEqual(p["missing_repos"],
                         ["AnFBooks", "AnFSpanish", "KevoRoom"])
        self.assertEqual(len(p["pull_first"]), 1)

    def test_codex_and_generic_steps(self):
        p = plan_session("X", "/w", [], agent="codex")
        self.assertTrue(any("Codex" in s for s in p["in_session_steps"]))
        with self.assertRaises(ValueError):
            plan_session("X", "/w", [], agent="nope")


class Audit(unittest.TestCase):
    def test_desktop_started_at_risk(self):
        a = audit_session("desktop-app", in_tmux=False,
                          host_always_on=True)
        self.assertFalse(a["persistent"])
        self.assertTrue(any("desktop" in r for r in a["risks"]))

    def test_tmux_cli_always_on_persistent(self):
        a = audit_session("tmux-cli", in_tmux=True, host_always_on=True)
        self.assertEqual(a, {"persistent": True,
                             "verdict": "persistent", "risks": []})


class Registry(unittest.TestCase):
    def test_one_orchestrator_per_project(self):
        p1 = plan_session("NSN", "/w", REPOS, host="church")
        ok, why = register_orchestrator([], p1)
        self.assertTrue(ok)
        ok, why = register_orchestrator([p1], p1)
        self.assertTrue(ok)
        self.assertIn("resume", why)
        other = dict(p1, names=dict(p1["names"], tmux="proj-other"))
        ok, why = register_orchestrator([p1], other)
        self.assertFalse(ok)
        self.assertIn("already has orchestrator", why)

    def test_recents_dedupes_by_project(self):
        p1 = plan_session("NSN", "/w", REPOS, host="church")
        rows = recents([p1, p1])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["tmux"], "proj-nsn")


if __name__ == "__main__":
    unittest.main()
