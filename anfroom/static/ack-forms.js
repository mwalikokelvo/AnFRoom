"use strict";
/* Tracker add-forms, verbatim from app.js: lazy on first Work open
   so the nav/Dark shell core stays inside the shell budget
   (caps not raised; SPEED.md). Uses shell $, el, ackAdd, ackVal. */
// Tracker add-forms generated from specs (shell byte budget).
const ACK_FORMS = [
 ["Track a brief", "ack-brief-add", "Track brief",
  [["ack-bot","Bot"],["ack-title","Brief title"],["ack-version","Version","t","v1"]]],
 ["Track a routine", "ack-routine-add", "Track routine",
  [["ack-routine-name","Name"],["ack-routine-cron","Cron (minute hour day month weekday)","t","6 8 * * *"],
   ["ack-routine-tz","Time zone","t","America/Chicago"],
   ["ack-routine-model","Model (must verify as auto:mausbot)","t","auto:mausbot"]]],
 ["Check a lesson", "ack-lesson-add", "Check lesson",
  [["ack-lesson-bot","Bot"],["ack-lesson-title","Lesson"],
   ["ack-lesson-source","Source check (RAE / Cervantes / none)","t","none"],
   ["ack-lesson-drill","Retrieval drill included","c"],
   ["ack-lesson-recall","Yesterday recall included","c"],
   ["ack-lesson-note","Note"]]],
 ["Check a completion", "ack-comp-add", "Check completion",
  [["ack-comp-bot","Bot"],["ack-comp-task","Task"],["ack-comp-claim","Completion claim"],
   ["ack-comp-evidence","Evidence"],["ack-comp-calls","Tool calls used","n","0"],
   ["ack-comp-max","Max tool calls (speed budget)","n","25"],
   ["ack-comp-unchecked","Unchecked items (name them, or none)"]]],
 ["Check Scholar duty", "ack-scholar-add", "Check Scholar duty",
  [["ack-scholar-bot","Bot"],["ack-scholar-day","Day"],["ack-scholar-activity","Activity"],
   ["ack-scholar-lesson","Daily lesson"],
   ["ack-scholar-source","Source check (RAE / Cervantes / none)","t","none"],
   ["ack-scholar-changed","What changed"],["ack-scholar-tokens","Tokens used","n","0"],
   ["ack-scholar-budget","Token budget","n","0"],
   ["ack-scholar-acked","Brief ACK on record","c"]]],
 ["Check Intake health", "ack-intake-add", "Check Intake health",
  [["ack-intake-bot","Bot"],["ack-intake-label","Run label"],
   ["ack-intake-attempts","Attempts","n","0"],["ack-intake-auth","Auth failures","n","0"],
   ["ack-intake-path","Provider path"],["ack-intake-items","Roundup items","n","0"],
   ["ack-intake-log","Windows private log path"],
   ["ack-intake-sources","Real inbox sources (comma-separated)"],
   ["ack-intake-routed","Synthetic item routed (proof)","c"],
   ["ack-intake-model","Model (must verify as auto:mausbot)","t","auto:mausbot"]]],
 ["Check Builder health", "ack-builder-add", "Check Builder health",
  [["ack-builder-bot","Bot"],["ack-builder-brief","Brief reference"],
   ["ack-builder-corrected","Corrected brief in (soul / memory / soul+memory / none)","t","none"],
   ["ack-builder-trees","Own worktree repos verified"],
   ["ack-builder-pr","Synthetic feature PR proof"],
   ["ack-builder-receipt","Command execution receipt"],
   ["ack-builder-wandered","Wandered","c"],
   ["ack-builder-executing","Commands executing","c"],
   ["ack-builder-mcp","MCP filesystem empty","c"]]],
 ["Check HR health", "ack-hr-add", "Check HR health",
  [["ack-hr-bot","Bot"],["ack-hr-auth","Auth finished","c"],
   ["ack-hr-wandered","Wandered","c"],
   ["ack-hr-notes","Notes receipt or nothing-merged"],
   ["ack-hr-model","Model (must verify as auto:mausbot)","t","auto:mausbot"],
   ["ack-hr-gh","Batched gh max calls per batch","n","4"]]],
 ["Check Room service", "ack-room-add", "Check Room service",
  [["ack-room-bot","Bot"],["ack-room-attempts","Attempts","n","0"],
   ["ack-room-auth","Auth failures","n","0"],
   ["ack-room-audit","Audit done","c"],
   ["ack-room-readonly","Audit read-only","c"],
   ["ack-room-deletions","Deletions","n","0"],
   ["ack-room-evidence","Receipt evidence"],
   ["ack-room-model","Model (must verify as auto:mausbot)","t","auto:mausbot"]]],
 ["Check Prefect roster", "ack-prefect-add", "Check Prefect roster",
  [["ack-prefect-bot","Bot"],["ack-prefect-claims","Claims monitoring","c"],
   ["ack-prefect-expected","Bots expected","n","13"],
   ["ack-prefect-acked","Bots with brief ACK","n","0"],
   ["ack-prefect-model","Bots model-verified","n","0"],
   ["ack-prefect-receipt","Last receipt"],
   ["ack-prefect-tokens","Tokens used","n","0"],
   ["ack-prefect-budget","Token budget","n","0"]]],
];
(function buildAckForms() {
  const host = $("ack-forms");
  if (!host) return;
  ACK_FORMS.forEach(([title, btn, btnLabel, fields]) => {
    host.append(el("h3", title));
    fields.forEach(([id, label, type, value]) => {
      const input = document.createElement("input");
      input.id = id;
      input.type = type === "n" ? "number" : type === "c" ? "checkbox" : "text";
      if (type === "n") input.min = "0";
      if (value !== undefined) input.value = value;
      input.autocomplete = "off";
      const lab = el("label", type === "c" ? " " + label : label);
      if (type === "c") { lab.prepend(input); host.append(lab); }
      else { lab.htmlFor = id; host.append(lab, input); }
    });
    const row = el("div", "", "row");
    const b = el("button", btnLabel); b.type = "button"; b.id = btn;
    row.append(b); host.append(row);
  });
})();
ackAdd("ack-brief-add", "brief_add", () => ({bot: ackVal("ack-bot"),
  title: ackVal("ack-title"), version: ackVal("ack-version") || "v1"}),
  () => "Brief tracked.");
ackAdd("ack-routine-add", "ack_routine_add", () => ({
  name: ackVal("ack-routine-name"), cron: ackVal("ack-routine-cron"),
  tz: ackVal("ack-routine-tz") || "America/Chicago",
  model: ackVal("ack-routine-model")}), () => "Routine tracked.");
const ackVerdict = (name, key) => (out) => name + " verdict: " +
  out.verdict + (out[key].length ? " (" + out[key].join(", ") + ")" : "");
ackAdd("ack-lesson-add", "lesson_check_add", () => ({
  bot: ackVal("ack-lesson-bot"), lesson: ackVal("ack-lesson-title"),
  source: ackVal("ack-lesson-source") || "none",
  retrieval_drill: $("ack-lesson-drill").checked,
  yesterday_recall: $("ack-lesson-recall").checked,
  note: ackVal("ack-lesson-note")}), ackVerdict("Lesson", "missing"));
ackAdd("ack-comp-add", "completion_check_add", () => ({
  bot: ackVal("ack-comp-bot"), task: ackVal("ack-comp-task"),
  claim: ackVal("ack-comp-claim"), evidence: ackVal("ack-comp-evidence"),
  tool_calls: Number($("ack-comp-calls").value || 0),
  max_tool_calls: Number($("ack-comp-max").value || 25),
  unchecked: ackVal("ack-comp-unchecked")}),
  ackVerdict("Completion", "reasons"));
ackAdd("ack-scholar-add", "scholar_check_add", () => ({
  bot: ackVal("ack-scholar-bot"), day: ackVal("ack-scholar-day"),
  activity: ackVal("ack-scholar-activity"),
  lesson: ackVal("ack-scholar-lesson"),
  source: ackVal("ack-scholar-source") || "none",
  what_changed: ackVal("ack-scholar-changed"),
  tokens_used: Number($("ack-scholar-tokens").value || 0),
  token_budget: Number($("ack-scholar-budget").value || 0),
  brief_acked: $("ack-scholar-acked").checked}),
  ackVerdict("Scholar duty", "reasons"));
ackAdd("ack-intake-add", "intake_check_add", () => ({
  bot: ackVal("ack-intake-bot"), run_label: ackVal("ack-intake-label"),
  attempts: Number($("ack-intake-attempts").value || 0),
  auth_failures: Number($("ack-intake-auth").value || 0),
  provider_path: ackVal("ack-intake-path"),
  roundup_items: Number($("ack-intake-items").value || 0),
  log_path: ackVal("ack-intake-log"),
  inbox_sources: ackVal("ack-intake-sources"),
  synthetic_routed: $("ack-intake-routed").checked,
  model: ackVal("ack-intake-model")}), ackVerdict("Intake", "reasons"));
ackAdd("ack-builder-add", "builder_check_add", () => ({
  bot: ackVal("ack-builder-bot"), brief_ref: ackVal("ack-builder-brief"),
  brief_corrected_in: ackVal("ack-builder-corrected") || "none",
  worktrees: ackVal("ack-builder-trees"),
  synthetic_pr_proof: ackVal("ack-builder-pr"),
  command_receipt: ackVal("ack-builder-receipt"),
  wandered: $("ack-builder-wandered").checked,
  commands_executing: $("ack-builder-executing").checked,
  mcp_filesystem_empty: $("ack-builder-mcp").checked}),
  ackVerdict("Builder", "reasons"));
ackAdd("ack-hr-add", "hr_check_add", () => ({
  bot: ackVal("ack-hr-bot"), auth_finished: $("ack-hr-auth").checked,
  wandered: $("ack-hr-wandered").checked,
  notes_receipt: ackVal("ack-hr-notes"), model: ackVal("ack-hr-model"),
  gh_batch_max: Number($("ack-hr-gh").value || 0)}),
  ackVerdict("HR", "reasons"));
ackAdd("ack-room-add", "room_service_check_add", () => ({
  bot: ackVal("ack-room-bot"),
  attempts: Number($("ack-room-attempts").value || 0),
  auth_failures: Number($("ack-room-auth").value || 0),
  audit_done: $("ack-room-audit").checked,
  audit_readonly: $("ack-room-readonly").checked,
  deletions: Number($("ack-room-deletions").value || 0),
  evidence: ackVal("ack-room-evidence"),
  model: ackVal("ack-room-model")}), ackVerdict("Room service", "reasons"));
ackAdd("ack-prefect-add", "prefect_check_add", () => ({
  bot: ackVal("ack-prefect-bot"),
  claims_monitoring: $("ack-prefect-claims").checked,
  bots_expected: Number($("ack-prefect-expected").value || 13),
  bots_acked: Number($("ack-prefect-acked").value || 0),
  bots_model_verified: Number($("ack-prefect-model").value || 0),
  last_receipt: ackVal("ack-prefect-receipt"),
  tokens_used: Number($("ack-prefect-tokens").value || 0),
  token_budget: Number($("ack-prefect-budget").value || 0)}),
  ackVerdict("Prefect", "reasons"));
