"use strict";
/* Moderation queue renderer, lazy on first More open (same pattern
   as more.js; externalized from app.js Dec 31 so the shell cap
   stands with folderlib + fleet-board in More). Uses app.js
   globals ($, el, fill, modButton, publicPaused). Dashboard
   reaches it via globalThis.renderModeration; the queue renders
   from lastDashboard when this loads, counts stay in the shell. */
function renderModeration(queue, isPublicPaused) {
  publicPaused = !!isPublicPaused;
  $("public-pause-state").textContent = publicPaused
    ? "All public rooms are paused (kill switch on). You can still moderate."
    : "Public rooms are open.";
  $("public-stop").textContent = publicPaused
    ? "Resume public rooms" : "Pause all public rooms";
  const cards = [];
  (queue.pending_messages || []).forEach((m) => {
    const c = el("article", "", "card");
    c.append(el("h3", "Pending post \u00b7 " + m.room));
    c.append(el("p", m.author + " (" + m.author_label + "): " + m.body));
    const row = el("div", "", "row");
    row.append(
      modButton("Approve post", "moderation_message",
                {message_id: m.id, action: "approve"}),
      modButton("Reject post", "moderation_message",
                {message_id: m.id, action: "reject"}, "Reject this post?", true));
    c.append(row); cards.push(c);
  });
  (queue.open_reports || []).forEach((r) => {
    const c = el("article", "", "card");
    c.append(el("h3", "Report \u00b7 " + r.category + " \u00b7 " + r.room));
    c.append(el("p", r.author + " (" + (r.author_label || "Human") + "): " + r.message_body));
    if (r.details) c.append(el("p", r.details, "meta"));
    const row = el("div", "", "row");
    row.append(
      modButton("Remove (takedown)", "moderation_resolve_report",
                {report_id: r.id, action: "remove"}, "Remove this content?"),
      modButton("Dismiss report", "moderation_resolve_report",
                {report_id: r.id, action: "dismiss"}, null, true));
    c.append(row); cards.push(c);
  });
  (queue.join_requests || []).forEach((j) => {
    const c = el("article", "", "card");
    c.append(el("h3", "Join request \u00b7 " + j.room));
    c.append(el("p", j.agent_name + " (" + (j.agent_kind === "ai" ? "AI" : "Human") +
                "): " + j.reason));
    const row = el("div", "", "row");
    row.append(
      modButton("Approve join", "public_review_join",
                {request_id: j.id, approve: true}),
      modButton("Reject join", "public_review_join",
                {request_id: j.id, approve: false}, null, true));
    c.append(row); cards.push(c);
  });
  (queue.appeals || []).forEach((a) => {
    const c = el("article", "", "card");
    c.append(el("h3", "Appeal \u00b7 " + a.action + " \u00b7 " + a.room));
    c.append(el("p", a.appellant + ": " + a.reason));
    const row = el("div", "", "row");
    row.append(
      modButton("Uphold", "moderation_review_appeal",
                {appeal_id: a.id, uphold: true}),
      modButton("Overturn", "moderation_review_appeal",
                {appeal_id: a.id, uphold: false}, "Overturn and undo the action?", true));
    c.append(row); cards.push(c);
  });
  fill("moderation", cards, "Moderation queue is clear.");
}
globalThis.renderModeration = renderModeration;
