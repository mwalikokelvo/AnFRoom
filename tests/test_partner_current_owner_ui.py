"""Exercise actual partner panel handlers with inert, synthetic UI and receipts."""
import pathlib
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class PartnerCurrentOwnerUiTests(unittest.TestCase):
    def test_partner_panel_fences_owner_and_room(self):
        if not shutil.which("node"):
            self.skipTest("Node unavailable")
        result = subprocess.run(
            ["node", "-e", r"""
const fs = require("node:fs"), assert = require("node:assert/strict");
const root = process.argv[1], app = fs.readFileSync(root + "/kevoroom/static/app.js", "utf8");
const panel = fs.readFileSync(root + "/kevoroom/static/partner-runs.js", "utf8");
const cut = (start,end) => app.slice(app.indexOf(start),app.indexOf(end,app.indexOf(start)));
const nodes = new Map(), listeners = new Map(), calls = [];
const window = globalThis;
window.addEventListener = (type,f) => listeners.set(type,f);
function node(tag) {
  return {tag, children:[], value:"", textContent:"",
    append(...items){items.forEach(n=>{this.children.push(n);if(n.id)nodes.set(n.id,n)})},
    replaceChildren(...items){this.children=[];this.textContent="";this.append(...items)},
    addEventListener(type,f){this[type]=f}, setAttribute(){}, style:{}, dataset:{}, remove(){}};
}
function $(id){if(!nodes.has(id)){const n=node("div");n.id=id;nodes.set(id,n)}return nodes.get(id)}
function el(tag,text,cls){const n=node(tag);n.textContent=text||"";n.className=cls||"";return n}
const document={getElementById:id=>nodes.get(id)||null,createElement:node,querySelectorAll:()=>[]};
$("partner-runs-app");
const tokenKey = "synthetic-owner";
const store = new Map([[tokenKey,"A"]]);
const localStorage = {getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)};
let generation=0, replayId=null, replayView=null, paused=null, publicPaused=null, lastDashboard=null, activeView="all", askQuery="", activeAsk="";
const renderViews=()=>{},setStatus=()=>{};
const fetch=(url,opts)=>new Promise((resolve,reject)=>{
 calls.push({method:url.split("/").pop(),args:JSON.parse(opts.body).args,owner:opts.headers.Authorization,
   ok:data=>resolve({ok:true,json:async()=>data}),fail:message=>reject(Error(message))});
});
const ownerHooks = cut('function clearDashboard()', 'async function decide(');
eval(cut("async function api(", "function taskCard(") + ownerHooks + panel + `
(async()=>{
const room=$("pr-room"), out=$("pr-out"), edits=$("pr-edit-requests"), job=$("pr-job");
const tree=n=>[n,...n.children.flatMap(tree)];
const button=(label,root=$("partner-runs-app"))=>tree(root).find(n=>n.tag==="button"&&n.textContent===label);
const choose=x=>{room.value=x;room.oninput?.()};
const next=(method,owner="A",expectedRoom)=>{const c=calls.shift();assert.ok(c,method+" call absent");assert.equal(c.method,method);assert.equal(c.owner,"Bearer "+owner);if(expectedRoom)assert.equal(c.args.room,expectedRoom);return c};
const mission=id=>({mission_id:id,job:"fixture job",state:{status:"running",next_task:"fixture-task"},tasks:[],receipt:{count:1}});
const session=id=>({session_id:id,head:"fixture-head",context:["fixture context"],receipt:{sha256:"fixture receipt"}});
const request=id=>({request_id:id,tool:"fixture tool",summary:"fixture summary",status:"pending"});
const forget=()=>{localStorage.removeItem(tokenKey);clearDashboard()};
const replace=id=>{localStorage.setItem(tokenKey,id);clearDashboard()};
const click=label=>button(label).onclick();
const tick=()=>new Promise(r=>setImmediate(r));
assert.equal(calls.length,0,"mount only builds UI");
choose("room-A"); job.value="fixture A";
let p=click("Dispatch mission"), a=next("mission_create","A","room-A");
forget();const cleared = room.value==="" && job.value==="" && out.textContent==="";
replace("B");choose("room-B");a.ok(mission("stale-id"));await p;
assert.equal(out.textContent,"","late mission receipt must remain absent");
assert.equal(cleared,true,"Forget clears room, fields, and output");
await click("Complete next task");assert.equal(calls.length,0,"late mission cannot become selected");
assert.match(out.textContent,/Dispatch or list/);

// Same token and room ABA: old list must not restore mission ID.
p=click("List missions");a=next("mission_list","B","room-B");
choose("room-C");choose("room-B");a.ok({missions:[mission("old-id")]});await p;
assert.equal(out.textContent,"");await click("Complete next task");assert.equal(calls.length,0);

// A chained mutation cannot be sent after change during initial read.
p=click("List missions");next("mission_list","B","room-B").ok({missions:[mission("current-id")]});await p;
p=click("Complete next task");a=next("mission_get","B");assert.equal(a.args.mission_id,"current-id");
choose("room-C");a.ok(mission("current-id"));await p;
assert.equal(calls.length,0,"stale read must not trigger next step");
assert.equal(out.textContent,"");
// Current sequence works and binds exact ID.
p=click("List missions");next("mission_list","B","room-C").ok({missions:[mission("current-C")]});await p;
p=click("Complete next task");next("mission_get","B").ok(mission("current-C"));await tick();
a=next("mission_event","B");assert.equal(a.args.mission_id,"current-C");assert.equal(a.args.task_id,"fixture-task");a.ok(mission("current-C"));await p;
assert.match(out.textContent,/running/);

// Detached approval from old room cannot call API or refresh.
p=click("List edit requests");next("edit_gate_list","B","room-C").ok({requests:[request("old-approval")]});await p;
const oldButton=button("Approve this edit",edits);choose("room-B");
await oldButton.onclick();assert.equal(calls.length,0);
p=click("List edit requests");next("edit_gate_list","B","room-B").ok({requests:[request("current-approval")]});await p;
const approve=button("Approve this edit",edits);p=approve.onclick();a=next("edit_gate_decide","B");
assert.equal(a.args.request_id,"current-approval");replace("A");choose("room-A");a.ok({status:"approved"});await p;
assert.equal(calls.length,0,"late approval must not reload another owner");
assert.equal(out.textContent,"");assert.equal(edits.children.length,0);
p=click("List edit requests");next("edit_gate_list","A","room-A").ok({requests:[request("positive-approval")]});await p;
p=button("Deny",edits).onclick();a=next("edit_gate_decide","A");assert.equal(a.args.approve,false);a.ok({status:"denied"});await tick();
next("edit_gate_list","A","room-A").ok({requests:[]});await p;assert.match(out.textContent,/denied/);

// Session stale receipt cannot restore session/head or fields.
$("pr-session-title").value="fixture title";$("pr-session-first").value="fixture message";
$("pr-session-append").value="fixture append";$("pr-session-script").value="fixture reply";$("pr-session-compact").value="fixture summary";
p=click("Start session");a=next("session_create","A","room-A");
choose("room-B");assert.equal($("pr-session-title").value,"");assert.equal($("pr-session-script").value,"");
a.ok(session("old-session"));await p;await click("Append message");assert.equal(calls.length,0);
p=click("Start session");next("session_create","A","room-B").ok(session("current-session"));await p;
$("pr-session-append").value="fixture message";p=click("Append message");a=next("session_append","A");
assert.equal(a.args.session_id,"current-session");assert.equal(a.args.parent_id,"fixture-head");a.ok(session("current-session"));await p;assert.match(out.textContent,/fixture receipt/);

// Duplicate same-context click cannot race; current error remains visible.
p=click("List missions");a=next("mission_list","A","room-B");await click("List missions");assert.equal(calls.length,0);
a.fail("fixture unavailable");await p;assert.match(out.textContent,/fixture unavailable/);
p=click("List missions");a=next("mission_list","A","room-B");
listeners.get("storage")({key:tokenKey});choose("room-B");a.fail("old fixture failure");await p;assert.equal(out.textContent,"");
// Before a shared lifecycle hook runs, a changed token alone blocks receipts
// and the next deliberate action clears the stale fields without dispatch.
p=click("List missions");a=next("mission_list","A","room-B");
localStorage.setItem(tokenKey,"B");a.ok({missions:[mission("wrong-context")]});await p;
assert.equal(out.textContent,"");job.value="old fixture";await click("Dispatch mission");
assert.equal(calls.length,0);assert.equal(room.value,"");assert.equal(job.value,"");
// A programmatic room change without DOM events also clears before dispatch.
choose("room-B");room.value="room-C";job.value="old fixture";await click("Dispatch mission");
assert.equal(calls.length,0);assert.equal(room.value,"room-C");assert.equal(job.value,"");
console.log("partner owner room lifecycle PASS");
})().catch(e=>{console.error(e);process.exitCode=1;});
`);
""", str(ROOT)], capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("partner owner room lifecycle PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
