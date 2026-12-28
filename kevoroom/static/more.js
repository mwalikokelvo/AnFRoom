"use strict";
/* More-group panels, lazy-loaded on first opening the More group
   (same pattern as toolbox.js): bots create/kill, catalogue,
   teach-back, harness, desk, optimizer, room doctor. Not cold
   load, not SW-precached, accounted in tests/test_speed.py LAZY.
   Uses app.js globals ($, el, api, setStatus, fill, load,
   generation, botTemplates, botsKilled) -- classic scripts share
   the global lexical scope, and this file only loads after app.js. */

$("bot-template").addEventListener("change", () => {
  const t = botTemplates[Number($("bot-template").value)];
  if (!t) return;
  $("bot-name").value = t.name; $("bot-outcome").value = t.outcome;
  $("bot-tier").value = t.model_tier;
  $("bot-trigger").value = t.trigger.kind === "event" ? t.trigger.event : t.trigger.kind;
  if (t.trigger.interval_minutes) $("bot-interval").value = t.trigger.interval_minutes;
  document.querySelectorAll(".bot-tool").forEach((x) => { x.checked = t.tools.includes(x.value); });
  $("bot-textback").value = t.text_back ? t.text_back.text : "";
});
$("bot-create").addEventListener("click", async () => {
  const when = $("bot-trigger").value;
  const trigger = when === "manual" ? {kind: "manual"}
    : when === "schedule" ? {kind: "schedule", interval_minutes: Number($("bot-interval").value)}
    : {kind: "event", event: when};
  const definition = {name: $("bot-name").value.trim(),
    outcome: $("bot-outcome").value.trim(), room: $("bot-room").value.trim(),
    trigger, model_tier: $("bot-tier").value,
    tools: [...document.querySelectorAll(".bot-tool:checked")].map((x) => x.value),
    limits: {runs_per_day: Number($("bot-runs").value),
             tool_calls_per_run: Number($("bot-calls").value)},
    secret_handles: []};
  if ($("bot-textback").value.trim()) definition.text_back = {text: $("bot-textback").value.trim(),
      timezone: "local"};  // the server computer's own clock; a browser IANA name may not exist there
  try {
    const made = await api("bots_create", {definition});
    setStatus("Draft created, off: " + made.name + ". Test it with fake tools next.");
    await load();
  } catch (e) { setStatus(e.message); }
});
$("bots-kill").addEventListener("click", async () => {
  try {
    const out = await api("bots_kill", {on: !botsKilled});
    setStatus(out.say); await load();
  } catch (e) { setStatus(e.message); }
});


function catalogueCard(item) {
  const c = el("article", "", "card");
  const installed = item.installed_version
    ? " \u00b7 installed v" + item.installed_version : " \u00b7 not installed";
  c.append(el("h3", item.name + " \u2014 " + item.kind + " v" + item.version + installed));
  c.append(el("p", item.description, "meta"));
  c.append(el("p", "Sandbox scopes: " + item.scopes.join(", ") +
              " \u00b7 signer " + item.signer_fingerprint.slice(0, 19) + "\u2026", "meta"));
  const row = el("div", "", "row");
  const installBtn = el("button", item.installed_version === item.version
    ? "Installed" : "Preview & install");
  installBtn.type = "button";
  installBtn.disabled = item.installed_version === item.version;
  installBtn.addEventListener("click", async () => {
    try {
      const diff = await api("marketplace_preview", {slug: item.slug});
      const lines = ["Install " + item.slug + " v" + diff.to_version + "?",
        "Scopes: " + diff.scopes.join(", ")];
      if (diff.scopes_added.length)
        lines.push("New scopes: " + diff.scopes_added.join(", "));
      if (diff.signer_changed) lines.push("WARNING: signer changed.");
      if (!confirm(lines.join("\n"))) return;
      await api("marketplace_install",
                      {slug: item.slug, version: diff.to_version, approve: true});
      setStatus("Installed " + item.slug + " v" + diff.to_version + ".");
      await load();
    } catch (e) { setStatus(e.message); }
  });
  row.append(installBtn);
  if (item.installed_version) {
    const rollbackBtn = el("button", "Roll back", "secondary");
    rollbackBtn.type = "button";
    rollbackBtn.addEventListener("click", async () => {
      try {
        if (!item.previous_version) throw new Error("No previous version.");
        const diff = await api("marketplace_preview",
                               {slug: item.slug, version: item.previous_version});
        const lines = ["Roll back " + item.slug + " to v" + diff.to_version + "?",
          "Scopes: " + diff.scopes.join(", ")];
        if (diff.signer_changed) lines.push("WARNING: signer changed.");
        if (!confirm(lines.join("\n"))) return;
        const out = await api("marketplace_rollback",
                              {slug: item.slug, version: diff.to_version,
                               approve: true});
        setStatus("Rolled back " + item.slug + " to v" + out.to_version + ".");
        await load();
      } catch (e) { setStatus(e.message); }
    });
    const uninstallBtn = el("button", "Uninstall", "secondary");
    uninstallBtn.type = "button";
    uninstallBtn.addEventListener("click", async () => {
      if (!confirm("Uninstall " + item.slug + "?")) return;
      try {
        await api("marketplace_uninstall", {slug: item.slug, approve: true});
        setStatus("Uninstalled " + item.slug + ".");
        await load();
      } catch (e) { setStatus(e.message); }
    });
    row.append(rollbackBtn, uninstallBtn);
  }
  c.append(row);
  return c;
}
async function loadCatalogue(gen) {
  const items = await api("marketplace_search",
                          {query: $("catalogue-query").value.trim()});
  if (gen !== undefined && gen !== generation) return;
  fill("catalogue", items.map(catalogueCard), "Catalogue is empty.");
}
$("catalogue-search").addEventListener("click", async () => {
  try { await loadCatalogue(generation); } catch (e) { setStatus(e.message); }
});


// Teach-back: user teaches, app asks about gaps (Dec 13 fluency illusion).
$("tb-start").addEventListener("click", async () => {
  try {
    const r = await api("teachback_start",
      {source: $("tb-source").value, mode: $("tb-mode").value});
    $("tb-prompt").textContent = r.prompt;
    $("tb-source").hidden = true; $("tb-source-label").hidden = true;
    $("tb-result").replaceChildren();
  } catch (e) { setStatus(e.message); }
});
$("tb-check").addEventListener("click", async () => {
  try {
    const r = await api("teachback_check",
      {source: $("tb-source").value, explanation: $("tb-explain").value,
       mode: $("tb-mode").value});
    const box = $("tb-result"); box.replaceChildren();
    box.append(el("p", r.reply));
    (r.questions || []).forEach((q) => box.append(el("p", "? " + q)));
    if (r.gaps && r.gaps.length)
      box.append(el("p", "Gaps: " + r.gaps.join(", "), "meta"));
    box.append(el("p", "Confidence " + Math.round(r.confidence * 100) +
      "% — " + (r.confidence_note || ""), "meta"));
  } catch (e) { setStatus(e.message); }
});


// Harness runs: same-task comparison, unfair/unverified never wins.
$("hr-compare").addEventListener("click", async () => {
  try {
    const runs = JSON.parse($("hr-runs").value || "[]");
    const r = await api("harness_compare", {runs, need: $("hr-need").value});
    const box = $("hr-result"); box.replaceChildren();
    box.append(el("p", r.verdict));
    (r.profiles || []).forEach((p) => box.append(el("p",
      p.tool + " (" + (p.model || "model unstated") + "): " + p.style +
      ", asked " + p.asked_before_code + ", scope violations " +
      p.scope_violations.length + ", " + p.minutes + " min, " +
      (p.verified ? "verified" : "UNVERIFIED"), "meta")));
    (r.mismatches || []).forEach((m) => box.append(el("p", "Unfair: " + m, "meta")));
    (r.notes || []).forEach((n) => box.append(el("p", "Note: " + n, "meta")));
  } catch (e) { setStatus(e.message); }
});

// Harness workbench: dispatch one task to the three harness styles.
$("hw-dispatch").addEventListener("click", async () => {
  try {
    const r = await api("harness_dispatch", {task: $("hw-task").value,
      start_commit: $("hw-commit").value,
      token_budget: Number($("hw-budget").value) || 300000});
    const box = $("hw-result"); box.replaceChildren();
    box.append(el("p", r.lanes.length + " lanes, " + r.waves +
      " wave(s), prompt " + r.prompt_hash + " — " + r.note));
    r.lanes.forEach((l) => box.append(el("p",
      "Wave " + l.wave + " · " + l.label + " · branch " + l.branch +
      " · tools " + l.tools_allowed.join("/") + " · " +
      l.token_budget + " tokens. " + l.instruction_pack[0], "meta")));
  } catch (e) { setStatus(e.message); }
});


async function loadDesk(gen) {
  try {
    const out = await api("desk_snapshot");
    if (gen !== generation) return;
    const first = document.getElementById("desk-first-run");
    if (first) first.textContent = "First-run local test: " +
      out.first_run.label + " \u2014 " + out.first_run.detail;
    const host = document.getElementById("desk-what-leaves");
    if (!host) return;
    const table = el("table", "", "desk-table");
    const head = el("tr");
    ["Route", "Tier", "Screen", "Mic", "Text", "Training"].forEach(
      (h) => head.append(el("th", h)));
    table.append(head);
    out.what_leaves.rows.forEach((r) => {
      const tr = el("tr");
      [r.label, r.tier, r.screen, r.mic, r.text, r.training].forEach(
        (v) => tr.append(el("td", v)));
      table.append(tr);
    });
    host.replaceChildren(table);
  } catch (e) { /* desk optional until owner sign-in */ }
}
async function loadOptimizer(gen) {
  try {
    const out = await api("optimizer_proposals");
    if (gen !== generation) return;
    const open = out.proposals.filter((p) => p.status === "held" || p.status === "ready_safe");
    fill("optimizer", open.map(optimizerCard),
         "No held proposals. Overnight review is clean.", open.length);
  } catch (e) { /* optimizer optional until first run */ }
}
function optimizerCard(p) {
  const c = el("article", "", "card");
  c.append(el("h3", p.file + ":" + p.line + " \u2014 " +
              (p.status === "held" ? "held for approval" : "safe, ready")));
  c.append(el("p", p.reason, "meta"));
  const pre = el("pre", p.diff); c.append(pre);
  const row = el("div", "", "row");
  const ok = el("button", "Approve patch"); ok.type = "button";
  ok.addEventListener("click", async () => {
    if (!confirm("Approve this exact patch? It is not applied here; you apply it in the source repo.")) return;
    try {
      const out = await api("optimizer_decide", {proposal_id: p.id, approve: true});
      setStatus("Approved. Patch: " + out.patch.replace(/\n/g, " "));
      await load();
    } catch (e) { setStatus(e.message); }
  });
  const no = el("button", "Reject", "secondary"); no.type = "button";
  no.addEventListener("click", async () => {
    try {
      await api("optimizer_decide", {proposal_id: p.id, approve: false});
      setStatus("Proposal rejected."); await load();
    } catch (e) { setStatus(e.message); }
  });
  row.append(ok, no); c.append(row);
  return c;
}

// Listening pill + parallel lanes (Skydive slice 1). Voice and typed
// fallback are one surface; approval class parks in confirm; Stop is

// Room Doctor: read-only agent-setup health check (skills, unused
// tools, memories vs chats, own export, roles). Unknown stays unknown.
async function runDoctor() {
  try {
    const out = await api("room_doctor", {});
    const host = $("doctor");
    host.replaceChildren(el("p", "Overall: " + out.overall + ". " + out.rule, "meta"));
    out.checks.forEach((c) => {
      const card = el("article", "", "card");
      card.append(el("h3", c.id + " — " + c.status));
      card.append(el("p", c.headline));
      card.append(el("p", c.detail, "meta"));
      card.append(el("p", "Next: " + c.next_step, "meta"));
      host.append(card);
    });
  } catch (e) { setStatus(e.message); }
}
{ const b = $("doctor-run");
  if (b) b.addEventListener("click", runDoctor); }

// Dashboard refresh reaches these only after this file has loaded.
globalThis.loadDesk = loadDesk;
globalThis.loadOptimizer = loadOptimizer;
globalThis.loadCatalogue = loadCatalogue;
// Automation recipe create/tick (More group), moved from app.js
// Dec 28 refresh so shell caps stay intact; verbatim handlers.
$("recipe-create").addEventListener("click", async () => {
  const recipe = {
    name: $("recipe-name").value.trim(),
    room: $("recipe-room").value.trim(),
    trigger: $("recipe-trigger").value,
    action: $("recipe-action").value,
    action_config: {title: $("recipe-title").value.trim()},
    enabled: false
  };
  try {
    const made = await api("automation_create", {recipe});
    setStatus("Recipe created disabled: " + made.name + ". Dry-run it, then enable.");
    await load();
  } catch (e) { setStatus(e.message); }
});
$("automation-tick").addEventListener("click", async () => {
  try {
    const out = await api("automation_tick");
    setStatus(out.paused ? "Emergency stop on: no automation ran."
                         : "Automation tick done: " + out.results.length + " enabled recipe(s).");
    await load();
  } catch (e) { setStatus(e.message); }
});
// Public-rooms pause (More/stop group), verbatim from app.js.
$("public-stop").addEventListener("click", async () => {
  const next = !publicPaused;
  if (!confirm(next ? "Pause all public rooms now?" : "Resume public rooms?")) return;
  try {
    await api("public_set_paused", {paused: next});
    setStatus(next ? "Public rooms paused." : "Public rooms resumed.");
    await load();
  } catch (e) { setStatus(e.message); }
});
// Automation recipes list (More group), verbatim from app.js;
// dashboard reaches it via globalThis.loadRecipes after lazy load.
function recipeCard(r) {
  const c = el("article", "", "card");
  c.append(el("h3", r.name + " \u2014 " + (r.enabled ? "enabled" : "disabled")));
  c.append(el("p", "When " + r.trigger + " then " + r.action + " \u00b7 v" + r.version +
              " \u00b7 max " + r.rate_limit + "/hour", "meta"));
  const last = (r.recent_runs || [])[0];
  if (last) c.append(el("p", "Last run: " + last.status + " (" + last.event_key + ")", "meta"));
  const row = el("div", "", "row");
  const dry = el("button", "Dry-run", "secondary"); dry.type = "button";
  dry.addEventListener("click", async () => {
    try {
      const out = await api("automation_dry_run", {recipe_id: r.id});
      setStatus("Dry-run " + r.name + ": " +
        (out.runs.length ? out.runs.map((x) => x.status).join(", ") : "nothing would fire") + ".");
    } catch (e) { setStatus(e.message); }
  });
  const toggleBtn = el("button", r.enabled ? "Disable" : "Enable"); toggleBtn.type = "button";
  toggleBtn.addEventListener("click", async () => {
    if (!confirm((r.enabled ? "Disable" : "Enable") + " recipe " + r.name + "?")) return;
    try {
      await api("automation_set_enabled", {recipe_id: r.id, enabled: !r.enabled});
      setStatus("Recipe " + r.name + " " + (r.enabled ? "disabled." : "enabled."));
      await load();
    } catch (e) { setStatus(e.message); }
  });
  row.append(dry, toggleBtn); c.append(row);
  return c;
}
let replayId = null, replayView = null;
async function loadRecipes(gen) {
  const recipes = await api("automation_list");
  if (gen !== undefined && gen !== generation) return;
  fill("recipes", recipes.map(recipeCard), "No automation recipes yet.");
}
globalThis.loadRecipes = loadRecipes;
