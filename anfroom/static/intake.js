"use strict";
/* Drag-and-drop file intake (PDF/MOBI/TXT/EPUB/RTF/FB2), deferred
   so the shell budget is untouched. All file-derived text renders
   via textContent only. Chunks ride the JSON API; a missed drop
   never navigates the browser away. */
(function () {
  const root = document.getElementById("intake-app");
  if (!root) return;
  const tokenKey = "anfroom-owner-token";
  const ACCEPT = ".pdf,.mobi,.prc,.azw,.azw3,.txt,.text,.epub,.rtf," +
    ".fb2,.fb2.zip,.docx,.odt,.html,.htm,.md,.markdown,.cbz,.djvu,.zip," +
    ".mp3,.m4a,.m4b,.ogg,.opus,.wav,.flac,.jpg,.jpeg,.png,.webp," +
    "application/octet-stream"; // MOBI/FB2 often arrive as octet-stream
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
    for (let attempt = 0; ; attempt++) {
      const r = await fetch("/api/" + method, {
        method: "POST",
        headers: {"Content-Type": "application/json",
                  "Authorization": "Bearer " + token},
        body: JSON.stringify({args: args || {}})
      });
      const data = await r.json().catch(() => ({}));
      if (r.ok) return data;
      if (r.status === 429 && attempt < 6) {
        // Honor Retry-After; chunked uploads ride out the window
        // instead of dying mid-file.
        const wait = Math.min(65, Math.max(1,
          Number(r.headers.get("Retry-After")) || 2 ** attempt));
        say("Rate limited — waiting " + wait + "s, then retrying…");
        await new Promise((res) => setTimeout(res, wait * 1000));
        continue;
      }
      throw new Error(data.error || ("Request failed: " + r.status));
    }
  }

  const kindLabel = el("label", "Attach to");
  kindLabel.htmlFor = "intake-kind";
  const kindSel = document.createElement("select");
  kindSel.id = "intake-kind";
  [["room", "Room"], ["task", "Task / errand"],
   ["workflow", "Workflow job"]].forEach(([v, label]) => {
    const o = el("option", label); o.value = v; kindSel.append(o);
  });
  const targetLabel = el("label", "Room name, or task / workflow id");
  targetLabel.htmlFor = "intake-target";
  const targetIn = document.createElement("input");
  targetIn.id = "intake-target"; targetIn.type = "text";
  targetIn.autocomplete = "off";
  targetIn.placeholder = "Room name, or task / workflow id";
  const targetRow = el("div", "", "row");
  targetRow.append(kindLabel, kindSel, targetLabel, targetIn);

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
  const readerMore = el("button", "More text", "secondary");
  readerMore.type = "button"; readerMore.hidden = true;
  const attachedMore = el("button", "More attached", "ghost");
  attachedMore.type = "button"; attachedMore.hidden = true;
  root.append(targetRow, drop, picker, status, list,
              attachedHead, attached, attachedMore, reader, readerMore);
  const reading = {fileId: null, offset: 0};
  readerMore.onclick = async () => {
    if (!reading.fileId) return;
    readerMore.disabled = true;
    try {
      const got = await api("file_intake_get",
        {file_id: reading.fileId, offset: reading.offset});
      reader.textContent += got.text;
      reading.offset = got.offset + got.text.length;
      readerMore.hidden = !got.more;
    } catch (e) { say(e.message); }
    readerMore.disabled = false;
  };

  function target() {
    const id = targetIn.value.trim();
    if (!id) throw new Error("Name the room (or task/workflow id) first.");
    return {target_kind: kindSel.value, target_id: id};
  }
  function targetOrNull() {
    try { return target(); } catch (e) { return null; }
  }
  function say(msg) { status.textContent = msg; }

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
  async function fetchRanged(method, args, size) {
    // Ranged base64 download mirroring the chunked upload; the
    // assembled Blob never needs a token-bearing URL.
    const parts = []; let offset = 0, meta = null;
    while (size == null || offset < size) {
      const got = await api(method,
        {...args, offset, limit: 1048576});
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
  async function showOriginal(f, box) {
    box.replaceChildren(el("p", "Loading original\u2026", "meta"));
    try {
      const {meta, blob} = await fetchRanged(
        "file_intake_download", {file_id: f.id}, f.size);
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
    } catch (e) { box.replaceChildren(el("p", e.message, "meta")); }
  }
  async function showCbzPage(f, box, page) {
    box.replaceChildren(el("p", "Loading page\u2026", "meta"));
    try {
      const {meta, blob} = await fetchRanged(
        "file_intake_page", {file_id: f.id, page}, null);
      const url = blobUrl(box, blob);
      box.replaceChildren();
      const img = document.createElement("img");
      img.src = url; img.style.maxWidth = "100%";
      img.alt = f.filename + " page " + (meta.page + 1);
      const nav = el("div", "", "row");
      const prev = el("button", "Previous page", "ghost");
      prev.type = "button"; prev.disabled = meta.page <= 0;
      prev.onclick = () => showCbzPage(f, box, meta.page - 1);
      const next = el("button", "Next page", "ghost");
      next.type = "button"; next.disabled = meta.page + 1 >= meta.pages;
      next.onclick = () => showCbzPage(f, box, meta.page + 1);
      nav.append(prev, el("span",
        "Page " + (meta.page + 1) + " of " + meta.pages +
        " \u00b7 " + meta.filename, "meta"), next);
      box.append(img, nav);
    } catch (e) { box.replaceChildren(el("p", e.message, "meta")); }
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
      const attach = el("button",
        item.committing ? "Attaching…" : "Attach", "secondary");
      attach.type = "button";
      attach.disabled = !!item.committing;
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
                              item.target = targetOrNull();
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
    item.state = "cancelled"; item.preview = null;
    seen.delete(item.key); render(item);
  }

  async function sniffName(item) {
    // Extensionless shares/picks (MOBI/FB2 as octet-stream): name
    // the format from magic bytes so begin does not refuse it.
    if (/\.(pdf|mobi|prc|azw|azw3|txt|text|epub|rtf|fb2|docx|odt|html|htm|md|markdown|cbz|djvu|zip|mp3|m4a|m4b|ogg|opus|wav|flac|jpg|jpeg|png|webp)$/i.test(item.file.name))
      return;
    const head = new Uint8Array(
      await item.file.slice(0, 8192).arrayBuffer());
    const text = new TextDecoder("utf-8", {fatal: false}).decode(head);
    let ext = "";
    if (text.startsWith("%PDF-")) ext = ".pdf";
    // PK containers (EPUB/DOCX/ODT/CBZ/ZIP) stay extensionless:
    // the server classifies by container contents, not a guess.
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
  async function upload(item) {
    if (!item.target) item.target = target();
    await sniffName(item);
    const begin = await api("file_intake_begin",
      {...item.target, filename: item.file.name, size: item.file.size});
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
    if (item.committing || item.state !== "preview") return;
    item.committing = true; item.error = ""; render(item);
    try {
      const out = await api("file_intake_commit",
        {session_id: item.session, sha256: item.preview.sha256});
      item.session = null; item.state = "attached";
      seen.delete(item.key);
      item.error = out.duplicate
        ? "Already attached here (duplicate) — nothing stored twice." : "";
      render(item); loadAttached();
      say("Attached " + item.file.name + ".");
    } catch (e) {
      // Back to preview: attach again (e.g. after freeing quota) or
      // cancel; a second click can never overwrite attached state.
      item.error = e.message; render(item);
    } finally {
      item.committing = false;
      if (item.state === "preview") render(item);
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
          if (item.session) {
            try { await api("file_intake_cancel",
                            {session_id: item.session}); }
            catch (ignored) { /* already purged server-side */ }
            item.session = null;
          }
          if (!item.cancelled) {
            item.state = "error"; item.error = e.message; render(item);
          }
        }
      }
    } finally { pumping = false; }
  }

  function addFiles(files) {
    let added = 0;
    const t = targetOrNull();  // captured at queue time, per file
    for (const file of files) {
      const key = (t ? t.target_kind + "|" + t.target_id : "?") + "|" +
        file.name + "|" + file.size + "|" + file.lastModified;
      if (seen.has(key)) { say("Skipped duplicate " + file.name + "."); continue; }
      seen.add(key);
      const item = {file, key, target: t, state: "queued", pct: 0,
                    session: null, preview: null, error: "",
                    cancelled: false, committing: false,
                    row: el("div", "", "intake-item")};
      queue.push(item); list.append(item.row); render(item); added++;
    }
    if (added) pump();
  }

  const PAGE = 50;
  let attachedOffset = 0;
  async function loadAttached(more) {
    if (!more) { attached.replaceChildren(); attachedOffset = 0; }
    let rows;
    try {
      rows = await api("file_intake_list",
        {...target(), limit: PAGE, offset: attachedOffset});
    } catch (e) {
      attachedMore.hidden = true;
      if (!more) attached.append(el("p", e.message, "meta"));
      else say(e.message);
      return;
    }
    if (!rows.length && !more) {
      attached.append(el("p", "Nothing attached here yet.", "meta"));
    }
    attachedOffset += rows.length;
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
      const read = el("button", "Read extracted text", "secondary");
      read.type = "button";
      read.onclick = async () => {
        try {
          const got = await api("file_intake_get", {file_id: f.id});
          reader.textContent = got.text;
          reader.hidden = false;
          reading.fileId = f.id;
          reading.offset = got.offset + got.text.length;
          readerMore.hidden = !got.more;
        } catch (e) { say(e.message); }
      };
      const del = el("button", "Delete", "ghost");
      del.type = "button";
      del.onclick = async () => {
        if (!window.confirm("Delete attachment " + f.filename + "?"))
          return;
        try {
          await api("file_intake_delete", {file_id: f.id});
          say("Deleted " + f.filename + ".");
          loadAttached();
        } catch (e) { say(e.message); }
      };
      const actions = el("div", "", "row");
      if (f.has_original) {
        const isAudio = ["mp3", "m4a", "m4b", "ogg", "opus", "wav",
                         "flac"].includes(f.format);
        const isImage = ["jpg", "png", "webp"].includes(f.format);
        const open = el("button",
          isAudio ? "Play" : isImage ? "View"
            : f.format === "cbz" ? "View pages"
            : "Download original", "secondary");
        open.type = "button";
        open.onclick = () => f.format === "cbz"
          ? showCbzPage(f, mediaBox, 0) : showOriginal(f, mediaBox);
        actions.append(open);
      }
      actions.append(read, del);
      row.append(actions, mediaBox); attached.append(row);
    }
  }
  attachedMore.onclick = () => loadAttached(true);
  kindSel.onchange = () => loadAttached();
  targetIn.onchange = () => loadAttached();

  drop.onclick = () => picker.click();
  drop.onkeydown = (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); picker.click(); }
  };
  picker.onchange = () => { addFiles(picker.files); picker.value = ""; };

  // A missed drop must never navigate the token-holding shell away.
  ["dragover", "drop"].forEach((name) =>
    window.addEventListener(name, (e) => e.preventDefault()));
  // gesture-alternative: tap the drop zone or press Enter/Space to open the file picker
  drop.addEventListener("dragenter", (e) => {
    e.preventDefault(); drop.classList.add("intake-over");
  });
  drop.addEventListener("dragleave", () => drop.classList.remove("intake-over"));
  drop.addEventListener("dragover", (e) => {
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
  });
  // gesture-alternative: tap the drop zone or press Enter/Space to open the file picker
  drop.addEventListener("drop", (e) => {
    e.preventDefault(); drop.classList.remove("intake-over");
    if (e.dataTransfer) addFiles(e.dataTransfer.files);
  });

  // Android share-sheet bridge: MainActivity streams the shared file
  // in as base64 pieces; assembled here into the same queue.
  const shared = {name: "", parts: []};
  window.kevoIntakeShared = window.anfIntakeShared = function (name, part, done) {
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
