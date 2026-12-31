import os
import shutil
import subprocess
import tempfile
import unittest

from kevoroom.listing_draft import (
    MARKETPLACES, build_draft, render_preview_html, repo_metrics)

FULL = {
    "intent": "showcase", "name": "Drill Cards",
    "pitch": "Spanish drills that adapt to your mistakes.",
    "description": "A small drill app built for one learner, now tidy.",
    "works": ["Daily drill", "Offline mode"],
    "does_not_work": ["No sync yet"],
    "transfers": ["Source code", "Docs"],
    "stack": ["Python", "SQLite"],
    "handover": ["Runbook in repo", "One-command start"],
    "screenshots": ["hero-desktop.png", "hero-mobile.png"],
    "metrics": [{"label": "Users", "value": "12",
                 "source": "self_reported", "as_of": "2026-12-26"}],
    "demo_url": "https://example.invalid/demo",
}


class ListingPackTests(unittest.TestCase):
    def test_full_draft_ready_and_honest_labels(self):
        d = build_draft(FULL)
        self.assertTrue(d["readiness"]["ready"])
        self.assertIn("self reported", d["markdown"])
        self.assertIn("not posted, priced, or offered for sale",
                      d["markdown"])

    def test_missing_parts_named_not_hidden(self):
        d = build_draft({"name": "X", "pitch": "Y", "description": "Z"})
        self.assertFalse(d["readiness"]["ready"])
        self.assertIn("says_what_does_not", d["readiness"]["missing"])
        self.assertIn("has_screenshots", d["readiness"]["missing"])

    def test_price_public_and_post_fields_rejected(self):
        for field in ("price", "public", "for_sale", "publish"):
            with self.assertRaises(ValueError):
                build_draft({**FULL, field: 1})

    def test_verified_metric_must_name_provider(self):
        bad = {**FULL, "metrics": [{"label": "Revenue", "value": "$10",
                "source": "provider_verified", "as_of": "2026-12-26"}]}
        with self.assertRaises(ValueError):
            build_draft(bad)
        ok = {**FULL, "metrics": [{**bad["metrics"][0],
                                   "provider": "Stripe"}]}
        md = build_draft(ok)["markdown"]
        self.assertIn("provider-verified via Stripe", md)
        self.assertIn("user-attributed; no provider receipt checked here", md)

    def test_revenue_verified_checkbox_alone_rejected(self):
        with self.assertRaises(ValueError):
            build_draft({**FULL, "revenue_verified": True,
                         "monthly_revenue": 100})

    def test_verified_users_metric_does_not_verify_revenue(self):
        spec = {**FULL, "monthly_revenue": 300, "revenue_verified": True,
                "metrics": [{"label": "Users", "value": "12",
                             "source": "provider_verified",
                             "provider": "Stripe", "as_of": "2026-12-26"}]}
        with self.assertRaises(ValueError):
            build_draft(spec)

    def test_mismatched_verified_metric_does_not_verify_revenue(self):
        spec = {**FULL, "monthly_revenue": 1000, "revenue_verified": True,
                "metrics": [{"label": "MRR", "value": "$1",
                             "source": "provider_verified",
                             "provider": "Stripe", "as_of": "2026-12-26"}]}
        with self.assertRaises(ValueError):
            build_draft(spec)

    def test_secret_and_bad_intent_rejected(self):
        secretish = "key " + "sk" + "-" + "abcdefghij"
        with self.assertRaises(ValueError):
            build_draft({**FULL, "description": secretish})
        with self.assertRaises(ValueError):
            build_draft({**FULL, "intent": "sell_it_now"})

    def test_preview_escapes_html(self):
        d = build_draft({**FULL, "name": "<script>x</script>"})
        page = render_preview_html(d)
        self.assertNotIn("<script>x", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("Marketplace fit", page)

    def test_three_main_venues_plus_adjacent_labelled(self):
        names = [v["name"] for v in MARKETPLACES]
        self.assertEqual(names[:3],
                         ["SideProjectors", "TrustMRR", "Acquire.com"])
        self.assertIn("Microns", names)
        self.assertIn("Flippa", names)
        acquire = MARKETPLACES[2]
        self.assertIn("ours, not the video's", acquire["source"])

    def test_pre_revenue_fits_sideprojectors_not_trustmrr(self):
        d = build_draft(FULL)
        fit = {v["id"]: v for v in d["marketplaces"]}
        self.assertTrue(fit["sideprojectors"]["fits_now"])
        self.assertFalse(fit["trustmrr"]["fits_now"])
        self.assertIn("provider-verified revenue",
                      " ".join(fit["trustmrr"]["missing"]))
        self.assertIn("user-attributed, unchecked",
                      " ".join(fit["trustmrr"]["missing"]))
        self.assertFalse(fit["microns"]["fits_now"])
        for v in d["marketplaces"]:
            self.assertIn("nothing was posted", v["copy"])
            self.assertTrue(v["warnings"])

    def test_verified_revenue_fits_trustmrr_and_values_by_method(self):
        spec = {**FULL, "monthly_revenue": 300, "monthly_profit": 200,
                "revenue_months": 8, "age_months": 10,
                "revenue_verified": True,
                "metrics": [{"label": "MRR", "value": "$300",
                             "source": "provider_verified",
                             "provider": "Stripe",
                             "as_of": "2026-12-26"}]}
        d = build_draft(spec)
        fit = {v["id"]: v for v in d["marketplaces"]}
        self.assertTrue(fit["trustmrr"]["fits_now"])
        self.assertTrue(fit["acquire"]["fits_now"])
        methods = {m["method"]: m for m in d["valuation"]["methods"]}
        rev = methods["revenue multiple (user-attributed "
                      "provider-verified revenue; unchecked here)"]
        self.assertEqual(rev["range"], [7200, 14400])
        self.assertIn("not a price", " ".join(d["valuation"]["fences"]))

    def test_unverified_revenue_gets_no_multiple(self):
        d = build_draft({**FULL, "monthly_revenue": 300})
        notes = " ".join(m["method"] for m in d["valuation"]["methods"])
        self.assertIn("NOT usable yet", notes)

    def test_pre_revenue_and_rebuild_cost_methods(self):
        d = build_draft({**FULL, "build_hours": 100,
                         "hourly_rate_low": 30, "hourly_rate_high": 60})
        methods = {m["method"]: m for m in d["valuation"]["methods"]}
        self.assertEqual(methods["rebuild cost"]["range"], [3000, 6000])
        self.assertIn("pre-revenue: no revenue multiple", methods)

    def test_screenshot_shot_list_covers_desktop_and_mobile(self):
        shots = build_draft(FULL)["screenshot_shot_list"]
        text = " ".join(s["size"] + s["shows"] for s in shots)
        self.assertIn("1440x1000", text)
        self.assertIn("390x844", text)
        self.assertGreaterEqual(len(shots), 5)

    def test_repo_metrics_are_real_local_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "tests"))
            with open(os.path.join(tmp, "app.py"), "w") as fh:
                fh.write("x = 1\ny = 2\n")
            with open(os.path.join(tmp, "tests", "test_app.py"), "w") as fh:
                fh.write("def test_x():\n    pass\n")
            metrics = repo_metrics(tmp, "2026-12-26")
        by_label = {m["label"]: m for m in metrics}
        self.assertEqual(
            by_label["Files in repo (local count)"]["value"], "2")
        self.assertEqual(
            by_label["Test files (local count)"]["value"], "1")
        self.assertTrue(all(m["source"] == "local_count"
                            for m in metrics))
        with self.assertRaises(ValueError):
            repo_metrics(os.path.join(tmp, "nope"), "2026-12-26")

    def test_metric_date_must_be_real_iso_not_future(self):
        for bad_date in ("soon", "2026-02-30", "2999-01-01"):
            bad = {**FULL, "metrics": [{"label": "Users", "value": "1",
                    "source": "self_reported", "as_of": bad_date}]}
            with self.assertRaises(ValueError):
                build_draft(bad)
        with self.assertRaises(ValueError):
            repo_metrics(".", "not-a-date")

    def test_ui_click_path_wired_to_listing_draft(self):
        # Core journey, not an orphan module: More rail -> Project pack
        # section -> Build button -> api("listing_draft") -> result +
        # copyable Markdown. Static proof; device UNVERIFIED.
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "kevoroom/static/index.html")) as fh:
            page = fh.read()
        with open(os.path.join(here, "kevoroom/static/app.js")) as fh:
            js = fh.read()
        with open(os.path.join(here,
                               "kevoroom/static/listing-pack.js")) as fh:
            pack = fh.read()
        self.assertNotIn('src="/listing-pack.js"', page)  # lazy, not deferred
        self.assertIn('lazy("listing-pack.js","lp-form"', js)
        self.assertIn('id="listing-h"', page)
        self.assertIn('id="lp-form"', page)
        for marker in ('"lp-build"', '"lp-copy"', '"lp-markdown"',
                       "Nothing is posted, priced, or signed"):
            self.assertIn(marker, pack)
        self.assertIn('"listing-h"', js)  # in the More group list
        self.assertIn('api("listing_draft",{spec})', pack)
        self.assertIn("buildListingPack", pack)
        self.assertIn("gen!==generation", pack)  # Forget fences late results
        self.assertIn('[id^=lp-]', js)  # clearDashboard clears the pack
        snippet = pack[pack.index("buildListingPack"):]
        self.assertNotIn("innerHTML", snippet)

    def test_signed_or_non_usd_metric_never_verifies_revenue(self):
        for value in ("-1000", "\u20ac1000", "1000 GBP", "+1000",
                      "1000/month", "1k", "1000 EUR"):
            spec = {**FULL, "monthly_revenue": 1000,
                    "revenue_verified": True, "age_months": 10,
                    "metrics": [{"label": "MRR", "value": value,
                                 "source": "provider_verified",
                                 "provider": "Stripe",
                                 "as_of": "2026-12-26"}]}
            with self.assertRaises(ValueError, msg=value):
                build_draft(spec)

    def test_plain_usd_amounts_verify_as_user_attributed_only(self):
        for value in ("1000", "$1,000", "1000 USD", "USD 1000.00"):
            spec = {**FULL, "monthly_revenue": 1000,
                    "revenue_verified": True, "age_months": 10,
                    "metrics": [{"label": "MRR", "value": value,
                                 "source": "provider_verified",
                                 "provider": "Stripe",
                                 "as_of": "2026-12-26"}]}
            d = build_draft(spec)
            self.assertEqual(
                d["revenue_verified_attribution"],
                "user-attributed; no provider receipt checked here")
            method = d["valuation"]["methods"][0]
            self.assertIn("user-attributed", method["method"])
            self.assertIn("unchecked here", method["basis"])
            self.assertEqual(method["range"], [24000, 48000])
            fit = {v["id"]: v for v in d["marketplaces"]}
            self.assertTrue(fit["trustmrr"]["fits_now"])
            self.assertIn("unchecked here",
                          " ".join(fit["trustmrr"]["caveats"]))
            self.assertIn("Caveat: revenue is user-attributed",
                          d["markdown"])
            self.assertIn("Caveat: revenue is user-attributed",
                          render_preview_html(d))
            self.assertNotIn("(provider-verified revenue)",
                             d["markdown"])

    def test_forget_resets_listing_selects_to_defaults(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "kevoroom/static/app.js")) as fh:
            js = fh.read()
        clear = js[js.index("function clearDashboard"):]
        clear = clear[:clear.index("\n}", clear.index("lp-")) + 2] \
            if "\n}" in clear else clear
        self.assertIn('n.id === "lp-intent" ? "showcase"', js)
        self.assertIn('n.id === "lp-metric-source" ? "self_reported"', js)
        self.assertIn('[id^=lp-]', js)

    def test_deferred_form_builds_every_field(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(
                here, "kevoroom/static/listing-pack.js")) as fh:
            pack = fh.read()
        harness = """
const byId=new Map();
function mk(tag){return{tag,children:[],value:'',textContent:'',
 append(...kids){kids.forEach(k=>{this.children.push(k);
   if(k&&k.id)byId.set(k.id,k);
   (k&&k.children||[]).forEach(c=>{if(c.id)byId.set(c.id,c)});});},
 setAttribute(k,v){this[k]=v},addEventListener(){},replaceChildren(){}};}
const form=mk('div');form.id='lp-form';byId.set('lp-form',form);
global.document={readyState:'complete',getElementById:id=>byId.get(id)||null,
 createElement:mk,createTextNode:t=>({textContent:t,children:[]}),
 addEventListener:(ev,fn)=>{global.__ready=fn}};
global.$=id=>document.getElementById(id);
global.el=(tag,text,cls)=>{const n=mk(tag);if(text)n.textContent=text;
 if(cls)n.className=cls;return n};
let generation=0;
""" + pack + """
const ids=['lp-intent','lp-name','lp-pitch','lp-desc','lp-works',
 'lp-notworks','lp-transfers','lp-stack','lp-handover','lp-shots',
 'lp-demo','lp-metric-label','lp-metric-value','lp-metric-source',
 'lp-metric-provider','lp-metric-asof','lp-revenue','lp-revmonths',
 'lp-age','lp-build','lp-copy','lp-result','lp-markdown'];
const missing=ids.filter(id=>!byId.has(id));
if(missing.length)throw new Error('missing '+missing);
if(byId.get('lp-intent').children[0].value!=='showcase')
 throw new Error('intent default');
if(byId.get('lp-metric-source').children[0].value!=='self_reported')
 throw new Error('source default');
if(!byId.get('lp-copy').disabled)throw new Error('copy enabled');
if(!byId.get('lp-markdown').readOnly)throw new Error('markdown editable');
console.log('form ok',ids.length);
"""
        result = subprocess.run(["node", "-e", harness],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("form ok", result.stdout)


    def test_owner_replacement_fences_listing_and_auth_attempts(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        harness = r"""
const assert = require("assert");
const fs = require("fs");
const path = process.argv[1];
const app = fs.readFileSync(path+"/kevoroom/static/app.js","utf8");
const listing = fs.readFileSync(path+"/kevoroom/static/listing-pack.js","utf8");
const code = fs.readFileSync(path+"/kevoroom/static/code.js","utf8");
const cutCode=(start,end)=>code.slice(code.indexOf(start),code.indexOf(end,code.indexOf(start)));
const cut=(start,end)=>app.slice(app.indexOf(start),app.indexOf(end,app.indexOf(start)));
const harness = `
const assert=require('assert');
const nodes=new Map();
function $(id){if(!nodes.has(id))nodes.set(id,{id,value:"",textContent:"",disabled:false,children:[],dataset:{},setAttribute(){},focus(){},append(...a){this.children.push(...a)},replaceChildren(){this.children=[];this.textContent=""},remove(){},select(){this.selected=true},addEventListener(event,fn){this[event]=fn}});return nodes.get(id)}
function el(tag,text){return {tag,textContent:text,children:[],append(){},addEventListener(){}}}
const document={readyState:"loading",querySelectorAll(selector){if(selector==="[id^=lp-]")return [...nodes.values()].filter(n=>n.id.startsWith("lp-"));return []},addEventListener(event,fn){this.ready=fn},dispatchEvent(){return true}};
global.document=document;const tokenKey="fixture-owner-key";
const store=new Map([[tokenKey,"fixture-A"]]);
const localStorage={getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)};
let generation=0,pendingOwner=null,paused=null,publicPaused=null,lastDashboard=null,activeView="all",askQuery="",activeAsk="";
let replayId="fixture-A-recording",replayView={},activeRepo="fixture-A-repo",botTemplates=[1],botsKilled=true,pillGen=0,pillTimer=null,pillTalkPending=false,pillState="idle",pillRecognition=null;
let renderedReplay=0;const renderReplay=()=>{renderedReplay++};const fill=()=>{},renderGitRepos=()=>{},scrollToId=()=>{};
let timerCalls=[];const setTimeout=fn=>{timerCalls.push(fn);return fn};const clearTimeout=()=>{};
const renderViews=()=>{};
const loads=[];
const load=async()=>{loads.push(localStorage.getItem(tokenKey));};
const setStatus=t=>{$("status").textContent=t;};
const fieldError=(n,m)=>setStatus(m);
let calls=[];
const fetch=(url,opts)=>new Promise((resolve,reject)=>{calls.push({url,owner:opts.headers.Authorization,ok:data=>resolve({ok:true,json:async()=>data}),fail:message=>reject(new Error(message))})});
let clipboard;
const navigator={clipboard:{writeText:()=>new Promise((resolve,reject)=>{clipboard={resolve,reject}})}};
`+cut("async function api(", "function taskCard(")+cut("function clearDashboard()", "async function decide(")+cut("async function loadReplay(", '$("replay-capture").addEventListener')+cutCode("async function loadLanes(", "async function loadCommit(")+cutCode("async function loadCommit(", '$("repo-register")')+cut("function renderPill(", "async function pillCall(")+cut("async function pillCall(", '$("pill-go").addEventListener')+cut('$("save").addEventListener', '$("refresh").addEventListener')+listing.slice(listing.indexOf("function lpLines"),listing.indexOf("let lpWired"))+listing.slice(listing.indexOf("let lpWired")).replace("  buildListingForm();","")+ `
(async()=>{
const tick=()=>new Promise(resolve=>setImmediate(resolve));
for(const id of ['lp-intent','lp-name','lp-pitch','lp-desc','lp-works','lp-notworks','lp-transfers','lp-stack','lp-handover','lp-shots','lp-demo','lp-metric-label','lp-metric-value','lp-metric-source','lp-metric-provider','lp-metric-asof','lp-revenue','lp-revmonths','lp-age','lp-markdown','lp-result','lp-copy','lp-build'])$(id);
document.ready();
$("lp-name").value="synthetic A project"; $("lp-markdown").value="synthetic A old pack";$("lp-copy").disabled=false;
for(const id of ["bots","desk-first-run","desk-what-leaves","ack-counts","commit-detail","replay-meta","replay-blueprint-out","pill-text","pill-lanes"])$(id).textContent="synthetic A panel";
const oldBuild=buildListingPack();const oldCall=calls.shift();
const oldGit=loadLanes("fixture-A-repo"),git=calls.shift();
const oldCommit=loadCommit("fixture-A-repo","synthetic-sha"),commit=calls.shift();
const oldReplay=loadReplay(null),replay=calls.shift();
const oldPill=pillSubmit("synthetic A pill"),pill=calls.shift();
const oldCopy=$("lp-copy").click();
pillRecognition={stop(){throw Error("synthetic inactive mic")}};
$("token").value="fixture-B";const switching=$("save").click();
const B=calls.shift();
assert.equal(B.owner,"Bearer fixture-B");
assert.equal(localStorage.getItem(tokenKey),null,"candidate not persisted before owner check");
assert.equal($("lp-name").value,"");assert.equal($("lp-markdown").value,"");assert($("lp-copy").disabled);
for(const id of ["bots","desk-first-run","desk-what-leaves","ack-counts","commit-detail","replay-meta","replay-blueprint-out","pill-text","pill-lanes"])assert.notEqual($(id).textContent,"synthetic A panel");
assert.equal(replayId,null);assert.equal(replayView,null);assert.equal(activeRepo,"");assert.equal(botTemplates.length,0);
B.ok({role:"owner"});await switching;
assert.equal(localStorage.getItem(tokenKey),"fixture-B");
oldCall.ok({markdown:"synthetic A private result",readiness:{ready:true}});
git.ok({repo:"synthetic A repo"});commit.ok({subject:"synthetic A private commit"});replay.ok({title:"synthetic A recording"});pill.ok({state:"confirm",label:"synthetic A pill",pill:"synthetic A private",lanes:[]});
await Promise.all([oldGit,oldCommit,oldReplay,oldPill]);
assert.equal(renderedReplay,0);assert.equal(timerCalls.length,0);assert.equal(calls.length,0);
assert.equal($("commit-detail").children.length,0);assert.equal($("lanes").children.length,0);assert.notEqual($("pill-text").textContent,"synthetic A private");
clipboard.reject(new Error("old copy"));await oldBuild;await oldCopy;
assert.equal($("lp-markdown").value,"");assert($("lp-copy").disabled);assert(!$("lp-markdown").selected);
assert.notEqual($("status").textContent,"Select and copy the Markdown pack.");
$("token").value="fixture-C";const C=$("save").click();const c=calls.shift();
$("token").value="fixture-D";const D=$("save").click();const d=calls.shift();
c.ok({role:"owner"});await C;assert.equal(localStorage.getItem(tokenKey),null);
d.fail("synthetic failure");await D;assert.equal(localStorage.getItem(tokenKey),"fixture-B");
$("token").value="fixture-E";const E=$("save").click();const e=calls.shift();
$("forget").click(); e.fail("stale failure");await E;assert.equal(localStorage.getItem(tokenKey),null);
assert.equal($("status").textContent,"Owner token forgotten on this device.");
$("token").value="fixture-F";const F=$("save").click();const f=calls.shift();
$("forget").click();f.ok({role:"owner"});await F;assert.equal(localStorage.getItem(tokenKey),null);
assert.equal($("status").textContent,"Owner token forgotten on this device.");
console.log("owner switch private boundary PASS");
})().catch(e=>{console.error(e);process.exitCode=1});
`;
eval(harness);
"""
        result = subprocess.run(["node", "-e", harness, here],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("owner switch private boundary PASS", result.stdout)

    def test_fresh_overview_save_without_more_open(self):
        # Regression: replay state was declared only in lazy more.js, so
        # clearDashboard() on the fresh-overview Save/Forget path (More
        # never opened) threw ReferenceError in strict mode after the
        # stored token was removed and before the candidate whoami.
        # This harness deliberately does NOT stub-declare replay state:
        # only the app.js shell top-level declarations cut below may
        # provide it, exactly as in the browser before any lazy load.
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        harness = r"""
const assert = require("assert");
const fs = require("fs");
const path = process.argv[1];
const app = fs.readFileSync(path+"/kevoroom/static/app.js","utf8");
const more = fs.readFileSync(path+"/kevoroom/static/more.js","utf8");
assert.equal((app.match(/let replayId = null, replayView = null;/g)||[]).length, 1,
             "shell app.js declares replay state exactly once");
assert.ok(!/let replayId/.test(more),
          "lazy more.js must not redeclare replay state");
const cut=(start,end)=>app.slice(app.indexOf(start),app.indexOf(end,app.indexOf(start)));
const harness = `
"use strict";
const assert=require('assert');
const nodes=new Map();
const document={getElementById(id){if(!nodes.has(id))nodes.set(id,{id,value:"",textContent:"",disabled:false,children:[],hidden:false,remove(){},replaceChildren(){this.children=[];this.textContent=""},addEventListener(event,fn){this[event]=fn}});return nodes.get(id)},querySelectorAll(){return []},dispatchEvent(){return true}};
global.document=document;
const store=new Map([["kevoroom-owner-token","fixture-A"]]);
const localStorage={getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)};
`+app.slice(0,app.indexOf("const reducedMotion"))+`
let botTemplates=[1],botsKilled=true,pillGen=0,pillTimer=null,pillTalkPending=false;
const renderPill=()=>{},renderViews=()=>{};
const setStatus=t=>{$("status").textContent=t;};
const fieldError=(n,m)=>setStatus(m);
let loads=0;const load=async()=>{loads++;};
let calls=[];
const fetch=async(url,opts)=>{calls.push({url,owner:opts.headers.Authorization,stored:localStorage.getItem(tokenKey)});return {ok:true,json:async()=>({role:"owner"})};};
`+cut("async function api(","function taskCard(")+cut("function clearDashboard()","async function decide(")+cut('$("save").addEventListener','$("refresh").addEventListener')+`
(async()=>{
for(const id of ["bots","replay-meta","summary"])$(id).textContent="synthetic A panel";
$("token").value="fixture-B";
await $("save").click();
assert.equal(calls.length,1,"candidate whoami reached on fresh overview");
assert.equal(calls[0].url,"/api/whoami");
assert.equal(calls[0].owner,"Bearer fixture-B");
assert.equal(calls[0].stored,null,"candidate not persisted before owner check");
assert.equal(localStorage.getItem(tokenKey),"fixture-B");
assert.equal(replayId,null);assert.equal(replayView,null);
assert.equal($("bots").textContent,"","prior-owner panel cleared");
assert.equal($("summary").textContent,"Sign in to see what needs you.");
assert.equal(loads,1);
replayId="fixture-recording";replayView={};
$("forget").click();
assert.equal(replayId,null);assert.equal(replayView,null);
assert.equal(localStorage.getItem(tokenKey),null);
assert.equal($("status").textContent,"Owner token forgotten on this device.");
console.log("fresh overview save PASS");
})().catch(e=>{console.error(e);process.exitCode=1});
`;
eval(harness);
"""
        result = subprocess.run(["node", "-e", harness, here],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("fresh overview save PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
