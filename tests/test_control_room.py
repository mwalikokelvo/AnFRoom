"""Agent control room core journey through dispatch: grouped board,
validated persisted transitions, ACP registry add/test/remove (mock
labelled, real stdio handshake against a synthetic agent script, real
HTTP handshake against a loopback server), diff parse + included
toggle, delegation receipt export, owner-only."""
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from kevoroom.control_room import parse_diff
from kevoroom.core import Room
from kevoroom.server import TOOLS, dispatch

DIFF = """diff --git a/src/app.py b/src/app.py
--- a/src/app.py
+++ b/src/app.py
@@ -1,3 +1,3 @@
 keep
-old line
+new line
+added line
diff --git a/README.md b/README.md
--- a/README.md
+++ b/README.md
@@ -1 +1,2 @@
 title
+more
"""

FAKE_AGENT = (
    "import sys,json;"
    "req=json.loads(sys.stdin.readline());"
    "assert req['method']=='initialize';"
    "print(json.dumps({'jsonrpc':'2.0','id':req['id'],'result':"
    "{'protocolVersion':1,'agentInfo':{'name':'fake-acp'},"
    "'agentCapabilities':{}}}),flush=True)"
)


class ControlRoomTest(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        reg = self.room.register_agent("Owner", "owner")
        self.token = reg["token"]
        bot = self.room.register_agent("builder", "builder", ["read"])
        self.bot_token = bot["token"]

    def api(self, method, args=None, token=None):
        return dispatch(self.room, token or self.token, method, args or {})

    def test_tools_registered(self):
        for name in ("control_board", "control_agent_test",
                     "control_receipt"):
            self.assertIn(name, TOOLS)

    def test_board_groups_and_transitions_persist(self):
        a = self.api("control_session_create",
                     {"title": "Fix tests", "agent": "builder",
                      "task": "make CI green", "status": "working"})
        b = self.api("control_session_create",
                     {"title": "Needs a decision",
                      "status": "needs_attention"})
        c = self.api("control_session_create",
                     {"title": "Long runner", "status": "working",
                      "pinned": True})
        board = self.api("control_board")
        self.assertEqual(board["counts"],
                         {"needs_attention": 1, "working": 1,
                          "pinned": 1, "idle_done": 0})
        self.assertEqual(board["groups"]["pinned"][0]["id"], c["id"])
        moved = self.api("control_session_transition",
                         {"session_id": a["id"],
                          "status": "needs_attention",
                          "note": "blocked on review",
                          "evidence": "PR #1"})
        self.assertEqual(moved["status"], "needs_attention")
        self.assertEqual(moved["evidence"], "PR #1")
        self.assertEqual(len(moved["history"]), 2)
        board = self.api("control_board")
        self.assertEqual(board["counts"]["needs_attention"], 2)
        # Invalid jump refused, state unchanged.
        done = self.api("control_session_transition",
                        {"session_id": b["id"], "status": "done"})
        with self.assertRaises(ValueError):
            self.api("control_session_transition",
                     {"session_id": done["id"], "status": "idle"})
        # Pin moves a done session into Pinned, unpin returns it.
        self.api("control_session_pin",
                 {"session_id": done["id"], "pinned": True})
        self.assertEqual(self.api("control_board")["counts"]["pinned"], 2)
        self.api("control_session_pin",
                 {"session_id": done["id"], "pinned": False})
        self.assertEqual(
            self.api("control_board")["counts"]["idle_done"], 1)

    def test_registry_mock_labelled_and_removable(self):
        agent = self.api("control_agent_add",
                         {"name": "demo", "transport": "mock"})
        self.assertTrue(agent["mock"])
        verdict = self.api("control_agent_test",
                           {"agent_id": agent["id"]})
        self.assertTrue(verdict["ok"])
        self.assertTrue(verdict["mock"])
        self.assertIn("mock", verdict["detail"])
        listed = self.api("control_agent_list")["agents"]
        self.assertEqual(listed[0]["last_test"]["ok"], True)
        with self.assertRaises(ValueError):  # duplicate name
            self.api("control_agent_add",
                     {"name": "demo", "transport": "mock"})
        self.api("control_agent_remove", {"agent_id": agent["id"]})
        self.assertEqual(self.api("control_agent_list")["agents"], [])

    def test_registry_validation(self):
        for args in ({"name": "", "transport": "mock"},
                     {"name": "x", "transport": "carrier-pigeon"},
                     {"name": "x", "transport": "stdio", "target": " "},
                     {"name": "x", "transport": "http",
                      "target": "file:///etc/passwd"},
                     {"name": "x", "transport": "http",
                      "target": "http://user:pw@127.0.0.1:9/acp"}):
            with self.assertRaises(ValueError, msg=str(args)):
                self.api("control_agent_add", args)

    def test_real_stdio_handshake(self):
        agent = self.api("control_agent_add", {
            "name": "fake", "transport": "stdio",
            "target": f'"{sys.executable}" -c "{FAKE_AGENT}"'})
        verdict = self.api("control_agent_test",
                           {"agent_id": agent["id"]})
        self.assertTrue(verdict["ok"], verdict)
        self.assertFalse(verdict["mock"])
        self.assertEqual(verdict["agent_name"], "fake-acp")

    def test_stdio_missing_binary_fails_honestly(self):
        agent = self.api("control_agent_add", {
            "name": "ghost", "transport": "stdio",
            "target": "definitely-not-a-real-binary-xyz --acp"})
        verdict = self.api("control_agent_test",
                           {"agent_id": agent["id"]})
        self.assertFalse(verdict["ok"])
        self.assertIn("could not start", verdict["detail"])

    def test_real_http_handshake(self):
        seen = {}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(
                    int(self.headers["Content-Length"])))
                seen.update(body)
                payload = json.dumps(
                    {"jsonrpc": "2.0", "id": body["id"],
                     "result": {"protocolVersion": 1,
                                "agentInfo": {"name": "http-acp"}}}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *a):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever,
                                  daemon=True)
        thread.start()
        try:
            agent = self.api("control_agent_add", {
                "name": "web", "transport": "http",
                "target": f"http://127.0.0.1:{server.server_port}/acp"})
            verdict = self.api("control_agent_test",
                               {"agent_id": agent["id"]})
        finally:
            server.shutdown()
        self.assertTrue(verdict["ok"], verdict)
        self.assertEqual(verdict["agent_name"], "http-acp")
        self.assertEqual(seen["method"], "initialize")

    def test_diff_parse_toggle_and_receipt(self):
        s = self.api("control_session_create",
                     {"title": "Ship it", "agent": "builder",
                      "task": "land the change", "status": "working"})
        attached = self.api("control_diff_attach",
                            {"session_id": s["id"], "diff": DIFF})
        self.assertEqual([f["path"] for f in attached["files"]],
                         ["src/app.py", "README.md"])
        self.assertEqual((attached["additions"], attached["deletions"]),
                         (3, 1))
        toggled = self.api("control_diff_included",
                           {"session_id": s["id"],
                            "included": ["src/app.py"]})
        by_path = {f["path"]: f for f in toggled["files"]}
        self.assertTrue(by_path["src/app.py"]["included"])
        self.assertFalse(by_path["README.md"]["included"])
        with self.assertRaises(ValueError):
            self.api("control_diff_included",
                     {"session_id": s["id"], "included": ["nope.py"]})
        self.api("control_session_transition",
                 {"session_id": s["id"], "status": "done",
                  "evidence": "tests green"})
        out = self.api("control_receipt", {"session_id": s["id"]})
        receipt = out["receipt"]
        self.assertEqual(receipt["session"]["agent"], "builder")
        self.assertEqual(receipt["session"]["status"], "done")
        self.assertEqual(receipt["diff"]["files_included"],
                         ["src/app.py"])
        self.assertEqual(receipt["diff"]["files_pending"], ["README.md"])
        self.assertEqual(receipt["diff"]["additions_included"], 2)
        self.assertIn("Delegation receipt", out["markdown"])
        self.assertIn("Pending files: README.md", out["markdown"])

    def test_parse_diff_rejects_junk_and_caps(self):
        with self.assertRaises(ValueError):
            parse_diff("not a diff at all")
        with self.assertRaises(ValueError):
            parse_diff("x" * 500_001)
        parsed = parse_diff(
            "diff --git a/new.txt b/new.txt\nnew file mode 100644\n"
            "--- /dev/null\n+++ b/new.txt\n@@ -0,0 +1 @@\n+hello\n")
        self.assertEqual(parsed["files"][0]["path"], "new.txt")
        self.assertEqual(parsed["additions"], 1)

    def test_owner_only(self):
        for method, args in (
                ("control_board", {}),
                ("control_session_create", {"title": "x"}),
                ("control_agent_add", {"name": "x", "transport": "mock"}),
                ("control_agent_list", {})):
            with self.assertRaises(PermissionError, msg=method):
                self.api(method, args, token=self.bot_token)


if __name__ == "__main__":
    unittest.main()


class ControlRoomHardeningTest(unittest.TestCase):
    def test_hunk_content_dashes_not_headers(self):
        parsed = parse_diff(
            "diff --git a/x.md b/x.md\n--- a/x.md\n+++ b/x.md\n"
            "@@ -1,3 +1,3 @@\n keep\n--- not a header\n"
            "+++ also content\n tail\n")
        self.assertEqual(len(parsed["files"]), 1)
        self.assertEqual((parsed["additions"], parsed["deletions"]),
                         (1, 1))

    def test_title_newlines_collapsed(self):
        room = Room(":memory:")
        reg = room.register_agent("Owner", "owner")
        s = dispatch(room, reg["token"], "control_session_create",
                     {"title": "real\n- Status: done (spoof)"})
        self.assertNotIn("\n", s["title"])
