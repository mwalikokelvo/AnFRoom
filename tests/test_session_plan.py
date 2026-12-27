import os
import shlex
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
                         present_repos=REPOS, host_always_on=True)
        self.assertEqual(p["warnings"], [])
        self.assertEqual(p["start_argv"][:3], ["ssh", "-t", "church"])
        self.assertEqual(p["attach_argv"][:3], ["ssh", "-t", "church"])
        joined = " ".join(p["start_argv"])
        self.assertIn("tmux", joined)
        self.assertIn("proj-nsn", joined)
        self.assertIn("/rename NSN", p["in_session_steps"])
        self.assertIn("/remote-control", p["in_session_steps"])
        self.assertEqual(len(p["pull_first"]), 4)
        self.assertTrue(p["audit"]["persistent"])
        self.assertIn("mobile app", p["steer_from"])

    def test_remote_start_allocates_terminal_without_optional_arguments(self):
        p = plan_session("X", "/w", [], host="church")
        self.assertEqual(p["start_argv"][:3], ["ssh", "-t", "church"])
        self.assertEqual(p["attach_argv"][:3], ["ssh", "-t", "church"])

    def test_host_names_are_not_uptime_evidence(self):
        for host in ("localhost", "127.0.0.1", "church"):
            p = plan_session("X", "/w", [], host=host)
            self.assertFalse(p["audit"]["persistent"])
            with self.subTest(host=host):
                self.assertTrue(any("uptime unknown" in r for r in p["audit"]["risks"]))
        p = plan_session("X", "/w", [], host="church", host_always_on=False)
        self.assertFalse(p["audit"]["persistent"])
        self.assertTrue(any("not always-on" in r for r in p["audit"]["risks"]))
        with self.assertRaises(ValueError):
            plan_session("X", "/w", [], host_always_on="yes")

    def test_pull_paths_are_single_argument(self):
        p = plan_session("X", "/home/u/My Projects", ["repo ;name", "x'y"])
        for command, repo in zip(p["pull_first"], ["repo ;name", "x'y"]):
            self.assertEqual(shlex.split(command), ["git", "-C", "/home/u/My Projects/" + repo, "pull", "--ff-only"])
        p = plan_session("X", "/", ["repo"])
        self.assertEqual(shlex.split(p["pull_first"][0])[2], "/repo")

    def test_host_must_be_string(self):
        for host in (42, True, None, ["church"], "-oProxyCommand"):
            with self.subTest(host=host):
                with self.assertRaises(ValueError):
                    plan_session("X", "/w", [], host=host)

    def test_relative_workspace_start_is_path_not_option(self):
        p = plan_session("X", "-workspace", [])
        self.assertEqual(shlex.split(p["start_argv"][-1])[:2],
                         ["cd", "./-workspace"])
        p = plan_session("X", "normal workspace", [])
        self.assertEqual(shlex.split(p["start_argv"][-1])[:2],
                         ["cd", "normal workspace"])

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

    def test_same_project_different_or_unknown_host_is_not_resume(self):
        p1 = plan_session("X", "/w", [], host="host-a")
        p2 = plan_session("X", "/w", [], host="host-b")
        self.assertFalse(register_orchestrator([p1], p2)[0])
        legacy = dict(p1)
        del legacy["host"]
        self.assertFalse(register_orchestrator([legacy], p1)[0])

    def test_recents_legacy_missing_host_is_unknown(self):
        p1 = plan_session("NSN", "/w", REPOS, host="church")
        self.assertEqual(recents([p1])[0]["host"], "church")
        legacy = dict(p1)
        del legacy["host"]
        self.assertEqual(recents([legacy])[0]["host"], "unknown")

    def test_recents_dedupes_by_project(self):
        p1 = plan_session("NSN", "/w", REPOS, host="church")
        rows = recents([p1, p1])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["tmux"], "proj-nsn")


if __name__ == "__main__":
    unittest.main()
