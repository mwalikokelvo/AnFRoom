"""Functioning-honesty proof for #118/#122/#123/#119 wiring.

Each slice must do its stated work through dispatch, not only in its
own unit tests: mission dispatch creates room tasks, edit approval is
owner-decided and consumed once, sessions persist with receipts, and
partner-run events land in replay.
"""
import unittest

from kevoroom import edit_gate, orchestration, partner_runs, replay
from kevoroom.core import Room
from kevoroom.server import TOOLS, dispatch
from kevoroom.session_tree import SessionTree

TEAM = [{"role": "coder", "agent": "builder", "model": "model-b"},
        {"role": "reviewer", "agent": "critic", "model": "model-c"}]


class PartnerRunsTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.owner_reg = self.room.register_agent("owner", "owner")
        self.owner = self.room.auth(self.owner_reg["token"])
        self.builder_reg = self.room.register_agent(
            "builder", "builder", ["read", "post", "claim"])
        self.builder = self.room.auth(self.builder_reg["token"])
        self.critic_reg = self.room.register_agent(
            "critic", "builder", ["read", "post", "claim", "verify"])
        self.critic = self.room.auth(self.critic_reg["token"])
        self.room.create_room(self.owner, "ops")
        self.room.add_member(self.owner, "ops",
                             self.builder_reg["agent_id"])
        self.room.add_member(self.owner, "ops",
                             self.critic_reg["agent_id"])

    def dispatch(self, reg, method, args):
        return dispatch(self.room, reg["token"], method, args)

    # -- #118 mission dispatch -------------------------------------
    def test_mission_dispatch_creates_room_tasks_and_resumes(self):
        m = self.dispatch(self.owner_reg, "mission_create", {
            "room": "ops", "job": "ship the slice",
            "asking_thread": "thread-42", "team": TEAM})
        self.assertEqual(m["receipt"]["room_tasks_created"], 2)
        self.assertIn("missing", m["receipt"]["gate"])
        self.assertTrue(all(t["room_task_status"] == "Proposed"
                            for t in m["tasks"]))
        self.assertEqual(m["state"]["next_task"],
                         m["mission_id"] + ":coder")
        # Reviewer cannot complete before the coder (dependency order).
        with self.assertRaises(ValueError):
            partner_runs.mission_event(
                self.room, self.critic, m["mission_id"],
                "task_completed", role="reviewer")
        # Assigned partner records their own outcome.
        m = partner_runs.mission_event(
            self.room, self.builder, m["mission_id"],
            "task_completed", role="coder")
        self.assertEqual(m["state"]["next_task"],
                         m["mission_id"] + ":reviewer")
        m = partner_runs.mission_event(
            self.room, self.owner, m["mission_id"], "mission_paused")
        self.assertEqual(m["state"]["status"], "paused")
        m = partner_runs.mission_event(
            self.room, self.owner, m["mission_id"], "mission_resumed")
        self.assertEqual(m["state"]["status"], "running")
        # Events recorded into replay (#119 auto-record).
        view = replay.view(self.room, self.owner, m["recording_id"])
        states = [e["state"] for e in view["events"]]
        self.assertEqual(states, ["queued", "queued", "done"])
        listed = self.dispatch(self.owner_reg, "mission_list",
                               {"room": "ops"})
        self.assertEqual(len(listed["missions"]), 1)

    def test_mission_refuses_phantom_team_and_secret_values(self):
        with self.assertRaisesRegex(ValueError, "not a registered"):
            partner_runs.mission_create(
                self.room, self.owner, "ops", "job", "t",
                [{"role": "coder", "agent": "ghost", "model": "m1"},
                 {"role": "reviewer", "agent": "critic",
                  "model": "model-c"}])
        with self.assertRaisesRegex(ValueError, "secret-shaped value"):
            orchestration.plan_mission(
                "job", "t", TEAM,
                learned_rules=["use sk-" + "a" * 20])
        a = orchestration.plan_mission("j", "t", TEAM,
                                       learned_rules=["one"])
        b = orchestration.plan_mission("j", "t", TEAM,
                                       learned_rules=["two"])
        self.assertNotEqual(a["mission_id"], b["mission_id"])
        with self.assertRaises(ValueError):
            orchestration.plan_mission("j", "t", ["coder"])
        with self.assertRaisesRegex(ValueError, "quota"):
            orchestration.plan_mission(
                "j", "t", TEAM,
                routine={"interval_minutes": 5, "window_minutes": 480,
                         "quota_per_window": 3})

    # -- #122 edit gate ---------------------------------------------
    def test_edit_gate_owner_decides_consumed_exactly_once(self):
        read = self.dispatch(self.builder_reg, "edit_gate_request", {
            "room": "ops", "tool": "read_file", "summary": "look"})
        self.assertEqual(read["decision"], "allow")
        self.assertIsNone(read["request_id"])
        req = self.dispatch(self.builder_reg, "edit_gate_request", {
            "room": "ops", "tool": "edit_file",
            "summary": "patch core.py"})
        self.assertEqual(req["decision"], "ask")
        self.assertEqual(req["status"], "pending")
        # Requester (or any partner) cannot approve; only the owner.
        with self.assertRaises(PermissionError):
            partner_runs.edit_gate_decide(
                self.room, self.builder, req["request_id"], True)
        with self.assertRaises(PermissionError):
            partner_runs.edit_gate_consume(
                self.room, self.builder, req["request_id"],
                "edit_file", "patch core.py")
        decided = self.dispatch(self.owner_reg, "edit_gate_decide", {
            "request_id": req["request_id"], "approve": True})
        self.assertEqual(decided["status"], "approved")
        # Approval covers exactly what was shown.
        with self.assertRaises(PermissionError):
            partner_runs.edit_gate_consume(
                self.room, self.builder, req["request_id"],
                "shell", "rm everything")
        out = self.dispatch(self.builder_reg, "edit_gate_consume", {
            "request_id": req["request_id"], "tool": "edit_file",
            "summary": "patch core.py"})
        self.assertEqual(out["decision"], "allow")
        with self.assertRaises(PermissionError):
            partner_runs.edit_gate_consume(
                self.room, self.builder, req["request_id"],
                "edit_file", "patch core.py")

    def test_edit_gate_helpers_do_not_leak(self):
        env = edit_gate.clean_env({
            "PATH": "/bin", "DATABASE_URL": "postgres://u:p@h/db",
            "GITHUB_PAT": "x", "SESSION_ID": "y",
            "NOTE": "sk-" + "a" * 20})
        self.assertEqual(env, {"PATH": "/bin"})
        with self.assertRaises(ValueError):
            edit_gate.validate_provider(
                "https://user:pass@example.com/v1", "m")
        self.assertIsNone(edit_gate.safe_top_up(
            "https://evil.example/x", allowed_host="evil.example"))
        err = edit_gate.payment_error(
            {"error": {"message": "token=abcdefgh12345678"}})
        self.assertNotIn("abcdefgh", err["message"])
        self.assertEqual(edit_gate.decide("apply_patch")["decision"],
                         "ask")
        self.assertFalse(edit_gate.body_ok("12"))

    # -- #123 session receipts ---------------------------------------
    def test_session_persists_branches_compacts_and_receipts(self):
        s = self.dispatch(self.owner_reg, "session_create", {
            "room": "ops", "title": "run", "first_message": "plan it"})
        sid, root = s["session_id"], s["head"]
        s = partner_runs.session_append(
            self.room, self.owner, sid, root, "draft",
            role="assistant", provider="partner-a")
        draft = s["head"]
        # Branch under the root; original branch untouched.
        s = partner_runs.session_append(
            self.room, self.owner, sid, root, "plan B",
            role="assistant", provider="partner-b")
        self.assertEqual(sorted(s["heads"]), sorted([draft, s["head"]]))
        partner_runs.session_queue(self.room, self.owner, sid,
                                   "follow_up", "now write notes")
        partner_runs.session_queue(self.room, self.owner, sid,
                                   "steer", "shorter, please")
        s = self.dispatch(self.owner_reg, "session_run_faux", {
            "session_id": sid, "head_id": draft,
            "replies": ["short plan", "notes written"]})
        self.assertEqual(s["status"], "done")
        self.assertTrue(s["dry_run"])
        self.assertEqual([e["type"] for e in s["events"]],
                         ["steer_applied", "turn_start",
                          "message_appended", "follow_up_applied",
                          "turn_start", "message_appended"])
        receipt = self.dispatch(self.owner_reg, "session_receipt",
                                {"session_id": sid})
        self.assertEqual(len(receipt["receipt"]["sha256"]), 64)
        s = partner_runs.session_compact(
            self.room, self.owner, sid, "planned and noted",
            keep_last=1)
        self.assertEqual(s["context"][0]["kind"], "compaction")
        # Persisted: a fresh read sees the same receipt head.
        again = partner_runs.session_get(self.room, self.owner, sid)
        self.assertEqual(again["head"], s["head"])
        # Another partner cannot read the owner's session.
        with self.assertRaises(PermissionError):
            partner_runs.session_get(self.room, self.builder, sid)

    def test_session_nodes_immutable_and_faux_exhaustion_honest(self):
        tree = SessionTree()
        root = tree.append(None, "message", "hi")
        with self.assertRaises(AttributeError):
            root.text = "tampered"
        with self.assertRaises(TypeError):
            root.meta["x"] = 1
        s = partner_runs.session_create(
            self.room, self.owner, "ops", "dry", "start")
        s = partner_runs.session_run_faux(
            self.room, self.owner, s["session_id"], ["only reply"],
            max_turns=1)
        self.assertEqual(s["status"], "done")
        partner_runs.session_queue(self.room, self.owner,
                                   s["session_id"], "follow_up", "more")
        s = partner_runs.session_run_faux(
            self.room, self.owner, s["session_id"], ["second"],
            max_turns=1)
        self.assertEqual(s["status"], "stopped")
        self.assertIn("max_turns", s["error"])

    # -- #119 replay fixes -------------------------------------------
    def test_replay_blueprint_apply_honours_states_and_depths(self):
        rid = replay.start_recording(self.room, self.owner,
                                     "run")["recording_id"]
        replay.record_event(self.room, self.owner, rid,
                            "task/t1", "working")
        replay.record_event(self.room, self.owner, rid,
                            "task/t1/sub", "failed")
        replay.record_event(self.room, self.owner, rid,
                            "tool/gh", "failed")
        bp = {"kind": "kevoroom-replay-blueprint", "version": 1,
              "timeline": "seq",
              "lanes": [{"kind": "task", "depth": 1}],
              "states": ["failed"], "preset": None, "window": None}
        view = replay.apply_blueprint(self.room, self.owner, rid, bp)
        self.assertEqual(view["events"], [])  # depth+state both filter
        bp["lanes"] = [{"kind": "task", "depth": 2}]
        view = replay.apply_blueprint(self.room, self.owner, rid, bp)
        self.assertEqual([e["entity_path"] for e in view["events"]],
                         ["task/t1/sub"])
        bad = dict(bp, lanes=[{"kind": "task", "depth": True}])
        with self.assertRaises(ValueError):
            replay.validate_blueprint(bad)

    def test_replay_capture_redacts_and_separates_same_slug(self):
        # Legacy row written before the secret scan existed.
        room_id = self.room._room("ops")["id"]
        self.room.db.execute(
            "INSERT INTO tasks(id,room_id,title,status,created,updated)"
            " VALUES ('legacy1',?,?,'Queued',0,0)",
            (room_id, "token=abcdefgh12345678 in title"))
        self.room.db.commit()
        out = replay.capture(self.room, self.owner)
        view = replay.view(self.room, self.owner, out["recording_id"])
        labels = [e["label"] for e in view["events"]]
        self.assertIn("[redacted label]", labels)
        self.assertNotIn("abcdefgh12345678", str(view))
        agent_paths = [e["entity_path"] for e in view["events"]
                       if e["entity_path"].startswith("agent/")]
        self.assertEqual(len(agent_paths), len(set(agent_paths)))

    def test_duplicate_mission_and_assigned_partner_visibility(self):
        first = partner_runs.mission_create(
            self.room, self.owner, "ops", "ship it", "t", TEAM)
        again = partner_runs.mission_create(
            self.room, self.owner, "ops", "ship it", "t", TEAM)
        self.assertEqual(again["receipt"]["room_tasks_created"], 0)
        self.assertEqual(first["mission_id"], again["mission_id"])
        # Assigned partner can see their mission; list includes it.
        seen = partner_runs.mission_get(
            self.room, self.builder, first["mission_id"])
        self.assertEqual(seen["job"], "ship it")
        listed = partner_runs.mission_list(
            self.room, self.builder, "ops")
        self.assertEqual(len(listed["missions"]), 1)

    def test_edit_decide_requires_real_bool(self):
        req = partner_runs.edit_gate_request(
            self.room, self.builder, "ops", "shell", "run tests")
        with self.assertRaises(ValueError):
            partner_runs.edit_gate_decide(
                self.room, self.owner, req["request_id"], "false")

    def test_tools_registered(self):
        for tool in ("mission_create", "mission_event",
                     "edit_gate_request", "edit_gate_decide",
                     "edit_gate_consume", "session_create",
                     "session_run_faux", "session_receipt"):
            self.assertIn(tool, TOOLS)


if __name__ == "__main__":
    unittest.main()
