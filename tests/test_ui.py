import pathlib
import unittest

STATIC = pathlib.Path(__file__).resolve().parents[1] / "kevoroom" / "static"
ROOT = STATIC.parents[1]


class UiGateTests(unittest.TestCase):
    def test_shell_groups_and_tokens(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        for text in ('class="rail"', 'data-group="overview"', 'data-group="work"',
                     'data-group="partners"', 'data-group="code"', 'data-group="more"'):
            self.assertIn(text, html)
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        for text in ("--space-3", "--radius", ".rail button[aria-pressed",
                     "prefers-reduced-motion", "body.contrast", "body.large"):
            self.assertIn(text, css)
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn("uiShell", app)
        self.assertNotIn("innerHTML", app)

    def test_every_section_mapped_once_and_mobile_a11y_kept(self):
        import re
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        headings = re.findall(r'<section[^>]*aria-labelledby="([^"]+)"', html)
        for h in headings:
            shell = app[app.index("const groups="):app.index("const owner=")]
            self.assertEqual(shell.count(f'"{h}"'), 1, h)
        self.assertNotIn(".top-actions button:not(#refresh){display:none}", css)
        self.assertIn("showGroupFor", app)
        self.assertIn('reducedMotion.matches?"auto":"smooth"', app)

    def test_original_identity_no_cosmic_clone(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        for banned in ("kevo-orb", "orbit-ring", "orbital-arc", "mini-orb",
                       'class="stars"', "One room.<br>Every partner in orbit"):
            self.assertNotIn(banned, html)
        self.assertNotIn('"planet"', app)
        self.assertNotIn("Moons:", app)
        for ours in ("Always &amp; Forever", "One room.<br>One table.",
                     "seat-grid", "arch-fleur", 'data-interface="table"'):
            self.assertIn(ours, html)
        for token in ("--green:#0b3d2e", "--gold:#b8860b", "--cream:#f7f1e3"):
            self.assertIn(token, css)
        for banned in (".stars", ".kevo-orb", ".planet", ".orbit-ring"):
            self.assertNotIn(banned, css)
        self.assertIn("body.contrast input", css)
        self.assertIn('"planets") name = "table"', app)

    def test_ui_gate_documented(self):
        ui = (ROOT / "UI.md").read_text(encoding="utf-8")
        self.assertIn("screenshot proof: desktop + mobile", ui)
        self.assertIn("Root cause", ui)


    def test_retention_preview_clears_on_forget(self):
        import json, shutil, subprocess
        app = (STATIC / 'app.js').read_text(encoding='utf-8')
        start = app.index('function clearDashboard()')
        clear = app[start:app.index('async function decide(',start)]
        # Handler externalized to lazy retention.js (Dec 30 shell
        # budget); same verbatim source, extracted from there.
        ret = (STATIC / 'retention.js').read_text(encoding='utf-8')
        start = ret.index('$("retention-run").addEventListener')
        handler = ret[start:]
        self.assertIn('"retention-out"', clear)
        self.assertIn('if (gen !== generation) return;', handler)
        if not shutil.which('node'):
            self.skipTest('Node unavailable; source guards checked')
        script = 'const clear=' + json.dumps(clear) + ';const handler=' + json.dumps(handler) + ';\n' + r'''
(async()=>{
const a=require('node:assert/strict');let generation=0,paused,publicPaused,lastDashboard,activeView,askQuery,activeAsk;
let replayId=null,replayView=null,activeRepo='',botTemplates=[],botsKilled=false;
let pillGen=0,pillTimer=null,pillTalkPending=false;
const renderPill=()=>{};
const nodes=new Map(),status=[];let resolve,reject;
const $=id=>{if(!nodes.has(id))nodes.set(id,{id,textContent:'',children:[],value:'90',append(x){this.children.push(x)},replaceChildren(){this.children=[];this.textContent=''},remove(){},addEventListener(_,f){this.click=f}});return nodes.get(id)};
const document={querySelectorAll:sel=>{a.equal(sel,'[id^=lp-]');return['lp-intent','lp-metric-source','lp-name','lp-markdown'].map($)}};
const renderViews=()=>{},setStatus=x=>status.push(x),el=(_,x)=>x,api=()=>new Promise((r,j)=>{resolve=r;reject=j});
const reset=eval('('+clear.trim()+')');eval(handler);
const data={totals:{eligible:2,protected:3,in_notice_window:0,overdue:2},domains:{tasks:{eligible:2,protected:3}}};
let run=$('retention-run');let p=run.click();resolve(data);await p;a.equal($('retention-out').children.length,2);
$('replay-picker').append({textContent:'fixture placeholder'});
reset();a.equal($('retention-out').children.length,0);
a.equal($('replay-picker').children.length,0);
a.equal($('lp-intent').value,'showcase');a.equal($('lp-metric-source').value,'self_reported');a.equal($('lp-name').value,'');a.equal($('lp-markdown').value,'');
p=run.click();reset();resolve(data);await p;a.equal($('retention-out').children.length,0);
p=run.click();reset();reject(Error('fixture'));await p;a.equal(status.length,0);
p=run.click();reject(Error('normal'));await p;a.deepEqual(status,['normal']);
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
        result = subprocess.run(['node','-e',script],capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_attention_fallback_is_generation_bound(self):
        import json, shutil, subprocess
        app = (STATIC / 'app.js').read_text(encoding='utf-8')
        start = app.index('async function load(quiet = false)')
        end = app.index('$("ask-form").addEventListener', start)
        source = app[start:end]
        self.assertIn('if (gen !== generation) return;  // forgotten while attention was loading', source)
        if not shutil.which('node'):
            self.skipTest('Node unavailable; source guard checked')
        script = 'const source=' + json.dumps(source) + ';\n' + r'''
async function check(forget, fail) {
  let generation=0, loading=null, pendingOwner=null, checkedUpdateGeneration=0, lastDashboard=null, paused=false, activeAsk='';
  const fills=[]; let rejectAttention,resolveAttention,beginAttention;
  const started=new Promise(r=>beginAttention=r), pending=new Promise((res,rej)=>{resolveAttention=res;rejectAttention=rej;});
  const d={summary:'fixture', decisions:[{title:'SYNTH_PRIVATE'}], needs_tasks:[], in_flight:[],blocked:[],done_today:[],presence:[],counts:{decisions:1,needs_tasks:0},generated_at:1};
  const api=async method=>{if(method==='dashboard')return d;if(method==='needs_you'){beginAttention();return pending;}throw Error(method);};
  const fill=(name,cards)=>fills.push([name,cards]); const document={activeElement:null}, $=()=>({textContent:''}), noop=()=>{};
  const setStatus=noop,checkForUpdate=noop,renderCounts=noop,renderTableSeats=noop,renderViews=noop,renderActivity=noop,renderWork=noop,renderRoutines=noop,renderNotifications=noop,renderGitRepos=noop,renderBoard=noop,renderSeats=noop,renderIntegrations=noop,renderGate=noop,renderAssists=noop,maybeNotify=noop,renderModeration=noop,applySearch=noop,loadOffline=noop,loadRecipes=noop,loadBots=noop,loadOptimizer=noop,loadDesk=noop,loadTracker=noop,loadPill=noop,loadReplay=noop,loadCatalogue=noop;
  const clearDashboard=()=>{generation++;fills.length=0;lastDashboard=null;}; const attentionCard=x=>x,decisionCard=x=>x,taskCard=x=>x,presenceCard=x=>x;
  const load=eval('('+source.trim()+')'), task=load(true); await started;
  if(forget)clearDashboard(); if(fail)rejectAttention(Error('fixture'));else resolveAttention({items:[{title:'SYNTH_PRIVATE'}],total:1});
  await task; return fills;
}
(async()=>{const a=require('node:assert/strict');a.deepEqual(await check(true,true),[]);a.deepEqual(await check(true,false),[]);a.ok((await check(false,true)).some(([name])=>name==='needs'));})().catch(e=>{console.error(e);process.exitCode=1;});
'''
        result=subprocess.run(['node','-e',script],capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)


if __name__ == "__main__":
    unittest.main()
class HouseMonoTests(unittest.TestCase):
    def test_mono_bundled_self_hosted_for_code_surfaces(self):
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        for name in ("AlwaysForeverMono-Regular.woff2", "AlwaysForeverMono-Bold.woff2"):
            self.assertIn(f'url("fonts/{name}")', css)
            data = (STATIC / "fonts" / name).read_bytes()
            self.assertGreater(len(data), 5000, name)
            self.assertEqual(data[:4], b"wOF2", name)
        self.assertIn(
            'code,kbd,samp,pre,.lane-dots,.diff-view{font-family:"Always Forever Mono",ui-monospace',
            css)
        import re
        self.assertNotRegex(css, r"@font-face[^}]*https?:")
        self.assertIn("Always Forever Mono", (STATIC / "fonts" / "OFL.txt").read_text(encoding="utf-8"))
