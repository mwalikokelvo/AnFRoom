"use strict";
// Partner runs: missions dispatch real room tasks, edit approvals are
// decided here by the owner, session receipts persist. textContent
// only; every result below is a server receipt, not a local claim.
(function buildPartnerRuns() {
  const box = document.getElementById("partner-runs-app");
  if (!box || document.getElementById("pr-room")) return;
  let missionId = null, sessionId = null, sessionHead = null;
  const field = (id, label, placeholder, multiline) => {
    const wrap = el("div", "", "");
    const input = document.createElement(multiline ? "textarea" : "input");
    if (multiline) input.rows = 4;
    input.id = id; input.placeholder = placeholder || "";
    input.autocomplete = "off";
    const lab = el("label", label); lab.htmlFor = id;
    wrap.append(lab, input);
    return [wrap, input];
  };
  const button = (label, cls) => {
    const b = el("button", label, cls === undefined ? "secondary" : cls);
    b.type = "button"; return b;
  };
  const out = el("pre", "", "meta"); out.id = "pr-out";
  out.setAttribute("aria-live", "polite");
  out.style.whiteSpace = "pre-wrap";
  out.style.overflowWrap = "anywhere";
  const show = (label, data) => {
    out.textContent = label + "\n" + JSON.stringify(data, null, 2);
  };
  let busy = false;
  const run = async (label, fn) => {
    if (busy) return;  // no double-dispatch on double tap
    busy = true;
    const set = (v) => box.querySelectorAll("button")
      .forEach((b) => { b.disabled = v; });
    set(true);
    try { show(label, await fn()); }
    catch (e) { show(label + " failed:", String(e.message || e)); }
    finally { busy = false; set(false); }
  };
  // Name the mission Complete/Fail/Pause act on.
  const selected = el("p", "", "pr-selected"); selected.id = "pr-selected";
  selected.setAttribute("aria-live", "polite");
  const showSelected = () => {
    selected.textContent = "Selected: " + (missionId || "no mission") +
      " · " + (sessionId || "no session") +
      " — Complete/Fail/Pause act on that mission.";
  };
  showSelected();

  const [roomWrap, room] = field("pr-room", "Room name", "private room");
  box.append(el("p",
    "Dispatch creates real room tasks; partners build in their own " +
    "worktrees. Nothing runs here.", "meta"),
    roomWrap, selected);

  box.append(el("h3", "Mission: role team, dispatched as room tasks"));
  box.append(el("p",
    "Coder and reviewer: registered partners, different models. " +
    "Tasks start Proposed until a Prompt Pyramid gate is attached.", "meta"));
  const [jobWrap, job] = field("pr-job", "Job", "ship the slice");
  const [threadWrap, thread] = field("pr-thread", "Results return to",
    "asking thread");
  const [coderWrap, coder] = field("pr-coder", "Coder partner", "partner name");
  const [coderModelWrap, coderModel] = field("pr-coder-model",
    "Coder model", "model name");
  const [revWrap, reviewer] = field("pr-reviewer", "Reviewer partner",
    "partner name");
  const [revModelWrap, reviewerModel] = field("pr-reviewer-model",
    "Reviewer model (different)", "model name");
  const missionCreate = button("Dispatch mission", "primary");
  missionCreate.id = "pr-mission-create";
  const missionList = button("List missions");
  const completeNext = button("Complete next task");
  const failNext = button("Fail next task");
  const pauseBtn = button("Pause / resume");
  const missionRow = el("div", "", "row");
  missionRow.append(missionCreate, missionList, completeNext, failNext, pauseBtn);
  box.append(jobWrap, threadWrap, coderWrap, coderModelWrap, revWrap, revModelWrap, missionRow);
  missionCreate.onclick = () => run("Mission dispatched:", async () => {
    const m = await api("mission_create", {
      room: room.value, job: job.value,
      asking_thread: thread.value || "room",
      team: [{role: "coder", agent: coder.value,
              model: coderModel.value},
             {role: "reviewer", agent: reviewer.value,
              model: reviewerModel.value}]});
    missionId = m.mission_id; showSelected();
    return {mission_id: m.mission_id, state: m.state,
            tasks: m.tasks.map((t) => t.role + " -> " + t.agent +
              " (" + t.room_task_status + ", " + t.worktree + ")"),
            receipt: m.receipt, executes: m.executes};
  });
  missionList.onclick = () => run("Missions:", async () => {
    const r = await api("mission_list", {room: room.value});
    if (r.missions.length) missionId = r.missions[0].mission_id;
    showSelected();
    return r.missions.map((m) => ({mission_id: m.mission_id,
      job: m.job, state: m.state}));
  });
  const missionEvent = (type) => run("Mission:", async () => {
    if (!missionId) throw new Error("Dispatch or list a mission first.");
    const m = await api("mission_get", {mission_id: missionId});
    const next = m.state[type === "task_failed" ? "failed_task" : "next_task"];
    const event = type === "pause"
      ? (m.state.status === "paused" ? "mission_resumed"
                                     : "mission_paused")
      : type;
    if (event.startsWith("task_") && !next)
      throw new Error("No next task: mission is " + m.state.status + ".");
    const updated = await api("mission_event", {
      mission_id: missionId, event_type: event, task_id: next});
    return {state: updated.state,
            tasks: updated.tasks.map((t) => t.role + ": " +
              t.room_task_status)};
  });
  completeNext.onclick = () => missionEvent("task_completed");
  failNext.onclick = () => missionEvent("task_failed");
  pauseBtn.onclick = () => missionEvent("pause");

  box.append(el("h3", "Approve every partner edit"));
  box.append(el("p",
    "Reads flow; edits wait here. Approval is consumed once for " +
    "the exact tool + summary, then expires. An adapter that never " +
    "checks in is not gated.", "meta"));
  const editList = button("List edit requests");
  editList.id = "pr-edit-list";
  const editBox = el("div", "", ""); editBox.id = "pr-edit-requests";
  box.append(editList, editBox);
  const loadEdits = async () => {
    const r = await api("edit_gate_list", {room: room.value});
    editBox.replaceChildren(...r.requests.map((req) => {
      const card = el("article", "", "card");
      card.append(el("h3", req.tool + " — " + req.status),
                  el("p", req.summary, "meta"));
      if (req.status === "pending") {
        const row = el("div", "", "row");
        const yes = button("Approve this edit", "primary");
        const no = button("Deny");
        yes.onclick = () => run("Edit request:", async () => {
          const d = await api("edit_gate_decide",
            {request_id: req.request_id, approve: true});
          await loadEdits(); return d;
        });
        no.onclick = () => run("Edit request:", async () => {
          const d = await api("edit_gate_decide",
            {request_id: req.request_id, approve: false});
          await loadEdits(); return d;
        });
        row.append(yes, no); card.append(row);
      }
      return card;
    }));
    if (!r.requests.length)
      editBox.append(el("p", "No edit requests in this room.", "empty"));
    return r.requests;
  };
  editList.onclick = () => run("Edit requests:", loadEdits);

  box.append(el("h3", "Session tree receipt"));
  box.append(el("p",
    "Append-only, with branch, compaction and SHA-256 receipt. No " +
    "live provider: scripted replies are a labelled dry run.", "meta"));
  const [titleWrap, title] = field("pr-session-title", "Session title",
    "partner session");
  const [firstWrap, first] = field("pr-session-first", "First message",
    "plan the work");
  const sessionCreate = button("Start session", "primary");
  sessionCreate.id = "pr-session-create";
  const [appendWrap, appendText] = field("pr-session-append",
    "Append to head (branch: append under an older node via API)",
    "next message");
  const appendBtn = button("Append message");
  const steerBtn = button("Queue steer");
  const followBtn = button("Queue follow-up");
  const [scriptWrap, script] = field("pr-session-script",
    "Scripted replies, one per line (dry run)", "reply one\nreply two",
    true);
  const runBtn = button("Run scripted dry run");
  const [compactWrap, compactText] = field("pr-session-compact",
    "Compaction summary", "what happened so far");
  const compactBtn = button("Compact (keep last 1)");
  const sessionRow = el("div", "", "row");
  sessionRow.append(sessionCreate, appendBtn, steerBtn, followBtn, runBtn, compactBtn);
  box.append(titleWrap, firstWrap, appendWrap, scriptWrap, compactWrap, sessionRow, out);
  const sessionView = (v) => {
    sessionId = v.session_id; sessionHead = v.head; showSelected();
    return {session_id: v.session_id, head: v.head, heads: v.heads,
            context: v.context, queue: v.queue,
            receipt_sha256: v.receipt.sha256,
            status: v.status, dry_run: v.dry_run, error: v.error,
            provider_note: v.provider_note};
  };
  const act = (btn, label, method, args) => {
    btn.onclick = () => run(label, async () => {
      if (!sessionId) throw new Error("Start a session first.");
      return sessionView(await api(method, args()));
    });
  };
  sessionCreate.onclick = () => run("Session:", async () =>
    sessionView(await api("session_create", {room: room.value,
      title: title.value, first_message: first.value})));
  act(appendBtn, "Session:", "session_append", () => ({
    session_id: sessionId, parent_id: sessionHead,
    text: appendText.value, role: "user"}));
  act(steerBtn, "Session:", "session_queue", () => ({
    session_id: sessionId, mode: "steer", text: appendText.value}));
  act(followBtn, "Session:", "session_queue", () => ({
    session_id: sessionId, mode: "follow_up", text: appendText.value}));
  act(runBtn, "Session dry run:", "session_run_faux", () => ({
    session_id: sessionId,
    replies: script.value.split("\n").filter((l) => l.trim())}));
  act(compactBtn, "Session:", "session_compact", () => ({
    session_id: sessionId, summary: compactText.value, keep_last: 1}));
  window.clearPartnerRuns = () => {
    missionId = null; sessionId = null; sessionHead = null;
    showSelected();
    out.textContent = ""; editBox.replaceChildren();
  };
})();
