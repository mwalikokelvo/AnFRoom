"use strict";
/* Drag-and-drop file intake (PDF/MOBI/TXT/EPUB/RTF/FB2), deferred
   so the shell budget is untouched. All file-derived text renders
   via textContent only. Chunks ride the JSON API; a missed drop
   never navigates the browser away. */
(function () {
  const root = document.getElementById("intake-app");
  if (!root) return;
  const tokenKey = "kevoroom-owner-token";
  const ACCEPT = ".pdf,.mobi,.prc,.azw,.txt,.text,.epub,.rtf,.fb2";
  const queue = [];       // {file,state,session,preview,error,row,...}
  const seen = new Set(); // client-side dedupe name|size|lastModified

  function el(tag, text, cls) {
    const n = document.createElement(tag);
    if (text) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  }
  async function api(method, args) {
    const token = localStorage.getItem(tokenKey) || "";
    if (!token) throw new Error("Enter your owner token first (above).");
    const r = await fetch("/api/" + method, {
      method: "POST",
      headers: {"Content-Type": "application/json",
                "Authorization": "Bearer " + token},
      body: JSON.stringify({args: args || {}})
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || ("Request failed: " + r.status));
    return data;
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
    "Drop PDF, MOBI, TXT, EPUB, RTF or FB2 files here, or press " +
    "Enter to pick files");
  drop.append(el("p", "Drop PDF · MOBI · TXT · EPUB · RTF · FB2 here"),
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
  root.append(targetRow, drop, picker, status, list,
              attachedHead, attached, reader);

  function target() {
    const id = targetIn.value.trim();
    if (!id) throw new Error("Name the room (or task/workflow id) first.");
    return {target_kind: kindSel.value, target_id: id};
  }
  function say(msg) { status.textContent = msg; }

  function b64(buf) {
    const bytes = new Uint8Array(buf);
    let s = "";
    for (let i = 0; i < bytes.length; i += 0x8000)
      s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(s);
  }

  function render(item) {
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
      if (p.sections && p.sections.length)
        item.row.append(el("p", "Sections: " + p.sections
          .map((s) => s.title || "(untitled)").join(" · "), "meta"));
      const pre = el("pre", p.preview, "intake-reader");
      item.row.append(pre);
    }
    const actions = el("div", "", "row");
    if (item.state === "preview") {
      const attach = el("button", "Attach", "secondary");
      attach.type = "button";
      attach.onclick = () => commit(item);
      actions.append(attach);
    }
    if (["uploading", "queued", "preview"].includes(item.state)) {
      const cancel = el("button", "Cancel", "ghost");
      cancel.type = "button";
      cancel.onclick = () => cancelItem(item);
      actions.append(cancel);
    }
    if (item.state === "error" || item.state === "cancelled") {
      const retry = el("button", "Retry", "secondary");
      retry.type = "button";
      retry.onclick = () => { item.state = "queued"; item.error = "";
                              render(item); pump(); };
      actions.append(retry);
    }
    if (actions.children.length) item.row.append(actions);
  }

  async function cancelItem(item) {
    item.cancelled = true;
    if (item.session) {
      try { await api("file_intake_cancel", {session_id: item.session}); }
      catch (e) { /* already gone */ }
      item.session = null;
    }
    item.state = "cancelled"; item.preview = null; render(item);
  }

  async function upload(item) {
    const t = target();
    const begin = await api("file_intake_begin",
      {...t, filename: item.file.name, size: item.file.size});
    item.session = begin.session_id;
    const size = begin.chunk_size;
    for (let i = 0; i < begin.chunks; i++) {
      if (item.cancelled) return;
      const slice = item.file.slice(i * size, (i + 1) * size);
      await api("file_intake_chunk", {session_id: item.session, idx: i,
                                      data: b64(await slice.arrayBuffer())});
      item.pct = Math.round(((i + 1) / begin.chunks) * 100);
      render(item);
    }
    if (item.cancelled) return;
    item.preview = await api("file_intake_preview",
                             {session_id: item.session});
    item.state = "preview"; render(item);
    say("Preview ready for " + item.file.name + " — attach when it looks right.");
  }

  async function commit(item) {
    try {
      const out = await api("file_intake_commit",
        {session_id: item.session, sha256: item.preview.sha256});
      item.session = null; item.state = "attached";
      item.error = out.duplicate
        ? "Already attached here (duplicate) — nothing stored twice." : "";
      render(item); loadAttached();
      say("Attached " + item.file.name + ".");
    } catch (e) {
      item.state = "error"; item.error = e.message; render(item);
    }
  }

  let pumping = false;
  async function pump() {
    if (pumping) return;
    pumping = true;
    try {
      for (const item of queue) {
        if (item.state !== "queued") continue;
        item.state = "uploading"; item.cancelled = false; render(item);
        try { await upload(item); }
        catch (e) {
          if (!item.cancelled) {
            item.state = "error"; item.error = e.message; render(item);
          }
        }
      }
    } finally { pumping = false; }
  }

  function addFiles(files) {
    let added = 0;
    for (const file of files) {
      const key = file.name + "|" + file.size + "|" + file.lastModified;
      if (seen.has(key)) { say("Skipped duplicate " + file.name + "."); continue; }
      seen.add(key);
      const item = {file, state: "queued", pct: 0, session: null,
                    preview: null, error: "", cancelled: false,
                    row: el("div", "", "intake-item")};
      queue.push(item); list.append(item.row); render(item); added++;
    }
    if (added) pump();
  }

  async function loadAttached() {
    attached.replaceChildren();
    let rows;
    try { rows = await api("file_intake_list", target()); }
    catch (e) { attached.append(el("p", e.message, "meta")); return; }
    if (!rows.length) {
      attached.append(el("p", "Nothing attached here yet.", "meta"));
      return;
    }
    for (const f of rows) {
      const row = el("div", "", "intake-item");
      const title = (f.metadata && f.metadata.title) || f.filename;
      row.append(el("strong", title),
                 el("p", f.format.toUpperCase() + " · " + f.filename +
                         " · " + f.chars + " chars", "meta"));
      const read = el("button", "Read extracted text", "secondary");
      read.type = "button";
      read.onclick = async () => {
        try {
          const got = await api("file_intake_get", {file_id: f.id});
          reader.textContent = got.text +
            (got.more ? "\n\n… more text stored; page with offset." : "");
          reader.hidden = false;
        } catch (e) { say(e.message); }
      };
      row.append(read); attached.append(row);
    }
  }
  kindSel.onchange = loadAttached;
  targetIn.onchange = loadAttached;

  drop.onclick = () => picker.click();
  drop.onkeydown = (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); picker.click(); }
  };
  picker.onchange = () => { addFiles(picker.files); picker.value = ""; };

  // A missed drop must never navigate the token-holding shell away.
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

  // Android share-sheet bridge: MainActivity streams the shared file
  // in as base64 pieces; assembled here into the same queue.
  const shared = {name: "", parts: []};
  window.kevoIntakeShared = function (name, part, done) {
    if (name) { shared.name = name; shared.parts = []; }
    if (part) shared.parts.push(part);
    if (!done) return;
    const bin = atob(shared.parts.join(""));
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    addFiles([new File([bytes], shared.name || "shared-file")]);
    say("Shared file queued — name the room, then it previews.");
    shared.parts = [];
  };
})();
