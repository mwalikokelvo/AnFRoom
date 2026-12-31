import json, os, tempfile, unittest
from kevoroom.core import Room
from kevoroom.folder_agent import (inject_agents, lint_folder,
                                   template_files, write_template)
from kevoroom.server import dispatch
from kevoroom.tool_allowlist import guard_tool_call

FAKE_SECRET = "ghp_" + "A" * 36  # synthetic, shaped like a token, not real


class FolderAgent(unittest.TestCase):
    def test_template_writes_and_lints_clean(self):
        with tempfile.TemporaryDirectory() as root:
            out = write_template(os.path.join(root, "agent"), "Research",
                                 "Track sources.")
            self.assertTrue(out["ok"], out["lint"])
            self.assertIn("AGENTS.md", out["written"])
            self.assertIn("MAP.md", out["written"])
            self.assertTrue(any(w.endswith("CONTEXT.md")
                                for w in out["written"]))

    def test_write_refuses_overwrite_and_symlink_root(self):
        with tempfile.TemporaryDirectory() as root:
            write_template(root, "A")
            with self.assertRaises(ValueError):
                write_template(root, "A")
            link = os.path.join(root, "link")
            os.symlink(root, link)
            with self.assertRaises(ValueError):
                write_template(link, "B")

    def test_lint_catches_missing_agents_broken_link_and_secret(self):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "notes.md"), "w") as fh:
                fh.write(f"see [gone](missing.md)\nkey {FAKE_SECRET}\n")
            receipt = lint_folder(root)
            self.assertFalse(receipt["ok"])
            kinds = {e["kind"] for e in receipt["errors"]}
            self.assertIn("missing_agents_md", kinds)
            self.assertIn("broken_link", kinds)
            self.assertIn("secret_like", kinds)
            self.assertNotIn(FAKE_SECRET, json.dumps(receipt))

    def test_lint_missing_folder_and_escaping_link(self):
        self.assertFalse(lint_folder("/nonexistent-xyz")["ok"])
        with tempfile.TemporaryDirectory() as root:
            write_template(root, "A")
            with open(os.path.join(root, "escape.md"), "w") as fh:
                fh.write("[out](../outside.md)\n")
            kinds = {e["kind"] for e in lint_folder(root)["errors"]}
            self.assertIn("link_escapes_folder", kinds)

    def test_inject_is_idempotent_and_replaces(self):
        once = inject_agents("# Mine\n\nkeep me\n", "A", "Job one.")
        twice = inject_agents(once, "A", "Job two.")
        self.assertEqual(twice.count("folder-agent:begin"), 1)
        self.assertIn("keep me", twice)
        self.assertIn("Job two.", twice)
        self.assertNotIn("Job one.", twice)
        with self.assertRaises(ValueError):
            inject_agents("<!-- folder-agent:begin -->\nno end\n", "A")

    def test_write_refuses_symlinked_shelf_and_inject_secret(self):
        with tempfile.TemporaryDirectory() as root, \
                tempfile.TemporaryDirectory() as outside:
            os.symlink(outside, os.path.join(root, "inbox"))
            with self.assertRaises(ValueError):
                write_template(root, "A")
            self.assertEqual(os.listdir(outside), [])
        with self.assertRaises(ValueError):
            inject_agents("# Mine\n", "A", purpose=f"use {FAKE_SECRET}")

    def test_template_rejects_traversal_and_secret_purpose(self):
        with self.assertRaises(ValueError):
            template_files("../evil")
        with self.assertRaises(ValueError):
            template_files("A", purpose=f"use {FAKE_SECRET}")
        with self.assertRaises(ValueError):
            template_files("A", shelves=["../evil"])


class ToolAllowlist(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner = self.room.register_agent("owner", "owner")
        self.actor = self.room.auth(self.owner["token"])
        self.agent = self.room.register_agent("Partner")
        self.agent_actor = self.room.auth(self.agent["token"])

    def test_pinned_member_blocked_before_dispatch_and_audited(self):
        self.room.tool_allowlist_set(self.actor, self.agent["agent_id"], ["whoami"])
        # allowlisted/liveness works through real dispatch
        out = dispatch(self.room, self.agent["token"], "whoami", {})
        self.assertEqual(out["name"], "Partner")
        # non-allowlisted is denied before it runs
        with self.assertRaises(PermissionError):
            dispatch(self.room, self.agent["token"], "dashboard", {})
        audit = self.room.tool_call_audit(self.actor, self.agent["agent_id"])
        decisions = {(a["tool"], a["decision"]) for a in audit}
        self.assertIn(("dashboard", "deny"), decisions)
        self.assertIn(("whoami", "allow"), decisions)

    def test_guard_never_invokes_fn_on_deny(self):
        self.room.tool_allowlist_set(self.actor, self.agent["agent_id"], [])
        calls = []
        with self.assertRaises(PermissionError):
            guard_tool_call(self.room, self.agent_actor, "post",
                            lambda: calls.append(1))
        self.assertEqual(calls, [])
        out = guard_tool_call(self.room, self.agent_actor, "heartbeat",
                              lambda: "alive")
        self.assertEqual(out, "alive")

    def test_unpinned_and_owner_and_clear(self):
        self.assertTrue(self.room.tool_call_check(
            self.agent_actor, "dashboard")["allowed"])
        with self.assertRaises(ValueError):
            self.room.tool_allowlist_set(self.actor, self.owner["agent_id"], [])
        with self.assertRaises(PermissionError):
            self.room.tool_allowlist_set(self.agent_actor, self.agent["agent_id"], [])
        self.room.tool_allowlist_set(self.actor, self.agent["agent_id"], ["post"])
        self.assertEqual(len(self.room.tool_allowlist_list(self.actor)), 1)
        self.room.tool_allowlist_clear(self.actor, self.agent["agent_id"])
        self.assertEqual(self.room.tool_allowlist_list(self.actor), [])
        self.assertTrue(self.room.tool_call_check(
            self.agent_actor, "dashboard")["allowed"])

    def test_bad_tool_names_rejected(self):
        with self.assertRaises(ValueError):
            self.room.tool_allowlist_set(self.actor, self.agent["agent_id"],
                                         ["rm -rf"])
        with self.assertRaises(ValueError):
            self.room.tool_call_check(self.agent_actor, "../post")


class PromptLibrary(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner = self.room.register_agent("owner", "owner")
        self.actor = self.room.auth(self.owner["token"])
        self.agent = self.room.register_agent("Partner")
        self.agent_actor = self.room.auth(self.agent["token"])
        self.room.prompt_library_create(
            self.actor, "review-ask", "Review ask",
            "Review {{target}} for {{focus:correctness}}; reply {{style:short}}.",
            ["review"])

    def test_crud_and_member_read_fill(self):
        entry = self.room.prompt_library_get(self.agent_actor, "review-ask")
        self.assertEqual([s["name"] for s in entry["swap_ins"]],
                         ["target", "focus", "style"])
        out = self.room.prompt_library_fill(
            self.agent_actor, "review-ask", {"target": "PR 12"})
        self.assertEqual(out["text"],
                         "Review PR 12 for correctness; reply short.")
        self.assertEqual(out["filled_from_default"], ["focus", "style"])
        with self.assertRaises(PermissionError):
            self.room.prompt_library_create(self.agent_actor, "x-y", "X", "body")
        self.room.prompt_library_update(self.actor, "review-ask",
                                        title="Review ask v2")
        self.assertEqual(self.room.prompt_library_get(
            self.actor, "review-ask")["title"], "Review ask v2")
        self.room.prompt_library_delete(self.actor, "review-ask")
        with self.assertRaises(ValueError):
            self.room.prompt_library_get(self.actor, "review-ask")

    def test_fill_errors_are_loud(self):
        with self.assertRaises(ValueError):  # missing required
            self.room.prompt_library_fill(self.actor, "review-ask", {})
        with self.assertRaises(ValueError):  # unknown swap-in
            self.room.prompt_library_fill(self.actor, "review-ask",
                                          {"target": "x", "nope": "y"})
        with self.assertRaises(ValueError):  # secret value refused
            self.room.prompt_library_fill(self.actor, "review-ask",
                                          {"target": FAKE_SECRET})

    def test_write_validation(self):
        with self.assertRaises(ValueError):  # duplicate slug
            self.room.prompt_library_create(self.actor, "review-ask", "T", "b")
        with self.assertRaises(ValueError):  # unclosed swap-in
            self.room.prompt_library_create(self.actor, "bad-one", "T",
                                            "hi {{name")
        with self.assertRaises(ValueError):  # conflicting defaults
            self.room.prompt_library_create(
                self.actor, "bad-two", "T", "{{a:1}} {{a:2}}")
        with self.assertRaises(ValueError):  # secret in body
            self.room.prompt_library_create(self.actor, "bad-three", "T",
                                            f"use {FAKE_SECRET}")

    def test_export_import_roundtrip_and_seed(self):
        exported = self.room.prompt_library_export(self.actor)
        other = Room(":memory:")
        o = other.register_agent("owner", "owner")
        oa = other.auth(o["token"])
        out = other.prompt_library_import(oa, exported["text"])
        self.assertEqual(out["created"], ["review-ask"])
        again = other.prompt_library_import(oa, exported["text"])
        self.assertEqual(again["skipped_existing"], ["review-ask"])
        md = self.room.prompt_library_export(self.actor, fmt="markdown")
        self.assertIn("{{target}}", md["text"])
        seeded = self.room.prompt_library_seed(self.actor)
        self.assertEqual(len(seeded["created"]), 2)
        self.assertEqual(self.room.prompt_library_seed(self.actor)["created"],
                         [])

    def test_dispatch_roundtrip(self):
        out = dispatch(self.room, self.agent["token"], "prompt_library_fill",
                       {"slug": "review-ask", "values": {"target": "diff"}})
        self.assertIn("Review diff", out["text"])


if __name__ == "__main__":
    unittest.main()
