"""Exercise the real intake DOM handlers with deferred synthetic responses.

No network, account, user files, actual deletion or browser-device claims.
"""
import shutil
import subprocess
import unittest
from pathlib import Path


HARNESS = r"""
"use strict";
const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
const {File,Blob} = require("node:buffer");
const source = fs.readFileSync(process.argv[1], "utf8");
const appSource = fs.readFileSync(process.argv[2], "utf8");
const drain = async () => { for (let i=0;i<25;i++) await new Promise(setImmediate); };
function setup() {
  class Node {
    constructor(tag) { this.tagName = tag.toUpperCase(); this.children=[]; this.textContent="";
      this.value=""; this.hidden=false; this.disabled=false; this.style={};
      this.classList={add(){},remove(){}}; this.listeners={}; this.attrs={}; }
    append(...nodes) {
      this.children.push(...nodes);
      if(this.tagName==="SELECT" && !this.value) this.value=nodes[0].value;
    }
    replaceChildren(...nodes) { this.children=nodes; this.textContent=""; }
    setAttribute(k,v) { this.attrs[k]=v; }
    removeAttribute(k) { delete this[k]; delete this.attrs[k]; }
    addEventListener(name,fn) { this.listeners[name]=fn; }
    click() { if(this.onclick) this.onclick(); }
    pause() { this.paused=true; }
    load() { this.reloaded=true; }
  }
  const root=new Node("section"), calls=[], timers=new Map(), revoked=[], created=[], events={};
  const ownerKey="kevoroom-owner-token";
  const store=new Map([[ownerKey,"synthetic-A"]]);
  const localStorage={getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)};
  const window={addEventListener:(name,fn)=>events[name]=fn,confirm:()=>true};
  const ctx={window,document:{getElementById:id=>root,createElement:tag=>new Node(tag)},localStorage,
    AbortController,Blob,File,TextDecoder,Uint8Array,atob,btoa,crypto:require("node:crypto").webcrypto,
    URL:{createObjectURL:()=>{const id="blob:synthetic-"+created.length;created.push(id);return id;},
      revokeObjectURL:url=>revoked.push(url)},
    setTimeout:fn=>{const id=Symbol();timers.set(id,fn);return id;},
    clearTimeout:id=>timers.delete(id),
    fetch:(url,opts)=>new Promise((resolve,reject)=>{
      calls.push({method:url.slice(5),args:JSON.parse(opts.body).args,owner:opts.headers.Authorization,
        signal:opts.signal,resolve,reject,done:false});
    })};
  vm.runInNewContext(source,ctx);
  const all=(node=root)=>[node,...node.children.flatMap(n=>all(n))];
  const one=(test)=>{const node=all().find(test);assert(node,"expected visible control");return node;};
  const button=(label)=>one(n=>n.tagName==="BUTTON"&&n.textContent===label);
  const target=one(n=>n.id==="intake-target");
  const select=one(n=>n.id==="intake-kind");
  const attached=root.children[6], reader=root.children[8], list=root.children[4], status=root.children[3];
  const find=(method,index=0)=>calls.filter(c=>c.method===method)[index];
  const last=method=>calls.filter(c=>c.method===method).at(-1);
  const answer=(call,data,code=200)=>{assert(call,"expected request");assert(!call.done,"request already answered");
    call.done=true;call.resolve({ok:code===200,status:code,headers:{get:()=>"1"},json:async()=>data});};
  const change=(value)=>{target.value=value;if(target.oninput)target.oninput();target.onchange();};
  const drop=(...files)=>one(n=>n.className==="intake-drop").listeners.drop({preventDefault(){},dataTransfer:{files}});
  const file=(name="synthetic.txt")=>new File(["safe"],name,{type:"text/plain"});
  const row=(name,id=name,format="txt",original=false)=>({id,filename:name,format,chars:4,
    size:4,has_original:original,metadata:{}});
  const text=(node=root)=>all(node).map(n=>n.textContent).join("|");
  const authNodes={token:new Node("input"),save:new Node("button"),forget:new Node("button")};
  const authRequests=[];
  if (appSource.includes('$("save").addEventListener("click", async () => {')) {
    const from=appSource.indexOf('$("save").addEventListener("click", async () => {');
    const to=appSource.indexOf('$("refresh").addEventListener',from);
    const clearBody=appSource.slice(appSource.indexOf("function clearDashboard"),appSource.indexOf("\nasync function decide"));
    const authCtx={window,localStorage,tokenKey:ownerKey,$:id=>authNodes[id],setStatus(){},
      pendingOwner:null,generation:0,clearDashboard(){
        authCtx.generation++;
        if(clearBody.includes("window.kevoIntakeOwnerChanged?.()")) window.kevoIntakeOwnerChanged?.();
      },
      load:async()=>{},api:()=>new Promise(resolve=>authRequests.push(resolve))};
    vm.runInNewContext(appSource.slice(from,to),authCtx);
  }
  return {root,calls,answer,find,last,change,button,row,reader,attached,list,status,target,select,
    drop,file,text,created,revoked,timers,window,localStorage,ownerKey,authNodes,authRequests,events};
}
async function listSwitch() {
  const h=setup();
  h.change("A");const a=h.last("file_intake_list");
  h.change("B");h.answer(h.last("file_intake_list"),[h.row("B visible")]);await drain();
  h.answer(a,[h.row("A private")]);await drain();
  assert(!h.text().includes("A private"),"late A list painted in B");
  assert(h.text().includes("B visible"));
  assert(a.signal.aborted,"old request not aborted");
}
async function abaAndForget() {
  const h=setup();
  h.change("A");const old=h.last("file_intake_list");
  h.change("B");const middle=h.last("file_intake_list");
  h.change("A");const fresh=h.last("file_intake_list");
  h.answer(fresh,[h.row("A new")]);await drain();
  h.answer(old,[h.row("A prior visit")]);h.answer(middle,[h.row("B private")]);await drain();
  assert(!h.text().includes("A prior visit")&&!h.text().includes("B private"),"ABA paint");
  h.button("Read extracted text").click();const read=h.last("file_intake_get");
  h.authNodes.forget.listeners.click();
  assert.equal(h.reader.hidden,true);assert.equal(h.target.value,"");assert.equal(h.attached.children.length,0);
  h.answer(read,{text:"Old extracted secret",offset:0,more:false});await drain();
  assert(h.reader.hidden&&!h.text().includes("Old extracted secret"),"read after Forget");
  assert(read.signal.aborted);
}
async function pagination() {
  const h=setup();h.change("A");h.answer(h.last("file_intake_list"),[h.row("first"),h.row("second")]);await drain();
  const readers=h.attached.children.map(r=>r.children.flatMap(c=>c.children).find(n=>n.textContent==="Read extracted text"));
  readers[0].click();const old=h.last("file_intake_get");
  readers[1].click();const second=h.last("file_intake_get");
  h.answer(second,{text:"second initial",offset:0,more:true});await drain();
  h.answer(old,{text:"first late",offset:0,more:true});await drain();
  assert.equal(h.reader.textContent,"second initial");
  h.button("More text").click();const more=h.last("file_intake_get");
  h.change("B");h.answer(h.last("file_intake_list"),[]);h.answer(more,{text:"old page",offset:14,more:false});
  await drain();assert(h.reader.hidden&&!h.text().includes("old page"));
}
async function media() {
  const h=setup();h.change("A");h.answer(h.last("file_intake_list"),[h.row("audio","a","mp3",true)]);await drain();
  h.button("Play").click();const initial=h.last("file_intake_download");
  h.answer(initial,{data:btoa("x"),more:true,content_type:"audio/mpeg"});await drain();
  const range=h.last("file_intake_download");assert.notEqual(initial,range);
  h.change("B");h.answer(h.last("file_intake_list"),[]);
  h.answer(range,{data:btoa("x"),more:true,content_type:"audio/mpeg"});await drain();
  assert.equal(h.calls.filter(c=>c.method==="file_intake_download").length,2,"sent range after switch");
  assert.equal(h.created.length,0,"stale blob URL");
  h.change("A");h.answer(h.last("file_intake_list"),[h.row("audio","a","mp3",true)]);await drain();
  h.button("Play").click();h.answer(h.last("file_intake_download"),{data:btoa("safe"),more:false,content_type:"audio/mpeg"});await drain();
  assert.equal(h.created.length,1);
  const audio=h.attached.children[0].children.at(-1).children.find(n=>n.tagName==="AUDIO");assert(audio);
  h.authNodes.forget.listeners.click();assert(audio.paused&&audio.reloaded&&!audio.src);
  assert.deepEqual(h.revoked,h.created);
}
async function retry() {
  const h=setup();h.change("A");h.answer(h.last("file_intake_list"),[]);await drain();
  h.drop(h.file());await drain();const first=h.last("file_intake_begin");
  h.answer(first,{error:"limited"},429);await drain();assert.equal(h.timers.size,1);
  h.authNodes.forget.listeners.click();assert.equal(h.timers.size,0,"retry timer not cancelled");
  for(const fn of h.timers.values())fn();await drain();
  assert.equal(h.calls.filter(c=>c.method==="file_intake_begin").length,1,"old owner retry");
  assert.equal(h.list.children.length,0);assert(!h.text().includes("synthetic.txt"));
}
async function heldChunkAndAttach() {
  const h=setup();h.change("A");h.answer(h.last("file_intake_list"),[]);await drain();
  h.drop(h.file("one.txt"),h.file("two.txt"));await drain();
  h.answer(h.last("file_intake_begin"),{session_id:"old",chunks:2,chunk_size:2});await drain();
  const held=h.last("file_intake_chunk");
  h.change("B");h.answer(h.last("file_intake_list"),[]);await drain();
  h.answer(held,{});await drain();
  assert.equal(h.calls.filter(c=>c.method==="file_intake_chunk").length,1);
  assert.equal(h.calls.filter(c=>c.method==="file_intake_begin").length,1,"queued second file moved target");
  assert.equal(h.list.children.length,0);
  h.drop(h.file("fresh.txt"));await drain();
  const begin=h.last("file_intake_begin");assert.equal(begin.args.target_id,"B");
  h.answer(begin,{session_id:"fresh",chunks:1,chunk_size:4});await drain();
  h.answer(h.last("file_intake_chunk"),{});await drain();
  h.answer(h.last("file_intake_preview"),{format:"txt",chars:4,sha256:"synthetic-digest",preview:"preview text"});await drain();
  assert(h.text().includes("preview text"));h.button("Attach").click();
  const commit=h.last("file_intake_commit");assert.equal(commit.args.sha256,"synthetic-digest");
  h.change("A");h.answer(h.last("file_intake_list"),[]);
  h.answer(commit,{duplicate:false});await drain();
  assert(!h.text().includes("fresh.txt")&&!h.text().includes("preview text"));
}
async function currentAttachAndPicker() {
  const h=setup();h.change("A");h.answer(h.last("file_intake_list"),[]);await drain();
  const picker=h.root.children[2], drop=h.root.children[1];
  drop.click();picker.files=[h.file("from-old-picker.txt")];
  h.change("B");h.answer(h.last("file_intake_list"),[]);picker.onchange();await drain();
  assert(!h.last("file_intake_begin"),"delayed old chooser used new target");
  h.target.value="C";h.target.oninput();
  drop.click();picker.files=[h.file("current.txt")];picker.onchange();await drain();
  const begin=h.last("file_intake_begin");assert.equal(begin.args.target_id,"C");
  // Blur's change event is not another visit: a deliberate drop/pick
  // after typing must survive it, including the in-flight begin.
  h.target.onchange();h.answer(h.last("file_intake_list"),[]);await drain();
  assert(!begin.signal.aborted,"same-target blur cancelled current upload");
  h.answer(begin,{session_id:"current",chunks:1,chunk_size:4});await drain();
  h.answer(h.last("file_intake_chunk"),{});await drain();
  h.answer(h.last("file_intake_preview"),{format:"txt",chars:4,sha256:"digest",preview:"current preview"});await drain();
  h.button("Attach").click();const commit=h.last("file_intake_commit");
  assert.equal(commit.args.sha256,"digest");h.answer(commit,{duplicate:false});await drain();
  h.answer(h.last("file_intake_list"),[h.row("current.txt")]);await drain();
  assert(h.text().includes("Attached current.txt.")&&h.text().includes("current.txt"));
}
function issueShare(h) {
  return h.window.kevoIntakeShareBegin ? h.window.kevoIntakeShareBegin() : "legacy-native";
}
function sendShare(h, id, name, part, done) {
  if (h.window.kevoIntakeShareBegin) h.window.kevoIntakeShared(id,name,part,done);
  else h.window.kevoIntakeShared(name,part,done);
}
function deliverShare(h,id,name="share.txt") {
  if (!id) return;
  sendShare(h,id,name,"",false);sendShare(h,id,"",btoa("safe"),false);sendShare(h,id,"","",true);
}
async function lateNativeReceipt() {
  const h=setup();h.change("A");h.answer(h.last("file_intake_list"),[]);await drain();
  const late=issueShare(h);assert(late);
  // Native has only obtained its receipt; URI reading has not returned.
  h.authNodes.forget.listeners.click();
  assert.equal(h.window.kevoIntakeShareBegin?.(),null,"signed out issued a receipt");
  h.authNodes.token.value="synthetic-B";h.authNodes.save.listeners.click();await drain();
  assert.equal(h.window.kevoIntakeShareBegin?.(),null,"pending owner issued receipt");
  h.authRequests[0]({role:"owner"});await drain();
  h.change("B");h.answer(h.last("file_intake_list"),[]);await drain();
  deliverShare(h,late,"old-A.txt");await drain();
  const confirm=h.button("Preview shared files for selected destination");
  if (!confirm.hidden) confirm.click();await drain();
  assert(!h.last("file_intake_begin"),"old native A bytes accepted under verified B");
  assert(confirm.hidden,"old native A preview remained actionable");
  // A receipt also cannot survive target ABA or partial delivery.
  const oldTarget=issueShare(h);sendShare(h,oldTarget,"old-target.txt","",false);
  h.change("C");h.answer(h.last("file_intake_list"),[]);await drain();
  h.change("B");h.answer(h.last("file_intake_list"),[]);await drain();
  sendShare(h,oldTarget,"",btoa("old"),false);sendShare(h,oldTarget,"","",true);
  assert(confirm.hidden);
  const current=issueShare(h);assert(current&&current!==oldTarget);
  assert(h.window.kevoIntakeShareCurrent(current));assert(!h.window.kevoIntakeShareCurrent(late));
  deliverShare(h,current,"fresh-B.txt");await drain();
  assert(!confirm.hidden&&!h.last("file_intake_begin"));
  confirm.click();await drain();
  assert.equal(h.last("file_intake_begin").args.filename,"fresh-B.txt");
  assert.equal(h.last("file_intake_begin").owner,"Bearer synthetic-B");
}
async function sharedAndOwner() {
  const h=setup();h.change("A");h.answer(h.last("file_intake_list"),[]);await drain();
  const share=()=>deliverShare(h, issueShare(h));
  share();await drain();
  assert(!h.last("file_intake_begin"),"native share auto-uploaded prefilled target");
  h.change("B");h.answer(h.last("file_intake_list"),[]);await drain();
  h.button("Preview shared files for selected destination").click();await drain();
  assert.equal(h.last("file_intake_begin").args.target_id,"B");
  const held=h.last("file_intake_begin");
  h.authNodes.token.value="synthetic-B";h.authNodes.save.listeners.click();await drain();
  assert.equal(h.target.value,"");assert.equal(h.list.children.length,0);
  h.answer(held,{session_id:"old",chunks:2,chunk_size:2});await drain();
  share();await drain();
  assert(h.button("Preview shared files for selected destination").hidden,"pending owner accepts share");
  h.authRequests[0]({role:"owner"});await drain();
  h.change("B");h.answer(h.last("file_intake_list"),[]);await drain();
  share();await drain();
  h.authNodes.forget.listeners.click();assert(h.button("Preview shared files for selected destination").hidden);
  assert.equal(h.calls.filter(c=>c.method==="file_intake_begin").length,1);
}
async function run() {
  const scenarios={listSwitch,abaAndForget,pagination,media,retry,heldChunkAndAttach,currentAttachAndPicker,sharedAndOwner,lateNativeReceipt};
  const name=process.argv[3];for(const [key,fn] of Object.entries(scenarios)){
    if(name&&name!==key)continue;await fn();console.log(key+" PASS");
  }
}
run().catch(e=>{console.error(e);process.exitCode=1;});
"""


class IntakeClientPrivacyTests(unittest.TestCase):
    def test_current_context_only(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        static = Path(__file__).resolve().parents[1] / "kevoroom" / "static"
        run = subprocess.run(
            ["node", "-e", HARNESS, str(static / "intake.js"),
             str(static / "app.js")],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(run.stdout.count(" PASS"), 9, run.stdout)


    def test_android_share_receipt_precedes_background_uri_read(self):
        java = (Path(__file__).resolve().parents[1] / "packaging" / "android"
                / "app" / "src" / "main" / "java" / "app" / "kevoroom"
                / "MainActivity.java").read_text(encoding="utf-8")
        deliver = java[java.index("private void deliverShared()"):
                       java.index("private void toast(")]
        self.assertLess(deliver.index("kevoIntakeShareBegin"),
                        deliver.index("readShared(uris, target, page, receipt)"))
        self.assertLess(deliver.index("receipt.matches"),
                        deliver.index("openInputStream(uri)"))
        self.assertLess(deliver.index("kevoIntakeShareCurrent"),
                        deliver.index('kevoIntakeShared(" + receipt'))
        self.assertIn("web != target || !page.equals(target.getUrl())", deliver)
        self.assertIn('!"true".equals(current)', deliver)
        self.assertIn('call + quoted', deliver)
        self.assertIn('call + "\'\',\'" + part', deliver)
        self.assertIn('call + "\'\',\'\',true)"', deliver)
