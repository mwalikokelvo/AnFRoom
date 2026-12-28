// Thumb-test runtime audit: real DOM hit areas in headless Chromium.
// Every tappable (rail/nav, panels, toolbox, forms, dialogs, icon
// buttons, chips, toggles, close X, checkboxes, segmented) is measured
// after opening the lazy toolbox and revealing hidden panels/dialogs,
// at desktop and mobile widths. Checkbox/radio glyphs are measured
// through their wrapping label, which is the real hit area.
// Fails under 44px; reports 44-47px (floor, not target: 48px).
// Neighbour overlap is checked in the natural state; the fixed
// listening pill floating over scrolled content is labelled, not
// counted as a neighbour clash. Harness only: device UNVERIFIED.
// Usage: CHROME=/path/to/chrome node tools/thumb_audit.mjs [width] [--shots DIR]
import {spawn} from 'node:child_process';
import {createServer} from 'node:http';
import {readFile, writeFile, mkdir} from 'node:fs/promises';
import {extname, join} from 'node:path';
const root = new URL('../kevoroom/static/', import.meta.url).pathname;
const types = {'.html':'text/html','.css':'text/css','.js':'text/javascript',
  '.svg':'image/svg+xml','.png':'image/png',
  '.webmanifest':'application/manifest+json','.woff2':'font/woff2'};
const server = createServer(async (req, res) => {
  let name = req.url === '/' ? 'index.html'
    : decodeURIComponent(req.url.slice(1).split('?')[0]);
  if (name.includes('..')) { res.writeHead(403); res.end(); return; }
  try {
    const body = await readFile(join(root, name));
    res.writeHead(200, {'Content-Type': types[extname(name)] || 'text/plain'});
    res.end(body);
  } catch { // API calls get an honest empty failure; panels still render.
    res.writeHead(404, {'Content-Type': 'application/json'});
    res.end('{"ok":false}');
  }
});
await new Promise(r => server.listen(0, '127.0.0.1', r));
const port = server.address().port;
const width = Number(process.argv[2] || 1280);
const shotsAt = process.argv.indexOf('--shots');
const shotsDir = shotsAt > -1 ? process.argv[shotsAt + 1] : null;
const chrome = process.env.CHROME || 'chromium';
const proc = spawn(chrome, ['--headless', '--disable-gpu', '--no-sandbox',
  '--remote-debugging-port=0', `--window-size=${width},1000`, 'about:blank'],
  {stdio: ['ignore', 'pipe', 'pipe']});
const wsUrl = await new Promise((resolve, reject) => {
  let buf = '';
  proc.stderr.on('data', d => { buf += d;
    const m = buf.match(/DevTools listening on (ws:\/\/\S+)/);
    if (m) resolve(m[1]); });
  proc.on('exit', () => reject(new Error('chrome exited: ' + buf.slice(-400))));
  setTimeout(() => reject(new Error('chrome start timeout')), 15000);
});
const ws = new WebSocket(wsUrl); await new Promise(r => ws.onopen = r);
let id = 0; const pending = new Map();
ws.onmessage = e => { const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } };
const send = (method, params = {}, sessionId) => new Promise(r => {
  const i = ++id; pending.set(i, r);
  ws.send(JSON.stringify({id: i, method, params,
    ...(sessionId ? {sessionId} : {})})); });
const {result: {targetId}} = await send('Target.createTarget', {url: 'about:blank'});
const {result: {sessionId}} = await send('Target.attachToTarget',
  {targetId, flatten: true});
const S = (m, p) => send(m, p, sessionId);
await S('Page.enable'); await S('Runtime.enable');
await S('Emulation.setDeviceMetricsOverride',
  {width, height: 1000, deviceScaleFactor: 1, mobile: false});
await S('Page.navigate', {url: `http://127.0.0.1:${port}/`});
await new Promise(r => setTimeout(r, 2500));
// Open the lazy toolbox (deferred JS stays deferred until asked).
await S('Runtime.evaluate', {expression:
  `document.querySelector('.rail button[data-group="more"]')?.click()`,
  returnByValue: true});
// Wait for deferred panels to build (load race would under-count).
for (let i = 0; i < 40; i++) {
  const {result} = await S('Runtime.evaluate', {expression:
    `['toolbox-app','seven-layers-app','stack-desk-app','drift-gates-app']` +
    `.every(id => { const e = document.getElementById(id);` +
    ` return !e || e.children.length > 0; })`, returnByValue: true});
  if (result.result.value) break;
  await new Promise(r => setTimeout(r, 250));
}
if (shotsDir) {
  await S('Runtime.evaluate', {expression: `(() => {
    const b = document.createElement('div');
    b.textContent = 'HARNESS screenshot - headless Chromium ${width}px, ' +
      'not a device; thumb proof UNVERIFIED';
    b.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:9999;' +
      'background:#7a5606;color:#fff;font:700 14px system-ui;' +
      'padding:8px 12px;text-align:center';
    document.body.append(b); window.scrollTo(0, 0); })()`,
    returnByValue: true});
  await new Promise(r => setTimeout(r, 400));
  const {result} = await S('Page.captureScreenshot', {format: 'png'});
  await mkdir(shotsDir, {recursive: true});
  const file = join(shotsDir,
    `thumb-${width < 640 ? 'mobile' : 'desktop'}-${width}-harness.png`);
  await writeFile(file, Buffer.from(result.data, 'base64'));
  console.error('screenshot', file);
  await S('Runtime.evaluate', {expression:
    `document.querySelector('body > div:last-child')?.remove()`,
    returnByValue: true});
}
const expr = `(() => {
  const SEL = 'button,a[href],input,select,textarea,summary,' +
    '[role=button],[tabindex]:not([tabindex="-1"]),.intake-drop,' +
    'audio[controls],video[controls]';
  const name = el => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') +
    (typeof el.className === 'string' && el.className
      ? '.' + el.className.trim().split(/\\s+/).join('.') : '') + ' "' +
    ((el.getAttribute && el.getAttribute('aria-label')) ||
     el.textContent || el.value || '').trim().replace(/\\s+/g, ' ')
     .slice(0, 36) + '"';
  const fixed = el => { for (let n = el; n; n = n.parentElement)
    if (getComputedStyle(n).position === 'fixed') return true; return false; };
  function measure(reveal) {
    if (reveal) {
      document.querySelectorAll('[hidden]')
        .forEach(e => e.removeAttribute('hidden'));
      document.querySelectorAll('dialog').forEach(d => {
        try { d.showModal(); } catch (e) { d.setAttribute('open', ''); } });
      document.querySelectorAll('details').forEach(d => d.open = true);
      document.querySelectorAll('*').forEach(e => {
        if (e.style && e.style.display === 'none') e.style.display = ''; });
    }
    const els = [...document.querySelectorAll(SEL)];
    const out = {total: els.length, visible: 0, lt48: [], lt44: [],
                 bare_check: [], by_tag: {}};
    for (const el of els) {
      if (el.type === 'hidden') continue;
      const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
      if (!r.width || !r.height || cs.display === 'none' ||
          cs.visibility === 'hidden') continue;
      out.visible++;
      out.by_tag[el.tagName] = (out.by_tag[el.tagName] || 0) + 1;
      let w = r.width, h = r.height, via = '';
      if (el.type === 'checkbox' || el.type === 'radio') {
        const lab = el.closest('label') || (el.id &&
          document.querySelector('label[for="' + CSS.escape(el.id) + '"]'));
        if (lab) { const lr = lab.getBoundingClientRect();
          w = Math.max(w, lr.width); h = Math.max(h, lr.height);
          via = ' via label'; }
        else out.bare_check.push(name(el) + ' ' +
          Math.round(w) + 'x' + Math.round(h));
      }
      if (w < 47.5 || h < 47.5) {
        const rec = name(el) + ' ' + Math.round(w) + 'x' +
          Math.round(h) + via;
        out.lt48.push(rec);
        if (w < 43.5 || h < 43.5) out.lt44.push(rec);
      }
    }
    return out;
  }
  const natural = measure(false);
  const vis = [...document.querySelectorAll(SEL)].filter(el => {
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return r.width && r.height && cs.display !== 'none' &&
      cs.visibility !== 'hidden' && el.type !== 'checkbox' &&
      el.type !== 'radio' && el.type !== 'hidden';
  });
  const overlaps = [], pill_over = [];
  for (let i = 0; i < vis.length; i++) for (let j = i + 1; j < vis.length; j++) {
    const a = vis[i], b = vis[j];
    if (a.contains(b) || b.contains(a)) continue;
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    const ox = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
    const oy = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
    if (ox > 2 && oy > 2) {
      const rec = name(a) + ' <> ' + name(b) + ' ' +
        Math.round(ox) + 'x' + Math.round(oy);
      (fixed(a) !== fixed(b) ? pill_over : overlaps).push(rec);
    }
  }
  const revealed = measure(true);
  return {width: innerWidth, natural, revealed,
          neighbour_overlaps: overlaps,
          fixed_overlay_over_content: pill_over.length};
})()`;
const {result} = await S('Runtime.evaluate',
  {expression: expr, awaitPromise: true, returnByValue: true});
if (result.exceptionDetails) {
  console.error(JSON.stringify(result.exceptionDetails, null, 1));
  process.exit(2);
}
const v = result.result.value;
console.log(JSON.stringify(v, null, 1));
ws.close(); proc.kill(); server.close();
if (v.revealed.lt44.length || v.revealed.bare_check.length ||
    v.neighbour_overlaps.length) process.exitCode = 1;
