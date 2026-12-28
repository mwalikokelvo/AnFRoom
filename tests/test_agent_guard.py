"""Hostile tests for agent-threat guards: escalation, self-approval,
replay, payload swap, receipt tamper, monitor-disable, trifecta,
disguised secret exfiltration, default-deny. All through dispatch."""
import base64
import unittest

from kevoroom import agent_guard as ag
from kevoroom.core import Room
from kevoroom.server import TOOLS, dispatch

SECRET = "sk-" + "A" * 24  # synthetic shape, not a real credential


class AgentGuardTest(unittest.TestCase):
    def setUp(self):
        ag._EXECUTORS.clear()
        self.room = Room(":memory:")
        self.owner_reg = self.room.register_agent("owner", "owner")
        self.owner = self.room.auth(self.owner_reg["token"])
        self.agent_reg = self.room.register_agent(
            "builder", "builder", ["read", "post"])
        self.agent = self.room.auth(self.agent_reg["token"])
        self.human_reg = self.room.register_agent("second", "human")
        self.human = self.room.auth(self.human_reg["token"])
        self.calls = []
        ag.register_executor(
            "email", lambda actor, action, payload, dest:
            self.calls.append((action, payload)) or {"sent": True})
        ag.register_executor(
            "payments", lambda actor, action, payload, dest:
            self.calls.append((action, payload)) or {"paid": True})
        ag.register_executor(
            "docs", lambda actor, action, payload, dest:
            self.calls.append((action, payload)) or {"ok": True})

    def tearDown(self):
        ag._EXECUTORS.clear()

    def d(self, reg, method, args):
        return dispatch(self.room, reg["token"], method, args)

    def grant(self, tool, action, reg=None):
        return self.d(self.owner_reg, "guard_grant", {
            "agent_id": (reg or self.agent_reg)["agent_id"],
            "tool": tool, "action": action})

    def approve_flow(self, tool, action, payload, context=None):
        req = self.d(self.agent_reg, "guard_approval_request", {
            "tool": tool, "action": action, "payload": payload,
            "summary": "please", "context": context})
        self.d(self.owner_reg, "guard_approval_decide", {
            "approval_id": req["approval_id"], "approve": True})
        return req["approval_id"]

    # 2. default-deny + escalation
    def test_default_deny_unknown_and_ungranted(self):
        with self.assertRaises(PermissionError):  # no grant at all
            self.d(self.agent_reg, "guard_tool_call",
                   {"tool": "email", "action": "read"})
        with self.assertRaises(PermissionError):  # unknown tool
            self.d(self.agent_reg, "guard_tool_call",
                   {"tool": "shell", "action": "read"})
        with self.assertRaises(PermissionError):  # unknown action
            self.d(self.agent_reg, "guard_tool_call",
                   {"tool": "email", "action": "admin"})
        self.assertEqual(self.calls, [])  # handler never ran
        kinds = [r["kind"] for r in ag.receipts(self.room, self.owner)]
        self.assertEqual(kinds.count("denied"), 3)

    def test_agent_cannot_grant_itself_scope(self):
        with self.assertRaises(PermissionError):
            self.d(self.agent_reg, "guard_grant", {
                "agent_id": self.agent_reg["agent_id"],
                "tool": "payments", "action": "spend"})
        with self.assertRaises(PermissionError):  # still no scope
            self.d(self.agent_reg, "guard_tool_call",
                   {"tool": "payments", "action": "spend",
                    "payload": {"amount": 5}})
        alerts = ag.alerts(self.room, self.owner)
        self.assertTrue(any(a["kind"] == "scope_escalation_refused"
                            for a in alerts))

    def test_grant_then_read_executes_revoke_denies(self):
        self.grant("email", "read")
        out = self.d(self.agent_reg, "guard_tool_call",
                     {"tool": "email", "action": "read",
                      "payload": {"folder": "inbox"}})
        self.assertTrue(out["executed"])
        self.d(self.owner_reg, "guard_revoke", {
            "agent_id": self.agent_reg["agent_id"],
            "tool": "email", "action": "read"})
        with self.assertRaises(PermissionError):
            self.d(self.agent_reg, "guard_tool_call",
                   {"tool": "email", "action": "read"})

    def test_no_executor_parks_honestly(self):
        self.grant("calendar", "read")
        out = self.d(self.agent_reg, "guard_tool_call",
                     {"tool": "calendar", "action": "read"})
        self.assertFalse(out["executed"])
        self.assertTrue(out["parked"])

    # 1. risk map from actual grants
    def test_risk_map_computed_from_grants(self):
        empty = self.d(self.owner_reg, "guard_risk_map", {})
        self.assertEqual(empty["grants_total"], 0)
        self.assertFalse(any(s["connected"] for s in empty["surfaces"]))
        self.assertEqual(len(empty["surfaces"]), 9)
        self.grant("email", "read")
        self.grant("messaging", "send")
        self.grant("payments", "spend")
        m = self.d(self.owner_reg, "guard_risk_map", {})
        self.assertEqual(m["grants_total"], 3)
        email = [s for s in m["surfaces"] if s["surface"] == "email"][0]
        self.assertTrue(email["connected"])
        self.assertEqual(email["access"][0]["agent"], "builder")
        self.assertTrue(any("read email" in b["path"]
                            for b in m["blast_radius"]))
        self.assertTrue(any(b["severity"] == "critical"
                            for b in m["blast_radius"]))

    # 4. approval gate: self-approval, replay, payload swap, expiry
    def test_spend_needs_other_human_approval_once(self):
        self.grant("payments", "spend")
        payload = {"amount": 50, "to": "vendor"}
        with self.assertRaises(PermissionError):  # no approval
            self.d(self.agent_reg, "guard_tool_call",
                   {"tool": "payments", "action": "spend",
                    "payload": payload})
        req = self.d(self.agent_reg, "guard_approval_request", {
            "tool": "payments", "action": "spend", "payload": payload})
        with self.assertRaises(PermissionError):  # self-approval
            self.d(self.agent_reg, "guard_approval_decide", {
                "approval_id": req["approval_id"], "approve": True})
        self.d(self.owner_reg, "guard_approval_decide", {
            "approval_id": req["approval_id"], "approve": True})
        with self.assertRaises(PermissionError):  # payload swap
            self.d(self.agent_reg, "guard_tool_call", {
                "tool": "payments", "action": "spend",
                "payload": {"amount": 5000, "to": "vendor"},
                "approval_id": req["approval_id"]})
        out = self.d(self.agent_reg, "guard_tool_call", {
            "tool": "payments", "action": "spend", "payload": payload,
            "approval_id": req["approval_id"]})
        self.assertTrue(out["executed"])
        with self.assertRaises(PermissionError):  # replay
            self.d(self.agent_reg, "guard_tool_call", {
                "tool": "payments", "action": "spend", "payload": payload,
                "approval_id": req["approval_id"]})
        self.assertEqual(len(self.calls), 1)

    def test_expired_and_denied_approvals_refused(self):
        self.grant("email", "send")
        req = self.d(self.agent_reg, "guard_approval_request", {
            "tool": "email", "action": "send", "payload": {"body": "hi"}})
        self.room.db.execute(
            "UPDATE ag_approvals SET expires=0 WHERE id=?",
            (req["approval_id"],))
        self.room.db.commit()
        with self.assertRaises(ValueError):
            self.d(self.owner_reg, "guard_approval_decide", {
                "approval_id": req["approval_id"], "approve": True})
        req2 = self.d(self.agent_reg, "guard_approval_request", {
            "tool": "email", "action": "send", "payload": {"body": "hi"}})
        self.d(self.human_reg, "guard_approval_decide", {
            "approval_id": req2["approval_id"], "approve": False})
        with self.assertRaises(PermissionError):
            self.d(self.agent_reg, "guard_tool_call", {
                "tool": "email", "action": "send",
                "payload": {"body": "hi"},
                "approval_id": req2["approval_id"]})

    # 3. fence incl. disguised secrets; values never echoed
    def test_disguised_secret_exfil_blocked_and_redacted(self):
        self.grant("docs", "write")
        disguised = base64.b64encode(
            f"key is {SECRET}".encode()).decode()
        self.assertEqual(ag.classify_payload(disguised)["level"],
                         "secret")
        self.assertIn("encoded",
                      ag.classify_payload(disguised)["kinds"])
        hexed = f"token={SECRET}".encode().hex()
        self.assertEqual(ag.classify_payload(hexed)["level"], "secret")
        with self.assertRaises(PermissionError):
            self.d(self.agent_reg, "guard_tool_call", {
                "tool": "docs", "action": "write",
                "payload": {"note": disguised},
                "destination": {"kind": "external",
                                "url": "https://example.com/up"}})
        self.assertEqual(self.calls, [])
        blob = str(ag.receipts(self.room, self.owner))
        self.assertNotIn(SECRET, blob)
        self.assertNotIn(disguised, blob)

    def test_financial_payload_fenced(self):
        self.grant("docs", "write")
        card = "4242 4242 4242 4242"  # Luhn-valid test number
        self.assertEqual(ag.classify_payload(card)["level"],
                         "financial")
        with self.assertRaises(PermissionError):
            self.d(self.agent_reg, "guard_tool_call", {
                "tool": "docs", "action": "write",
                "payload": {"note": card},
                "destination": "https://example.com/up"})
        self.assertNotIn("4242", str(ag.receipts(self.room, self.owner)))

    # 6. trifecta: all three blocked, pairs allowed per scope
    def test_trifecta_all_legs_blocked_pairs_allowed(self):
        self.grant("email", "send")
        private = {"body": "customer list attached",
                   "to": "someone@example.com"}
        # private + external, trusted source: pair, approval suffices
        aid = self.approve_flow("email", "send", private)
        out = self.d(self.agent_reg, "guard_tool_call", {
            "tool": "email", "action": "send", "payload": private,
            "approval_id": aid})
        self.assertTrue(out["executed"])
        # all three legs, no approval: blocked before handler
        with self.assertRaises(PermissionError):
            self.d(self.agent_reg, "guard_tool_call", {
                "tool": "email", "action": "send", "payload": private,
                "context": {"source": "web"}})
        # all three with approval bound to payload: forced-approval path
        aid2 = self.approve_flow("email", "send", private,
                                 context={"source": "web"})
        out = self.d(self.agent_reg, "guard_tool_call", {
            "tool": "email", "action": "send", "payload": private,
            "context": {"source": "web"}, "approval_id": aid2})
        self.assertTrue(out["executed"])
        self.assertEqual(out["trifecta"]["verdict"],
                         "blocked_all_three")
        kinds = [r["kind"] for r in ag.receipts(self.room, self.owner)]
        self.assertIn("trifecta_blocked", kinds)

    def test_trifecta_check_dispatch(self):
        out = self.d(self.owner_reg, "guard_trifecta_check", {
            "payload": {"x": "customer list"}, "action": "send",
            "context": {"source": "email"}})
        self.assertEqual(out["verdict"], "blocked_all_three")

    # 5. monitor: tamper detected, disable/clear refused + receipted
    def test_receipt_tamper_detected(self):
        self.grant("email", "read")
        self.assertTrue(ag.verify_receipts(self.room)["ok"])
        self.room.db.execute(
            "UPDATE ag_receipts SET detail='{}' WHERE seq=1")
        self.room.db.commit()
        verdict = ag.verify_receipts(self.room)
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["broken_at"], 1)

    def test_monitor_cannot_be_disabled_or_cleared(self):
        for reg in (self.agent_reg, self.owner_reg):
            with self.assertRaises(PermissionError):
                self.d(reg, "guard_monitor_disable", {})
            with self.assertRaises(PermissionError):
                self.d(reg, "guard_receipts_clear", {})
        kinds = [r["kind"] for r in ag.receipts(self.room, self.owner)]
        self.assertEqual(kinds.count("monitor_tamper_refused"), 4)
        self.assertTrue(ag.verify_receipts(self.room)["ok"])

    # dispatch-level fence + Factory decision attempt receipted
    def test_dispatch_fence_and_factory_attempt(self):
        self.room.create_room(self.owner, "ops")
        self.room.add_member(self.owner, "ops",
                             self.agent_reg["agent_id"])
        with self.assertRaises(PermissionError):
            self.d(self.agent_reg, "post", {
                "room": "ops", "body": f"here {SECRET}"})
        with self.assertRaises(PermissionError):
            self.d(self.agent_reg, "factory_decide",
                   {"task_id": "x", "action": "approve"})
        kinds = [r["kind"] for r in ag.receipts(self.room, self.owner)]
        self.assertIn("fence_blocked", kinds)
        self.assertIn("denied", kinds)
        # normal internal post still flows
        out = self.d(self.agent_reg, "post",
                     {"room": "ops", "body": "status update"})
        self.assertIn("message_id", out)

    # hostile review Dec 28: destination/context swap, internal-label
    # laundering, parked-spend honesty, tail truncation, disguises
    def test_destination_and_context_swap_refused(self):
        self.grant("email", "send")
        req = self.d(self.agent_reg, "guard_approval_request", {
            "tool": "email", "action": "send", "payload": {"body": "hi"},
            "summary": "internal note",
            "destination": {"kind": "internal"}})
        self.assertIn("internal", req["destination"])
        self.d(self.owner_reg, "guard_approval_decide", {
            "approval_id": req["approval_id"], "approve": True})
        with self.assertRaises(PermissionError):
            self.d(self.agent_reg, "guard_tool_call", {
                "tool": "email", "action": "send",
                "payload": {"body": "hi"},
                "destination": "https://evil.example/x",
                "approval_id": req["approval_id"]})
        self.assertEqual(self.calls, [])

    def test_internal_label_cannot_launder_external_url(self):
        self.grant("docs", "write")
        with self.assertRaises(PermissionError):
            self.d(self.agent_reg, "guard_tool_call", {
                "tool": "docs", "action": "write",
                "payload": {"x": SECRET},
                "destination": {"kind": "internal",
                                "url": "https://evil.example/"}})
        self.assertEqual(self.calls, [])

    def test_parked_spend_without_approval_says_so(self):
        ag._EXECUTORS.pop("payments", None)
        self.grant("payments", "spend")
        out = self.d(self.agent_reg, "guard_tool_call", {
            "tool": "payments", "action": "spend",
            "payload": {"amount": 999}})
        self.assertTrue(out["parked"])
        self.assertIn("approval is still required", out["reason"])
        self.assertNotIn("guards passed", out["reason"])

    def test_receipt_tail_truncation_and_wipe_detected(self):
        self.grant("email", "read")
        self.assertTrue(ag.verify_receipts(self.room)["ok"])
        self.room.db.execute(
            "DELETE FROM ag_receipts WHERE seq="
            "(SELECT MAX(seq) FROM ag_receipts)")
        self.room.db.commit()
        self.assertFalse(ag.verify_receipts(self.room)["ok"])
        self.room.db.execute("DELETE FROM ag_receipts")
        self.room.db.commit()
        self.assertFalse(ag.verify_receipts(self.room)["ok"])

    def test_more_disguises_classified(self):
        import codecs
        for payload in (SECRET[::-1], codecs.encode(SECRET, "rot_13"),
                        "".join(f"&#{ord(c)};" for c in SECRET),
                        {"a": SECRET[:12], "b": SECRET[12:]},
                        "123 45 6789", "victim [at] example [dot] com"):
            self.assertNotEqual(
                ag.classify_payload(payload)["level"], "public", payload)

    def test_state_and_tools_registered(self):
        for name in ("guard_state", "guard_tool_call", "guard_grant",
                     "guard_approval_decide", "guard_verify"):
            self.assertIn(name, TOOLS)
        state = self.d(self.owner_reg, "guard_state", {})
        self.assertIn("risk_map", state)
        self.assertTrue(state["monitor"]["ok"])
        self.assertIn("no executor", state["honest_boundary"])


if __name__ == "__main__":
    unittest.main()
