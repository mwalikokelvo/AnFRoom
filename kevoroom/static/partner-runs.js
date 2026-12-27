"use strict";
// Partner runs show server receipts only.
(function buildPartnerRuns() {
  const box = document.getElementById("partner-runs-app");
  if (!box || document.getElementById("pr-room")) return;
  let missionId, sessionId, sessionHead, visit = 0, active, editVisit = 0;
  const owner = () => localStorage.getItem(tokenKey);
  let seenOwner = owner();
  const fields = [];
  const field = (id, label, placeholder) => {
    const wrap = el("div", "", "");
    const input = document.createElement("input");
    input.id = id; input.placeholder = placeholder || "";
    input.autocomplete = "off"; fields.push(input);
    const lab = el("label", label); lab.htmlFor = id;
    wrap.append(lab, input);
    return [wrap, input];
  };
  const button = (label, cls) => {
    const b = el("button", label, cls || "secondary");
    b.type = "button"; return b;
  };
  const out = el("pre", "", "meta"); out.id = "pr-out";
  out.setAttribute("aria-live", "polite");
  out.style.whiteSpace = "pre-wrap";
  out.style.overflowWrap = "anywhere";
  const show = (label, data) => {
    out.textContent = label + "\n" + JSON.stringify(data, null, 2);
  };
  const run = async (label, fn, permitted = () => true) => {
    if (owner() !== seenOwner) { clear(); return; }
    if (selected !== room.value) { clear(true); return; }
    if (active || !permitted()) return;
    const epoch = visit, token = owner(), target = room.value;
    const same = () => epoch === visit && token === owner() && target === room.value;
    const current = () => active === same && same();
    const check = () => { if (!current()) throw Error("Selection changed."); };
    const call = (method, args) => { check(); return api(method, args); };
    call.check = check;
    active = same;
    try {
      const data = await fn(call, same);
      if (current()) show(label, data);
    } catch (e) {
      if (current()) show(label + " failed:", String(e.message || e));
    } finally {
      if (active === same) active = null;
    }
  };

  const [roomWrap, room] = field("pr-room", "Room name", "private room");
  box.append(el("p",
    "Dispatch creates real room tasks; partners build in their own " +
    "worktrees. No agent, shell, or live provider runs here.", "meta"),
    roomWrap);

  box.append(el("h3", "Mission: role team, dispatched as room tasks"));
  box.append(el("p",
    "Coder and reviewer must be registered partners on different " +
    "models. Tasks start as Proposed intake until a Prompt Pyramid " +
    "gate is attached; partners claim and build in their own " +
    "worktrees — nothing executes here.", "meta"));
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
  const missionCreate = button("Dispatch mission", "");
  missionCreate.id = "pr-mission-create";
  const missionList = button("List missions");
  const completeNext = button("Complete next task");
  const failNext = button("Fail next task");
  const pauseBtn = button("Pause / resume");
  const missionRow = el("div", "", "row");
  missionRow.append(missionCreate, missionList, completeNext,
                    failNext, pauseBtn);
  box.append(jobWrap, threadWrap, coderWrap, coderModelWrap, revWrap,
             revModelWrap, missionRow);
  missionCreate.onclick = () => run("Mission dispatched:", async (call) => {
    const m = await call("mission_create", {
      room: room.value, job: job.value,
      asking_thread: thread.value || "room",
      team: [{role: "coder", agent: coder.value,
              model: coderModel.value},
             {role: "reviewer", agent: reviewer.value,
              model: reviewerModel.value}]});
    call.check(); missionId = m.mission_id;
    return {mission_id: m.mission_id, state: m.state,
            tasks: m.tasks.map((t) => t.role + " -> " + t.agent +
              " (" + t.room_task_status + ", " + t.worktree + ")"),
            receipt: m.receipt, executes: m.executes};
  });
  missionList.onclick = () => run("Missions:", async (call) => {
    const r = await call("mission_list", {room: room.value});
    call.check(); missionId = r.missions[0]?.mission_id;
    return r.missions.map((m) => ({mission_id: m.mission_id,
      job: m.job, state: m.state}));
  });
  const missionEvent = (type) => run("Mission:", async (call) => {
    const id = missionId;
    if (!id) throw new Error("Dispatch or list a mission first.");
    const m = await call("mission_get", {mission_id: id});
    const next = m.state.next_task;
    const event = type === "pause"
      ? (m.state.status === "paused" ? "mission_resumed"
                                     : "mission_paused")
      : type;
    if (event.startsWith("task_") && !next)
      throw new Error("No next task: mission is " + m.state.status + ".");
    const updated = await call("mission_event", {
      mission_id: id, event_type: event, task_id: next});
    return {state: updated.state,
            tasks: updated.tasks.map((t) => t.role + ": " +
              t.room_task_status)};
  });
  completeNext.onclick = () => missionEvent("task_completed");
  failNext.onclick = () => missionEvent("task_failed");
  pauseBtn.onclick = () => missionEvent("pause");

  box.append(el("h3", "Approve every partner edit"));
  box.append(el("p",
    "Partners request through the API; reads flow, edits wait here " +
    "for your decision. An approval is consumed exactly once for " +
    "the exact tool + summary shown, then expires. An adapter that " +
    "never checks in is not gated by this room.", "meta"));
  const editList = button("List edit requests");
  editList.id = "pr-edit-list";
  const editBox = el("div", "", ""); editBox.id = "pr-edit-requests";
  box.append(editList, editBox);
  const loadEdits = async (call, same) => {
    call.check();
    const version = ++editVisit;
    const permitted = () => same() && version === editVisit;
    const r = await call("edit_gate_list", {room: room.value});
    call.check(); editBox.replaceChildren(...r.requests.map((req) => {
      const card = el("article", "", "card");
      card.append(el("h3", req.tool + " — " + req.status),
                  el("p", req.summary, "meta"));
      if (req.status === "pending") {
        const row = el("div", "", "row");
        const yes = button("Approve this edit", "");
        const no = button("Deny");
        const decide = (approve) => run("Edit request:", async (call, same) => {
          ++editVisit; editBox.replaceChildren();
          const d = await call("edit_gate_decide", {request_id: req.request_id, approve});
          await loadEdits(call, same); return d;
        }, permitted);
        yes.onclick = () => decide(true);
        no.onclick = () => decide(false);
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
    "Append-only history with branch, compaction and a SHA-256 " +
    "receipt. No live provider is connected: scripted replies run " +
    "as a labelled dry run; real partner replies append as nodes.",
    "meta"));
  const [titleWrap, title] = field("pr-session-title", "Session title",
    "partner session");
  const [firstWrap, first] = field("pr-session-first", "First message",
    "plan the work");
  const sessionCreate = button("Start session", "");
  sessionCreate.id = "pr-session-create";
  const [appendWrap, appendText] = field("pr-session-append",
    "Append to head (branch: append under an older node via API)",
    "next message");
  const appendBtn = button("Append message");
  const steerBtn = button("Queue steer");
  const followBtn = button("Queue follow-up");
  const [scriptWrap, script] = field("pr-session-script",
    "Scripted replies, one per line (dry run)", "reply one");
  const runBtn = button("Run scripted dry run");
  const [compactWrap, compactText] = field("pr-session-compact",
    "Compaction summary", "what happened so far");
  const compactBtn = button("Compact (keep last 1)");
  const sessionRow = el("div", "", "row");
  sessionRow.append(sessionCreate, appendBtn, steerBtn, followBtn,
                    runBtn, compactBtn);
  box.append(titleWrap, firstWrap, appendWrap, scriptWrap, compactWrap,
             sessionRow, out);
  const sessionView = (v, call) => {
    call.check(); sessionId = v.session_id; sessionHead = v.head;
    return {session_id: v.session_id, head: v.head, heads: v.heads,
            context: v.context, queue: v.queue,
            receipt_sha256: v.receipt.sha256,
            status: v.status, dry_run: v.dry_run, error: v.error,
            provider_note: v.provider_note};
  };
  sessionCreate.onclick = () => run("Session:", async (call) =>
    sessionView(await call("session_create", {room: room.value,
      title: title.value, first_message: first.value}), call));
  const session = (method, args, label = "Session:") => run(label, async (call) => {
    if (!sessionId) throw new Error("Start a session first.");
    return sessionView(await call(method, {session_id: sessionId, ...args}), call);
  });
  appendBtn.onclick = () => session("session_append", {
    parent_id: sessionHead, text: appendText.value, role: "user"});
  steerBtn.onclick = () => session("session_queue", {mode: "steer", text: appendText.value});
  followBtn.onclick = () => session("session_queue", {mode: "follow_up", text: appendText.value});
  runBtn.onclick = () => session("session_run_faux", {
    replies: script.value.split("\n").filter(l => l.trim())}, "Session dry run:");
  compactBtn.onclick = () => session("session_compact", {summary: compactText.value, keep_last: 1});

  let selected = room.value;
  function clear(keepRoom = false) {
    ++visit; ++editVisit; active = null; seenOwner = owner();
    missionId = sessionId = sessionHead = null;
    fields.forEach(f => { if (!keepRoom || f !== room) f.value = ""; });
    selected = room.value;
    out.textContent = ""; editBox.replaceChildren();
  }
  room.oninput = room.onchange = () => {
    if (selected !== room.value) clear(true);
  };
  window.clearPartnerRuns = () => clear();
  window.addEventListener("storage", e => {
    if (e.key === tokenKey || e.key === null) clear();
  });
})();
