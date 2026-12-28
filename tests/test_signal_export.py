"""Signal proof gate, using only a synthetic in-memory Room and inert UI."""
import json
import pathlib
import shutil
import socket
import subprocess
import threading
import unittest
from unittest.mock import patch

from kevoroom import Room
from kevoroom.server import dispatch, make_handler
from kevoroom.signal_export import receipt
from kevoroom.hardening import WebPolicy

UNKNOWN = "UNVERIFIED"
PENDING = ("uptime_seconds", "soak", "drops", "reconnects", "live_partner",
           "queue_round_trip", "core_journey", "crash", "log_tail")
FIELDS = {"schema", "app", "version", "platform", "platform_scope",
          "self_test", "self_test_scope", *PENDING}
STATIC = pathlib.Path(__file__).resolve().parents[1] / "kevoroom" / "static"


class SignalProofTests(unittest.TestCase):
    def setUp(self):
        self.room = Room(":memory:")
        self.addCleanup(self.room.db.close)
        self.owner = self.room.register_agent("FIXTURE_OWNER", "owner")
        self.partner = self.room.register_agent("FIXTURE_PARTNER", "builder", ["read"])
        self.room.create_room(self.room.auth(self.owner["token"]), "FIXTURE_ROOM")
        self.room.post_message(self.room.auth(self.owner["token"]), "FIXTURE_ROOM",
                               "PRIVATE_FIXTURE_CONTENT")
        self.room.auth(self.owner["token"])  # warm ordinary auth bookkeeping

    def test_owner_receives_only_closed_fields_and_real_probe(self):
        calls = []
        self.room.db.set_trace_callback(calls.append)
        try:
            out = dispatch(self.room, self.owner["token"], "signal_receipt", {})
        finally:
            self.room.db.set_trace_callback(None)
        self.assertEqual(set(out), FIELDS)
        self.assertEqual((out["schema"], out["app"], out["self_test"]),
                         (1, "kevoroom", "PASS"))
        self.assertEqual(out["self_test_scope"], "owner_authenticated_database_probe")
        self.assertEqual(out["platform_scope"], "room_host")
        self.assertTrue(all(out[k] == UNKNOWN for k in PENDING))
        self.assertTrue(any(q == "SELECT 1 FROM agents LIMIT 1" for q in calls))
        self.assertFalse(any(" FROM messages" in q or " FROM rooms" in q or
                             " FROM tasks" in q or " FROM audit" in q for q in calls))
        self.assertNotIn("FIXTURE", json.dumps(out))

    def test_denied_and_malformed_requests_do_not_probe(self):
        with patch("kevoroom.server.health", side_effect=AssertionError("probe")):
            for token in (None, "synthetic-invalid", self.partner["token"]):
                with self.assertRaises(PermissionError):
                    dispatch(self.room, token, "signal_receipt", {})
            for args in ({"message": "PRIVATE_FIXTURE_CONTENT"}, {"self_test": True},
                         {"token": "PRIVATE_FIXTURE_CONTENT"}, ["bad"]):
                with self.assertRaises(ValueError):
                    dispatch(self.room, self.owner["token"], "signal_receipt", args)

    def test_probe_failure_and_invalid_metadata_never_expose_detail(self):
        with patch("kevoroom.server.health", return_value=(503, {"error": "PRIVATE_FIXTURE_CONTENT"})):
            out = dispatch(self.room, self.owner["token"], "signal_receipt", {})
        self.assertEqual(out["self_test"], "FAIL")
        self.assertNotIn("PRIVATE_FIXTURE_CONTENT", json.dumps(out))
        with patch("kevoroom.signal_export.__version__", "PRIVATE_FIXTURE_CONTENT"), \
             patch("kevoroom.signal_export.sys.platform", "PRIVATE_FIXTURE_CONTENT"):
            out = receipt("true")
        self.assertEqual((out["version"], out["platform"], out["self_test"]), (UNKNOWN,) * 3)

    def _request(self, token, args=None):
        # Actual HTTP handler via a socket pair; no listening ports or network.
        server, client = socket.socketpair()
        client.settimeout(3)
        handler = make_handler(self.room, policy=WebPolicy({}))
        def serve():
            try:
                handler(server, ("127.0.0.1", 0), object())
            finally:
                server.close()
        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        body = json.dumps({"args": args if args is not None else {}}).encode()
        auth = (f"Authorization: Bearer {token}\r\n" if token else "")
        try:
            client.sendall(("POST /api/signal_receipt HTTP/1.1\r\n"
                            "Host: 127.0.0.1\r\nConnection: close\r\n"
                            "Content-Type: application/json\r\n"
                            f"Content-Length: {len(body)}\r\n{auth}\r\n").encode() + body)
            chunks = []
            while data := client.recv(4096):
                chunks.append(data)
            head, raw = b"".join(chunks).split(b"\r\n\r\n", 1)
            return head, json.loads(raw)
        finally:
            client.close()
            worker.join(3)

    def test_actual_http_route_auth_and_no_store(self):
        head, out = self._request(self.owner["token"])
        self.assertIn(b" 200 ", head.split(b"\r\n")[0])
        self.assertIn(b"Cache-Control: no-store", head)
        self.assertNotIn(b"Content-Encoding:", head)
        self.assertEqual(set(out), FIELDS)
        with patch("kevoroom.server.health", side_effect=AssertionError("probe")):
            for token in (None, self.partner["token"]):
                head, out = self._request(token)
                self.assertIn(b" 403 ", head.split(b"\r\n")[0])
                self.assertEqual(set(out), {"error"})
            head, out = self._request(self.owner["token"], {"secret": "PRIVATE_FIXTURE_CONTENT"})
            self.assertIn(b" 400 ", head.split(b"\r\n")[0])
            self.assertNotIn("PRIVATE_FIXTURE_CONTENT", json.dumps(out))

    def test_ui_preview_download_and_stale_owner_fences(self):
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        signal = (STATIC / "signal.js").read_text(encoding="utf-8")
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="signal-prepare"', html)
        self.assertIn('id="signal-save" type="button" class="secondary" disabled', html)
        self.assertNotIn("innerHTML", app)
        start = signal.index("// Owner-only local signal:")
        proof = signal[start:signal.index(
            "globalThis.clearSignalReceipt", start)]
        clear = app[app.index("function clearDashboard()"):app.index("async function decide(")]
        signin = app[app.index('$("save").addEventListener("click"'):app.index('$("refresh").addEventListener("click"')]
        if not shutil.which("node"):
            self.skipTest("Node unavailable; source assertions passed")
        source = "const proof=" + json.dumps(proof) + ";const clear=" + json.dumps(clear) + ";const signin=" + json.dumps(signin) + ";\n"
        source += r'''
(async()=>{
const assert=require("node:assert/strict"), nodes=new Map(), events={}, pending=[], blobs=[], clicks=[], revoked=[];
let generation=0, signalRequest=0, signalSession=null, paused, publicPaused, lastDashboard, activeView, askQuery, activeAsk;
let pendingOwner=null, replayId=null, replayView=null, activeRepo="", botTemplates=[], botsKilled=false;
let pillGen=0, pillTimer=null, pillTalkPending=false;
let token="test-only-owner", failRead=false, onCreate=null;
const tokenKey="fixture-key";
const localStorage={getItem:()=>{if(failRead)throw Error("read unavailable");return token},setItem:(_,v)=>token=v,removeItem:()=>token=null};
const $=id=>{if(!nodes.has(id))nodes.set(id,{textContent:"",value:"",disabled:false,replaceChildren(){this.textContent=""},remove(){},addEventListener(_,f){this.click=f}});return nodes.get(id)};
const document={body:{append(){}},querySelectorAll:()=>[],dispatchEvent(){return true},createElement(){return {click(){clicks.push(this.download)},remove(){}}}};
const window={addEventListener:(k,f)=>events[k]=f};
const URL={createObjectURL(blob){blobs.push(blob);if(onCreate)onCreate();return "blob:fixture"},revokeObjectURL:u=>revoked.push(u)};
const setTimeout=f=>f(), renderViews=()=>{}, setStatus=()=>{}, load=async()=>{}, renderPill=()=>{}, fieldError=()=>{};
const api=(method,args)=>new Promise((resolve,reject)=>pending.push({method,args,resolve,reject}));
globalThis.clearSignalReceipt=eval("(function(){"+proof+";return clearSignalReceipt;})()");
const functions=eval("(function(){"+proof+clear+signin+";return {runSignalReceipt,clearDashboard};})()");
const valid={schema:1,app:"kevoroom",version:"0.2.0",platform:"linux",platform_scope:"room_host",
 self_test:"PASS",self_test_scope:"owner_authenticated_database_probe"};
for(const k of ["uptime_seconds","soak","drops","reconnects","live_partner","queue_round_trip","core_journey","crash","log_tail"]) valid[k]="UNVERIFIED";
const malicious={...valid, message:"PRIVATE_FIXTURE", token:"test-only-PRIVATE_FIXTURE", logs:"PRIVATE_FIXTURE"};
const prepare=()=>functions.runSignalReceipt(false),save=()=>functions.runSignalReceipt(true);
const resolve=(data=malicious)=>{const req=pending.shift();assert.equal(req.method,"signal_receipt");assert.deepEqual(req.args,{});req.resolve(data)};
assert.equal(clicks.length,0);
let p=prepare(); resolve(); await p;
assert.ok($("signal-preview").textContent.includes('"self_test": "PASS"'));
assert.ok(!$("signal-preview").textContent.includes("PRIVATE_FIXTURE"));
assert.equal(blobs.length,0);
p=save();resolve();await p;
assert.deepEqual(clicks,["kevoroom-signal-proof.json"]);assert.equal(revoked.length,1);
assert.deepEqual(JSON.parse(await blobs[0].text()),valid);
p=save();resolve({...valid,self_test:"FAIL"});await p; // changed result: review again
assert.equal(clicks.length,1);
assert.ok($("signal-preview").textContent.includes('"self_test": "FAIL"'));
p=prepare();functions.clearDashboard();resolve();await p;
assert.equal($("signal-preview").textContent,"");assert.ok($("signal-save").disabled);
p=prepare();$("forget").click();resolve();await p;
assert.equal($("signal-preview").textContent,"");
token="test-only-owner";p=prepare();$("token").value="test-only-new-owner";let q=$("save").click();
resolve();await p;assert.equal($("signal-preview").textContent,"");
pending.shift().resolve({role:"owner"});await q;
p=prepare();resolve();await p;p=save();pending.shift().reject(Error("PRIVATE_FIXTURE"));await p;
assert.equal(clicks.length,1);assert.equal($("signal-preview").textContent,"");
assert.ok(!$("signal-status").textContent.includes("PRIVATE_FIXTURE"));
p=prepare();resolve();await p;p=save();const old=token;token="test-only-changed";events.storage({key:tokenKey});token=old;events.storage({key:tokenKey});resolve();await p;
assert.equal(clicks.length,1);assert.equal($("signal-preview").textContent,"");
p=prepare();resolve();await p;p=save();onCreate=()=>events.pagehide();resolve();await p;onCreate=null;
assert.equal(clicks.length,1);assert.equal(revoked.length,2);assert.equal($("signal-preview").textContent,"");
p=prepare();resolve({...valid,version:"0.2.0\n"});await p;assert.equal($("signal-preview").textContent,"");
p=prepare();resolve({...valid,queue_round_trip:"PASS"});await p;assert.equal($("signal-preview").textContent,"");
p=prepare();resolve();await p;failRead=true;await save();failRead=false;assert.equal(clicks.length,1);assert.equal($("signal-preview").textContent,"");
assert.equal(pending.length,0);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        result = subprocess.run(["node", "-e", source], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
