"use strict";
// Folder agents + tool allowlists + prompt library. Lazy on first
// More open so the shell stays in budget; form built here, handlers below. Text only
// (textContent), swap-ins highlighted with <mark>.
function flField(box, id, label, kind, opts) {
  const lab = el("label", label); lab.htmlFor = id; box.append(lab);
  const n = document.createElement(kind); n.id = id;
  Object.entries(opts || {}).forEach(([k, v]) => { n[k] = v; });
  box.append(n); return n;
}
function flRow(box, buttons) {
  const row = el("div", "", "row");
  buttons.forEach(([id, text, cls]) => {
    const b = el("button", text, cls || ""); b.id = id; b.type = "button";
    row.append(b);
  });
  box.append(row);
}
function buildFolderLib() {
  if ($("folder-lint")) return;
  // Host section ships in index.html; build into it (no duplicate
  // heading). Fallback creates the section if the host is absent.
  let box = $("folderlib-form");
  if (box) box.textContent = "";
  else {
    const section = document.createElement("section");
    section.setAttribute("aria-labelledby", "folderlib-h");
    const heading = el("h2", "Folder agents, tool allowlists & prompt library");
    heading.id = "folderlib-h"; section.append(heading);
    box = el("div"); box.id = "folderlib-form"; section.append(box);
    const anchor = $("moderation-h");
    if (anchor && anchor.closest("section"))
      anchor.closest("section").before(section);
    else document.querySelector("main").append(section);
  }
  box.append(el("p", "Folder-as-agent: plain files (AGENTS.md injection " +
    "block + MAP.md navigation map) an agent picks up cold. Lint really " +
    "checks a folder on this computer \u2014 missing AGENTS.md, broken " +
    "links, secret-shaped strings (values never shown). Manual part: " +
    "the path must be on the computer running the room; nothing in the " +
    "folder is executed."));
  flField(box, "folder-root", "Folder path on this computer", "input",
          {type: "text", autocomplete: "off", placeholder: "/path/to/folder-agent"});
  flField(box, "folder-name", "Name (for a new folder agent)", "input",
          {type: "text", autocomplete: "off"});
  flField(box, "folder-purpose", "Purpose, one line", "input",
          {type: "text", autocomplete: "off"});
  flRow(box, [["folder-lint", "Lint folder"],
              ["folder-write", "Create template there (never overwrites)", "secondary"]]);
  const fout = el("div"); fout.id = "folder-out"; box.append(fout);
  box.append(el("p", "Per-member tool allowlists: pin a member to exact " +
    "room tools. Non-allowlisted calls are blocked before they run and " +
    "audited. The owner is never pinned; unpinned members keep role " +
    "checks only. This gates room tools only, not tools outside the room."));
  flRow(box, [["allowlist-load", "Show pinned members & audit", "secondary"]]);
  const aout = el("div"); aout.id = "allowlist-out"; box.append(aout);
  const pp = el("p", "Prompt library: reusable prompts with highlighted ");
  pp.append(el("mark", "{{swap-ins}}"));
  pp.append(document.createTextNode(" ({{name:default}} carries a " +
    "default). Fill substitutes for real \u2014 missing required " +
    "swap-ins error, never blank. The library stores and fills text " +
    "only; it sends nothing anywhere. Copy uses your clipboard; the " +
    "filled text stays visible if copy fails."));
  box.append(pp);
  flRow(box, [["prompt-seed", "Add starter prompts", "secondary"],
              ["prompt-load", "Load library"],
              ["prompt-export", "Export all (JSON)", "secondary"]]);
  const lib = el("div"); lib.id = "prompt-lib"; box.append(lib);
  flField(box, "prompt-filled", "Filled prompt", "textarea",
          {rows: 7, readOnly: true});
  flRow(box, [["prompt-copy", "Copy filled prompt"]]);
}
buildFolderLib();

function receiptCard(title, lines) {
  const c = el("article", "", "card");
  c.append(el("h3", title));
  lines.forEach((line) => c.append(el("p", line, "meta")));
  return c;
}
$("folder-lint").addEventListener("click", async () => {
  try {
    const r = await api("folder_agent_lint", {root: $("folder-root").value.trim()});
    const lines = ["OK: " + r.ok + " \u00b7 files " + r.checks.files_seen +
      " \u00b7 scanned " + r.checks.text_scanned + " \u00b7 links " +
      r.checks.links_checked + " (broken " + r.checks.broken_links +
      ") \u00b7 secret hits " + r.checks.secret_hits];
    r.errors.forEach((e) => lines.push("ERROR " + e.path +
      (e.line ? ":" + e.line : "") + " \u2014 " + e.detail));
    r.warnings.forEach((w) => lines.push("Warning " + w.path + " \u2014 " + w.detail));
    fill("folder-out", [receiptCard("Lint receipt \u2014 " + r.root, lines)], "");
    setStatus(r.ok ? "Folder lint passed." : "Folder lint found errors.");
  } catch (e) { setStatus(e.message); }
});
$("folder-write").addEventListener("click", async () => {
  try {
    const r = await api("folder_agent_write", {root: $("folder-root").value.trim(),
      name: $("folder-name").value.trim(), purpose: $("folder-purpose").value.trim()});
    fill("folder-out", [receiptCard("Template written \u2014 " + r.root,
      ["Wrote: " + r.written.join(", "), "Lint OK: " + r.lint.ok])], "");
    setStatus("Folder agent created and linted.");
  } catch (e) { setStatus(e.message); }
});
$("allowlist-load").addEventListener("click", async () => {
  try {
    const pins = await api("tool_allowlist_list");
    const audit = await api("tool_call_audit", {limit: 20});
    const cards = pins.map((pin) => receiptCard("Pinned: " + pin.name,
      ["Tools: " + (pin.tools.join(", ") || "(none)") +
       " \u00b7 whoami/heartbeat always allowed"]));
    cards.push(receiptCard("Recent tool-call audit",
      audit.length ? audit.map((a) => a.decision.toUpperCase() + " " + a.tool +
        " \u2014 " + a.reason) : ["No audited calls yet."]));
    fill("allowlist-out", cards, "No pinned members.");
  } catch (e) { setStatus(e.message); }
});
function highlightedBody(body) {
  const p = el("p", "", "meta");
  body.split(/(\{\{\s*[a-z][a-z0-9_]*(?::[^{}]{0,200})?\s*\}\})/g).forEach((part) => {
    if (/^\{\{/.test(part)) { const m = el("mark", part); p.append(m); }
    else if (part) p.append(document.createTextNode(part));
  });
  return p;
}
function promptCard(entry) {
  const c = el("article", "", "card");
  c.append(el("h3", entry.title + " (" + entry.slug + ")"));
  c.append(highlightedBody(entry.body));
  const inputs = {};
  entry.swap_ins.forEach((swap) => {
    const label = el("label", swap.name +
      (swap.default ? " (default: " + swap.default + ")" : " (required)"));
    const input = el("input"); input.type = "text"; input.autocomplete = "off";
    label.append(input); c.append(label); inputs[swap.name] = input;
  });
  const row = el("div", "", "row");
  const fillBtn = el("button", "Fill swap-ins"); fillBtn.type = "button";
  fillBtn.addEventListener("click", async () => {
    try {
      const values = {};
      Object.entries(inputs).forEach(([k, v]) => { if (v.value.trim()) values[k] = v.value; });
      const out = await api("prompt_library_fill", {slug: entry.slug, values});
      $("prompt-filled").value = out.text;
      setStatus("Filled " + entry.slug + " (from input: " +
        (out.filled_from_input.join(", ") || "none") + "; from default: " +
        (out.filled_from_default.join(", ") || "none") + ").");
    } catch (e) { setStatus(e.message); }
  });
  const delBtn = el("button", "Delete", "secondary"); delBtn.type = "button";
  delBtn.addEventListener("click", async () => {
    if (!confirm("Delete prompt " + entry.slug + "?")) return;
    try { await api("prompt_library_delete", {slug: entry.slug});
      setStatus("Deleted " + entry.slug + "."); await loadPromptLib();
    } catch (e) { setStatus(e.message); }
  });
  row.append(fillBtn, delBtn); c.append(row);
  return c;
}
async function loadPromptLib() {
  const items = await api("prompt_library_list", {query: ""});
  fill("prompt-lib", items.map(promptCard),
       "Library is empty. Add the starters or create one via the API.");
}
$("prompt-load").addEventListener("click", async () => {
  try { await loadPromptLib(); } catch (e) { setStatus(e.message); }
});
$("prompt-seed").addEventListener("click", async () => {
  try { const r = await api("prompt_library_seed");
    setStatus("Starters added: " + (r.created.join(", ") || "already there") + ".");
    await loadPromptLib();
  } catch (e) { setStatus(e.message); }
});
$("prompt-export").addEventListener("click", async () => {
  try { const r = await api("prompt_library_export", {format: "json"});
    $("prompt-filled").value = r.text;
    setStatus("Exported " + r.count + " prompts as JSON below.");
  } catch (e) { setStatus(e.message); }
});
$("prompt-copy").addEventListener("click", async () => {
  const text = $("prompt-filled").value;
  if (!text) { setStatus("Nothing to copy yet \u2014 fill a prompt first."); return; }
  try { await navigator.clipboard.writeText(text); setStatus("Copied."); }
  catch (e) { $("prompt-filled").select();
    setStatus("Clipboard blocked; text is selected \u2014 copy it manually."); }
});

