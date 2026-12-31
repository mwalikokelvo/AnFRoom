"""Inert panel receipt routing: a failed outcome is not a runnable task."""
import pathlib
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class PartnerFailedReceiptUI(unittest.TestCase):
    def test_failed_task_only_used_for_failure(self):
        if not shutil.which("node"):
            self.skipTest("Node unavailable")
        result = subprocess.run(["node", "-e", r"""
const assert=require("node:assert/strict"), fs=require("node:fs");
const panel=fs.readFileSync(process.argv[1]+"/kevoroom/static/partner-runs.js","utf8");
const nodes=new Map(),calls=[];
function node(tag,text=""){return {tag,textContent:text,value:"",children:[],style:{},
  append(...items){this.children.push(...items);for(const n of items)if(n.id)nodes.set(n.id,n)},
  setAttribute(){},replaceChildren(...items){this.children=[];this.append(...items)},
  querySelectorAll(tag){const out=[];const walk=n=>{for(const c of n.children){
    if(c.tag===tag)out.push(c);walk(c)}};walk(this);return out}}}
const box=node("div");nodes.set("partner-runs-app",box);
const document={getElementById:id=>nodes.get(id)||null,createElement:node};
const el=(tag,text)=>node(tag,text);
const window={};
const mission={mission_id:"fixture",state:{status:"blocked",next_task:null,
  failed_task:"fixture:coder"},tasks:[]};
let current=mission;
async function api(method,args){
 calls.push({method,args});
 if(method==="mission_list")return {missions:[current]};
 if(method==="mission_get")return current;
 if(method==="mission_event")return current;
 throw Error("unexpected call");
}
eval(panel);
const tree=n=>[n,...n.children.flatMap(tree)];
const click=label=>tree(box).find(n=>n.tag==="button"&&n.textContent===label).onclick();
(async()=>{
 await click("List missions");calls.length=0;
 await click("Complete next task");
 assert.deepEqual(calls.map(c=>c.method),["mission_get"]);
 calls.length=0;
 await click("Fail next task");
 assert.deepEqual(calls.map(c=>c.method),["mission_get","mission_event"]);
 assert.equal(calls[1].args.event_type,"task_failed");
 assert.equal(calls[1].args.task_id,"fixture:coder");
 current={...mission,state:{status:"blocked",next_task:null,failed_task:null}};
 calls.length=0;
 await click("Fail next task");
 assert.deepEqual(calls.map(c=>c.method),["mission_get"]);
})().catch(e=>{console.error(e);process.exitCode=1});
""", str(ROOT)], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)


    def test_service_worker_reserves_new_partner_panel_cache(self):
        if not shutil.which("node"):
            self.skipTest("Node unavailable")
        result = subprocess.run(["node", "-e", r"""
const assert=require("node:assert/strict"), fs=require("node:fs");
const handlers={}, opened=[], additions=[], deleted=[];
const self={addEventListener(name,fn){handlers[name]=fn},
 skipWaiting:()=>Promise.resolve(),clients:{claim:()=>Promise.resolve()}};
const caches={
 open:async key=>{opened.push(key);return {addAll:async paths=>additions.push(...paths)}},
 keys:async()=>["kevo-room-shell-v17","kevo-room-shell-v18"],
 delete:async key=>deleted.push(key)};
eval(fs.readFileSync(process.argv[1]+"/kevoroom/static/sw.js","utf8"));
const emit=async name=>{let pending;handlers[name]({waitUntil:p=>{pending=p}});await pending};
(async()=>{
 await emit("install");await emit("activate");
 assert.deepEqual(opened,["kevo-room-shell-v18"]);
 assert.ok(additions.includes("/partner-runs.js"));
 assert.deepEqual(deleted,["kevo-room-shell-v17"]);
})().catch(e=>{console.error(e);process.exitCode=1});
""", str(ROOT)], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
