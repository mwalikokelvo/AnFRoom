"use strict";
/* Deferred intake: render file text as textContent, never HTML. */
(function () {
const root = document.getElementById("intake-app");
if (!root) return;
const tokenKey = "kevoroom-owner-token";
const ACCEPT = ".pdf,.mobi,.prc,.azw,.azw3,.txt,.text,.epub,.rtf," +
 ".fb2,.fb2.zip,.docx,.odt,.html,.htm,.md,.markdown,.cbz,.djvu,.zip," +
 ".mp3,.m4a,.m4b,.ogg,.opus,.wav,.flac,.jpg,.jpeg,.png,.webp," +
 "application/octet-stream";
const queue = [];
const seen = new Set();
let visit = new AbortController();
let listEpoch = 0, readEpoch = 0, picked = null;
const mediaBoxes = new Set();
const owner = () => localStorage.getItem(tokenKey) || "";
const stale = () => new Error("Intake changed.");
const context = () => ({visit, token: owner(), target: target()});
function live(ctx) {
 return ctx.visit === visit && !!ctx.token && ctx.token === owner() &&
  !!ctx.target && JSON.stringify(ctx.target) === JSON.stringify(target());
}
function el(tag, text, cls) {
 const n = document.createElement(tag);
 if (text) n.textContent = text;
 if (cls) n.className = cls;
 return n;
}
function button(text, cls) {
 const b = el("button", text, cls); b.type = "button"; return b;
}
async function api(ctx, method, args, valid = () => true) {
 const check = () => { if (!live(ctx) || !valid()) throw stale(); };
 check();
 const signal = ctx.visit.signal;
 for (let attempt = 0; ; attempt++) {
  check();
  const r = await fetch("/api/file_intake_" + method, {
   method: "POST", signal,
   headers: {"Content-Type": "application/json",
        "Authorization": "Bearer " + ctx.token},
   body: JSON.stringify({args: args || {}})
  });
  check();
  const data = await r.json().catch(() => ({}));
  check();
  if (r.ok) return data;
  if (r.status === 429 && attempt < 6) {
   const wait = Math.min(65, Math.max(1,
    Number(r.headers.get("Retry-After")) || 2 ** attempt));
   say("Rate limited — waiting " + wait + "s, then retrying…");
   await new Promise((resolve, reject) => {
    function abort() { clearTimeout(timer); reject(stale()); }
    const timer = setTimeout(() => {
     signal.removeEventListener("abort", abort); resolve();
    }, wait * 1000);
    signal.addEventListener("abort", abort, {once: true});
   });
   continue;
  }
  throw new Error(data.error || ("Request failed: " + r.status));
 }
}
const kindSel = document.createElement("select");
kindSel.id = "intake-kind";
kindSel.setAttribute("aria-label", "Attach to");
[["room", "Room"], ["task", "Task / errand"],
["workflow", "Workflow job"]].forEach(([v, label]) => {
 const o = el("option", label); o.value = v; kindSel.append(o);
});
const targetIn = document.createElement("input");
targetIn.id = "intake-target"; targetIn.type = "text";
targetIn.autocomplete = "off";
targetIn.placeholder = "Room name, or task / workflow id";
targetIn.setAttribute("aria-label", "Room name, or task / workflow id");
const targetRow = el("div", "", "row");
targetRow.append(kindSel, targetIn);
const drop = el("div", "", "intake-drop");
drop.tabIndex = 0; drop.setAttribute("role", "button");
drop.setAttribute("aria-label",
 "Drop books, documents, archives, audio or images here, or " +
 "press Enter to pick files");
drop.append(el("p", "Drop books · documents · archives · audio · images here"),
      el("p", "PDF MOBI/AZW3 EPUB TXT RTF FB2/FB2.ZIP DOCX ODT HTML " +
          "Markdown CBZ DjVu ZIP · MP3 M4A/M4B OGG Opus " +
          "WAV FLAC · JPG PNG WebP", "meta"),
      el("p", "or tap / press Enter to pick files. Text and " +
          "metadata are previewed before anything attaches. " +
          "Encrypted and public rooms refuse plaintext " +
          "intake honestly.", "meta"));
const picker = document.createElement("input");
picker.type = "file"; picker.multiple = true; picker.accept = ACCEPT;
picker.hidden = true; picker.id = "intake-picker";
picker.setAttribute("aria-label", "Pick files to attach");
const status = el("p", "", "meta");
status.setAttribute("role", "status"); status.setAttribute("aria-live", "polite");
const list = el("div", "", "intake-list");
const attachedHead = el("h3", "Attached here");
const attached = el("div", "", "intake-list");
const reader = el("pre", "", "intake-reader");
reader.hidden = true;
const readerMore = button("More text", "secondary");
readerMore.hidden = true;
const attachedMore = button("More attached", "ghost");
attachedMore.hidden = true;
root.append(targetRow, drop, picker, status, list,
      attachedHead, attached, attachedMore, reader, readerMore);
const reading = {fileId: null, offset: 0};
readerMore.onclick = async () => {
 const ctx = context(), epoch = readEpoch;
 if (!reading.fileId || !live(ctx) || readerMore.disabled) return;
 readerMore.disabled = true;
 const current = () => live(ctx) && epoch === readEpoch;
 try {
  const got = await api(ctx, "get",
   {file_id: reading.fileId, offset: reading.offset});
  if (!current()) return;
  reader.textContent += got.text;
  reading.offset = got.offset + got.text.length;
  readerMore.hidden = !got.more;
 } catch (e) { if (current()) say(e.message); }
 finally { if (current()) readerMore.disabled = false; }
};
function target() {
 const id = targetIn.value.trim();
 return id ? {target_kind: kindSel.value, target_id: id} : null;
}
function say(msg) { status.textContent = msg; }
function clearReader() {
 readEpoch++;
 reading.fileId = null; reading.offset = 0;
 reader.textContent = ""; reader.hidden = true;
 readerMore.hidden = true; readerMore.disabled = false;
}
function clearMedia(box) {
 for (const child of Array.from(box.children)) {
  if (child.tagName === "AUDIO") {
   try { child.pause(); } catch (_) {}
   child.removeAttribute("src");
   try { child.load(); } catch (_) {}
  } else if (child.tagName === "IMG") child.removeAttribute("src");
  else if (child.tagName === "A") child.removeAttribute("href");
 }
 if (box._url) URL.revokeObjectURL(box._url);
 box._url = null; box._epoch = (box._epoch || 0) + 1;
 box.replaceChildren(); mediaBoxes.delete(box);
}
function clearAttached() {
 listEpoch++;
 for (const box of mediaBoxes) clearMedia(box);
 attached.replaceChildren(); listOffset = 0;
 attachedMore.hidden = true; attachedMore.disabled = false;
 clearReader();
}
function invalidate() {
 visit.abort(); visit = new AbortController(); receipt = null;
 for (const item of queue) {
  item.cancelled = true; item.file = item.preview = item.session = null;
  item.row.replaceChildren();
 }
 queue.length = 0; seen.clear(); picked = null; picker.value = "";
 list.replaceChildren(); clearAttached(); say("");
}
function b64(buf) {
 const bytes = new Uint8Array(buf);
 let s = "";
 for (let i = 0; i < bytes.length; i += 0x8000)
  s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
 return btoa(s);
}
function unb64(str) {
 const bin = atob(str), bytes = new Uint8Array(bin.length);
 for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
 return bytes;
}
async function fetchRanged(ctx, current, method, args, size) {
 const parts = []; let offset = 0, meta = null;
 while (size == null || offset < size) {
  if (!current()) throw stale();
  const got = await api(ctx, method,
   {...args, offset, limit: 1048576}, current);
  if (!current()) throw stale();
  meta = got;
  const bytes = unb64(got.data);
  if (!bytes.length) break;
  parts.push(bytes); offset += bytes.length;
  if (!got.more) break;
 }
 return {meta, blob: new Blob(parts,
  {type: meta ? meta.content_type : "application/octet-stream"})};
}
function blobUrl(box, blob) {
 if (box._url) URL.revokeObjectURL(box._url);
 box._url = URL.createObjectURL(blob);
 return box._url;
}
async function showOriginal(ctx, rowLive, f, box) {
 if (!rowLive()) return;
 clearMedia(box); mediaBoxes.add(box);
 const epoch = box._epoch;
 const current = () => rowLive() && epoch === box._epoch;
 box.replaceChildren(el("p", "Loading original\u2026", "meta"));
 try {
  const {meta, blob} = await fetchRanged(ctx, current,
   "download", {file_id: f.id}, f.size);
  if (!current()) return;
  const url = blobUrl(box, blob);
  box.replaceChildren();
  const ctype = meta.content_type || "";
  if (ctype.startsWith("audio/")) {
   const audio = document.createElement("audio");
   audio.controls = true; audio.preload = "metadata";
   audio.src = url; audio.style.width = "100%";
   audio.setAttribute("aria-label", "Play " + f.filename);
   box.append(audio);
  } else if (ctype.startsWith("image/") && f.format !== "djvu") {
   const img = document.createElement("img");
   img.src = url; img.alt = f.filename;
   img.style.maxWidth = "100%";
   box.append(img);
  }
  const dl = el("a", "Download original", "meta");
  dl.href = url; dl.download = f.filename;
  box.append(dl);
 } catch (e) { if (current()) box.replaceChildren(el("p", e.message, "meta")); }
}
async function showCbzPage(ctx, rowLive, f, box, page) {
 if (!rowLive()) return;
 clearMedia(box); mediaBoxes.add(box);
 const epoch = box._epoch;
 const current = () => rowLive() && epoch === box._epoch;
 box.replaceChildren(el("p", "Loading page\u2026", "meta"));
 try {
  const {meta, blob} = await fetchRanged(ctx, current,
   "page", {file_id: f.id, page}, null);
  if (!current()) return;
  const url = blobUrl(box, blob);
  box.replaceChildren();
  const img = document.createElement("img");
  img.src = url; img.style.maxWidth = "100%";
  img.alt = f.filename + " page " + (meta.page + 1);
  const nav = el("div", "", "row");
  const prev = button("Previous page", "ghost");
  prev.disabled = meta.page <= 0;
  prev.onclick = () => { if (current()) showCbzPage(ctx, rowLive, f, box, meta.page - 1); };
  const next = button("Next page", "ghost");
  next.disabled = meta.page + 1 >= meta.pages;
  next.onclick = () => { if (current()) showCbzPage(ctx, rowLive, f, box, meta.page + 1); };
  nav.append(prev, el("span",
   "Page " + (meta.page + 1) + " of " + meta.pages +
   " \u00b7 " + meta.filename, "meta"), next);
  box.append(img, nav);
 } catch (e) { if (current()) box.replaceChildren(el("p", e.message, "meta")); }
}
function render(item) {
 if (!live(item.ctx)) return;
 item.row.replaceChildren();
 const head = el("div", "", "row");
 head.append(el("strong", item.file.name),
       el("span", item.state, "meta"));
 item.row.append(head);
 if (item.state === "uploading" || item.state === "queued") {
  const bar = document.createElement("progress");
  bar.max = 100; bar.value = item.pct || 0;
  bar.setAttribute("aria-label", "Upload progress for " + item.file.name);
  item.row.append(bar);
 }
 if (item.error) item.row.append(el("p", item.error, "meta"));
 if (item.preview) {
  const p = item.preview;
  const meta = Object.entries(p.metadata || {})
   .map(([k, v]) => k + ": " + v).join(" · ");
  item.row.append(el("p",
   p.format.toUpperCase() + " · " + p.chars + " chars" +
   (p.truncated ? " (truncated at cap)" : "") +
   (meta ? " · " + meta : ""), "meta"));
  if (p.original_label)
   item.row.append(el("p", p.original_label, "meta"));
  if (p.sections && p.sections.length)
   item.row.append(el("p", "Sections: " + p.sections
    .map((s) => s.title || "(untitled)").join(" · "), "meta"));
  const pre = el("pre", p.preview, "intake-reader");
  item.row.append(pre);
 }
 const actions = el("div", "", "row");
 if (item.state === "preview") {
  const attach = button(
   item.committing ? "Attaching…" : "Attach", "secondary");
  attach.disabled = !!item.committing;
  attach.onclick = () => commit(item);
  actions.append(attach);
 }
 if (["uploading", "queued", "preview"].includes(item.state)) {
  const cancel = button("Cancel", "ghost");
  cancel.disabled = !!item.committing;
  cancel.onclick = () => cancelItem(item);
  actions.append(cancel);
 }
 if (item.state === "error" || item.state === "cancelled") {
  const retry = button("Retry", "secondary");
  retry.onclick = () => {
   if (!live(item.ctx)) return;
   item.state = "queued"; item.error = "";
   item.cancelled = false; seen.add(item.key); render(item); pump();
  };
  actions.append(retry);
 }
 if (actions.children.length) item.row.append(actions);
}
async function cancelItem(item) {
 if (!live(item.ctx) || item.committing || item.cancelled) return;
 item.cancelled = true; item.run++;
 const session = item.session;
 if (session) {
  try { await api(item.ctx, "cancel", {session_id: session}); }
  catch (_) {}
 }
 if (!live(item.ctx)) return;
 item.session = null; item.state = "cancelled"; item.preview = null;
 seen.delete(item.key); render(item);
}
async function sniffName(item, active) {
 if (/\.(pdf|mobi|prc|azw|azw3|txt|text|epub|rtf|fb2|docx|odt|html|htm|md|markdown|cbz|djvu|zip|mp3|m4a|m4b|ogg|opus|wav|flac|jpg|jpeg|png|webp)$/i.test(item.file.name))
  return;
 const head = new Uint8Array(
  await item.file.slice(0, 8192).arrayBuffer());
 if (!active()) return;
 const text = new TextDecoder("utf-8", {fatal: false}).decode(head);
 let ext = "";
 if (text.startsWith("%PDF-")) ext = ".pdf";
 else if (text.trimStart().startsWith("{\\rtf")) ext = ".rtf";
 else if (text.slice(60, 68) === "BOOKMOBI") ext = ".mobi";
 else if (text.includes("FictionBook")) ext = ".fb2";
 else if (text.startsWith("AT&TFORM")) ext = ".djvu";
 else if (head[0] === 0xff && head[1] === 0xd8) ext = ".jpg";
 else if (text.startsWith("ID3") ||
     (head[0] === 0xff && (head[1] & 0xe0) === 0xe0)) ext = ".mp3";
 else if (text.startsWith("fLaC")) ext = ".flac";
 else if (text.startsWith("OggS"))
  ext = text.includes("OpusHead") ? ".opus" : ".ogg";
 else if (text.startsWith("RIFF") && text.slice(8, 12) === "WAVE")
  ext = ".wav";
 else if (text.startsWith("RIFF") && text.slice(8, 12) === "WEBP")
  ext = ".webp";
 else if (text.slice(4, 8) === "ftyp")
  ext = text.slice(8, 11) === "M4B" ? ".m4b" : ".m4a";
 else if (head[0] === 0x89 && text.slice(1, 4) === "PNG") ext = ".png";
 else if (/^\s*(<!doctype html|<html)/i.test(text)) ext = ".html";
 if (ext) item.file = new File([item.file], item.file.name + ext,
                {type: item.file.type});
}
async function upload(item, run) {
 const ctx = item.ctx;
 const active = () => live(ctx) && !item.cancelled && item.run === run;
 await sniffName(item, active);
 if (!active()) return;
 const begin = await api(ctx, "begin",
  {...ctx.target, filename: item.file.name, size: item.file.size}, active);
 if (!active()) return;
 item.session = begin.session_id;
 const size = begin.chunk_size;
 for (let i = 0; i < begin.chunks; i++) {
  if (!active()) return;
  const slice = item.file.slice(i * size, (i + 1) * size);
  const bytes = await slice.arrayBuffer();
  if (!active()) return;
  await api(ctx, "chunk",
   {session_id: item.session, idx: i, data: b64(bytes)}, active);
  if (!active()) return;
  item.pct = Math.round(((i + 1) / begin.chunks) * 100);
  render(item);
 }
 if (!active()) return;
 const preview = await api(ctx, "preview", {session_id: item.session}, active);
 if (!active()) return;
 item.preview = preview; item.state = "preview"; render(item);
 say("Preview ready for " + item.file.name + " — attach when it looks right.");
}
async function commit(item) {
 const ctx = item.ctx;
 if (!live(ctx) || item.committing || item.state !== "preview") return;
 item.committing = true; item.error = ""; render(item);
 try {
  const out = await api(ctx, "commit",
   {session_id: item.session, sha256: item.preview.sha256});
  if (!live(ctx)) return;
  item.session = null; item.state = "attached";
  seen.delete(item.key);
  item.error = out.duplicate
   ? "Already attached here (duplicate) — nothing stored twice." : "";
  render(item); loadAttached();
  say("Attached " + item.file.name + ".");
 } catch (e) {
  if (live(ctx)) { item.error = e.message; render(item); }
 } finally {
  if (live(ctx)) {
   item.committing = false;
   if (item.state === "preview") render(item);
  }
 }
}
let pumping = null;
async function pump() {
 const ctx = context();
 if (!live(ctx) || pumping === ctx.visit) return;
 pumping = ctx.visit;
 try {
  for (const item of queue) {
   if (!live(ctx)) break;
   if (!live(item.ctx) || item.state !== "queued") continue;
   item.state = "uploading"; item.cancelled = false; render(item);
   const run = ++item.run;
   try { await upload(item, run); }
   catch (e) {
    if (!live(item.ctx) || item.run !== run) continue;
    if (item.session && !item.cancelled) {
     try { await api(item.ctx, "cancel",
             {session_id: item.session}); }
     catch (_) {}
     if (!live(item.ctx) || item.run !== run) continue;
     item.session = null;
    }
    if (!item.cancelled) {
     item.state = "error"; item.error = e.message; render(item);
    }
   }
  }
 } finally {
  if (pumping === ctx.visit) {
   pumping = null;
   if (live(ctx) && queue.some((item) => item.state === "queued")) pump();
  }
 }
}
function addFiles(files, ctx = context()) {
 if (!live(ctx)) {
  if (ctx.visit === visit) say("Choose a room and verify the owner before adding files.");
  return;
 }
 let added = 0;
 const t = ctx.target;
 for (const file of files) {
  const key = t.target_kind + "|" + t.target_id + "|" +
   file.name + "|" + file.size + "|" + file.lastModified;
  if (seen.has(key)) { say("Skipped duplicate " + file.name + "."); continue; }
  seen.add(key);
  const item = {file, key, ctx, state: "queued", pct: 0, run: 0,
         session: null, preview: null, error: "",
         cancelled: false, committing: false,
         row: el("div", "", "intake-item")};
  queue.push(item); list.append(item.row); render(item); added++;
 }
 if (added) pump();
}
const PAGE = 50;
let listOffset = 0;
async function loadAttached(more) {
 if (!more) clearAttached();
 const ctx = context(), epoch = listEpoch;
 const current = () => live(ctx) && epoch === listEpoch;
 if (!current() || attachedMore.disabled) return;
 attachedMore.disabled = true;
 let rows;
 try {
  rows = await api(ctx, "list",
   {...ctx.target, limit: PAGE, offset: listOffset});
 } catch (e) {
  if (current()) {
   attachedMore.hidden = true;
   if (!more) attached.append(el("p", e.message, "meta"));
   else say(e.message);
  }
  return;
 } finally { if (current()) attachedMore.disabled = false; }
 if (!current()) return;
 if (!rows.length && !more) {
  attached.append(el("p", "Nothing attached here yet.", "meta"));
 }
 listOffset += rows.length;
 attachedMore.hidden = rows.length < PAGE;
 for (const f of rows) {
  const row = el("div", "", "intake-item");
  const title = (f.metadata && f.metadata.title) || f.filename;
  row.append(el("strong", title),
       el("p", f.format.toUpperCase() + " · " + f.filename +
           " · " + f.chars + " chars" +
           (f.truncated ? " (truncated at cap)" : ""), "meta"));
  if (f.original_label)
   row.append(el("p", f.original_label, "meta"));
  const mediaBox = el("div", "", "intake-media");
  const read = button("Read extracted text", "secondary");
  read.onclick = async () => {
   if (!current()) return;
   clearReader();
   const rev = readEpoch;
   const readLive = () => current() && rev === readEpoch;
   try {
    const got = await api(ctx, "get", {file_id: f.id});
    if (!readLive()) return;
    reader.textContent = got.text;
    reader.hidden = false;
    reading.fileId = f.id;
    reading.offset = got.offset + got.text.length;
    readerMore.hidden = !got.more;
   } catch (e) { if (readLive()) say(e.message); }
  };
  const del = button("Delete", "ghost");
  del.onclick = async () => {
   if (!current() || !window.confirm("Delete attachment " + f.filename + "?") ||
     !current()) return;
   try {
    await api(ctx, "delete", {file_id: f.id});
    if (!current()) return;
    say("Deleted " + f.filename + ".");
    loadAttached();
   } catch (e) { if (current()) say(e.message); }
  };
  const actions = el("div", "", "row");
  if (f.has_original) {
   const isAudio = ["mp3", "m4a", "m4b", "ogg", "opus", "wav",
           "flac"].includes(f.format);
   const isImage = ["jpg", "png", "webp"].includes(f.format);
   const open = button(
    isAudio ? "Play" : isImage ? "View"
     : f.format === "cbz" ? "View pages"
     : "Download original", "secondary");
   open.onclick = () => f.format === "cbz"
    ? showCbzPage(ctx, current, f, mediaBox, 0)
    : showOriginal(ctx, current, f, mediaBox);
   actions.append(open);
  }
  actions.append(read, del);
  row.append(actions, mediaBox); attached.append(row);
 }
}
attachedMore.onclick = () => loadAttached(true);
let stamp = JSON.stringify(target());
function targetChanged() {
 const next = JSON.stringify(target());
 if (next === stamp) return;
 stamp = next;
 invalidate();
}
kindSel.onchange = () => { targetChanged(); loadAttached(); };
targetIn.oninput = targetChanged;
targetIn.onchange = () => { targetChanged(); loadAttached(); };
function pick() {
 const ctx = context();
 if (!live(ctx)) { say("Choose a room and verify the owner first."); return; }
 picked = ctx; picker.click();
}
drop.onclick = pick;
drop.onkeydown = (e) => {
 if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); }
};
picker.onchange = () => {
 if (picked && live(picked)) addFiles(picker.files, picked);
 picked = null; picker.value = "";
};
["dragover", "drop"].forEach((name) =>
 window.addEventListener(name, (e) => e.preventDefault()));
drop.addEventListener("dragenter", (e) => {
 e.preventDefault(); drop.classList.add("intake-over");
});
drop.addEventListener("dragleave", () => drop.classList.remove("intake-over"));
drop.addEventListener("dragover", (e) => {
 e.preventDefault();
 if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
});
drop.addEventListener("drop", (e) => {
 e.preventDefault(); drop.classList.remove("intake-over");
 if (e.dataTransfer) addFiles(e.dataTransfer.files);
});
// Native receipt is issued before URI I/O. Upload needs a fresh destination tap.
let receipt = null, sharedFiles = [];
function shareCurrent(id) {
 return !!receipt && receipt.id === id &&
  receipt.visit === visit && receipt.token === owner();
}
window.kevoIntakeShareBegin = () => {
 if (!owner()) return null;
 const id = Array.from(crypto.getRandomValues(new Uint8Array(16)),
  n => n.toString(16).padStart(2, "0")).join("");
 receipt = {id, token: owner(), visit, name: "", parts: []};
 return id;
};
window.kevoIntakeShareCurrent = shareCurrent;
const shareBtn = button("Preview shared files for selected destination", "secondary");
shareBtn.hidden = true;
const discardBtn = button("Discard shared files", "ghost");
discardBtn.hidden = true;
root.append(shareBtn, discardBtn);
function clearShare() {
 receipt = null; sharedFiles = []; shareBtn.hidden = discardBtn.hidden = true;
}
shareBtn.onclick = () => {
 const ctx = context();
 if (!live(ctx)) { say("Choose a destination and verify the owner first."); return; }
 const files = sharedFiles.filter((entry) => entry.token === ctx.token).map((entry) => entry.file);
 if (!files.length) { clearShare(); return; }
 if (!window.confirm("Preview shared files for " + ctx.target.target_kind + " " + ctx.target.target_id + "?")) return;
 if (!live(ctx)) return;
 clearShare(); addFiles(files, ctx);
};
discardBtn.onclick = () => { clearShare(); say("Shared files discarded from this view."); };
window.kevoIntakeOwnerChanged = () => {
 invalidate(); clearShare();
 targetIn.value = ""; kindSel.value = "room";
 stamp = "null";
};
window.addEventListener("storage", (event) => {
 if (event.key === tokenKey || event.key === null) window.kevoIntakeOwnerChanged();
});
window.kevoIntakeShared = (id, name, part, done) => {
 if (!shareCurrent(id)) return;
 if (name) { receipt.name = name; receipt.parts = []; }
 if (!receipt.name) return;
 if (part) receipt.parts.push(part);
 if (!done) return;
 const bytes = unb64(receipt.parts.join(""));
 sharedFiles.push({token: receipt.token, file: new File([bytes], receipt.name)});
 receipt.name = ""; receipt.parts = [];
 shareBtn.hidden = discardBtn.hidden = false;
 say("Shared files ready — choose and confirm a destination before preview.");
};
})();
