"use strict";
/* Workflow-as-connected-files journey: reframe -> gap-check -> stages.
   Text-only rendering (textContent), owner token shared with app.js. */
(function () {
  const root = document.getElementById("workflow-app");
  if (!root) return;
  const tokenKey = "kevoroom-owner-token";
  let current = null;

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
  function field(label, id, placeholder, rows) {
    const wrap = el("div");
    const lab = el("label", label); lab.htmlFor = id; wrap.append(lab);
    const input = rows ? document.createElement("textarea")
                       : document.createElement("input");
    input.id = id; input.placeholder = placeholder || "";
    if (rows) input.rows = rows; else input.type = "text";
    input.autocomplete = "off";
    wrap.append(input);
    return [wrap, input];
  }
  function parseRequired(text) {
    return text.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
      const i = l.indexOf(":");
      return i < 0 ? {key: l, label: l}
                   : {key: l.slice(0, i).trim(), label: l.slice(i + 1).trim()};
    });
  }
  function parseProvided(text) {
    const out = {};
    text.split("\n").map((l) => l.trim()).filter(Boolean).forEach((l) => {
      const i = l.indexOf("=");
      if (i > 0) out[l.slice(0, i).trim()] = l.slice(i + 1).trim();
    });
    return out;
  }

  const [roomW, roomIn] = field("Room name", "wf-room", "ops");
  const [titleW, titleIn] = field("Job (name the workflow, not an agent)",
    "wf-title", "e.g. Weekly report from partner notes");
  const [outcomeW, outcomeIn] = field("Outcome", "wf-outcome",
    "What finished looks like", 2);
  const [reqW, reqIn] = field("Required information (one per line: key: label)",
    "wf-required", "source: Source notes\ndeadline: Deadline", 3);
  const [provW, provIn] = field("Provided so far (one per line: key=value)",
    "wf-provided", "source=notes/week-1.md", 3);
  const startBtn = el("button", "Gap-check & start workflow");
  startBtn.type = "button"; startBtn.id = "wf-start";
  const listBtn = el("button", "Load my workflows", "secondary");
  listBtn.type = "button"; listBtn.id = "wf-list";
  const status = el("p", "", "meta"); status.id = "wf-status";
  status.setAttribute("aria-live", "polite");
  const detail = el("div"); detail.id = "wf-detail";
  const row = el("div", "", "row"); row.append(startBtn, listBtn);
  root.append(roomW, titleW, outcomeW, reqW, provW, row, status, detail);

  function render(job) {
    current = job;
    detail.replaceChildren();
    const card = el("article", "", "card");
    card.append(el("h3", job.title));
    card.append(el("p",
      "State: " + job.state + (job.ready ? " · ready" : " · BLOCKED by gaps")
      + " · linked task " + job.task_id + " (intake until gated)", "meta"));
    if (job.reframe && job.reframe.agent_framing) {
      card.append(el("p", "Reframe: drop the agent name — run it as: "
        + job.reframe.suggested_workflow_name));
    }
    if (job.gaps && job.gaps.length) {
      card.append(el("h4", "Gaps — work does not start until these land"));
      const ul = el("ul");
      job.gaps.forEach((g) => ul.append(el("li", g.key + ": " + g.question)));
      card.append(ul);
      const [fillW, fillIn] = field("Fill gaps (key=value, one per line)",
        "wf-fill", "", 2);
      const fillBtn = el("button", "Provide & re-check gaps");
      fillBtn.type = "button"; fillBtn.id = "wf-fill-btn";
      fillBtn.addEventListener("click", async () => {
        try {
          render(await api("workflow_fill", {
            workflow_id: job.workflow_id,
            provided: parseProvided(fillIn.value)}));
          status.textContent = "Gaps re-checked.";
        } catch (e) { status.textContent = e.message; }
      });
      card.append(fillW, fillBtn);
    }
    card.append(el("h4", "File graph — every arrow has a verb"));
    const graph = el("ul");
    (job.graph_lines || []).forEach((l) => graph.append(el("li", l)));
    card.append(graph);
    card.append(el("h4", "Stages"));
    const stages = el("ul");
    const walkStages = (job.walk && job.walk.stages) || [];
    (job.stages || []).forEach((s, i) => {
      const state = walkStages[i] ? walkStages[i].state : "pending";
      stages.append(el("li", s.folder + " · " + s.kind + " · " + state
        + " · writes " + s.writes + " · check: " + s.check));
    });
    card.append(stages);
    card.append(el("p", job.determinism, "meta"));
    const next = job.walk && job.walk.resume_stage;
    if (next && job.ready) {
      const [outW, outIn] = field("Output for next stage: " + next,
        "wf-output", "Paste the stage result (intake: leave blank, gap-check writes it)", 4);
      const approveWrap = el("label");
      const approve = document.createElement("input");
      approve.type = "checkbox"; approve.id = "wf-approved";
      approveWrap.append(approve,
        document.createTextNode(" Owner approval (review gate)"));
      const advBtn = el("button", "Write output & advance");
      advBtn.type = "button"; advBtn.id = "wf-advance";
      advBtn.addEventListener("click", async () => {
        try {
          const res = await api("workflow_advance", {
            workflow_id: job.workflow_id, stage: next,
            output: outIn.value, approved: approve.checked});
          render(res.workflow);
          status.textContent = res.complete
            ? "Workflow complete — every stage check passed."
            : "Stage written. Next: " + res.next_stage;
        } catch (e) { status.textContent = e.message; }
      });
      card.append(outW, approveWrap, advBtn);
    } else if (job.walk && job.walk.complete) {
      card.append(el("p", "Complete — cold-start walk passes from files alone."));
    }
    detail.append(card);
  }

  startBtn.addEventListener("click", async () => {
    try {
      status.textContent = "Gap-checking…";
      const job = await api("workflow_start", {
        room: roomIn.value.trim(), title: titleIn.value.trim(),
        outcome: outcomeIn.value.trim(),
        required: parseRequired(reqIn.value),
        provided: parseProvided(provIn.value)});
      render(job);
      status.textContent = job.ready
        ? "Ready: no gaps. Stages can run in order."
        : "Blocked: " + job.gaps.length + " gap(s) named above. "
          + "No work started, no credits burned.";
    } catch (e) { status.textContent = e.message; }
  });
  listBtn.addEventListener("click", async () => {
    try {
      const jobs = await api("workflow_list", {});
      if (!jobs.length) { status.textContent = "No workflows yet."; return; }
      render(jobs[0]);
      status.textContent = jobs.length + " workflow(s); showing newest.";
    } catch (e) { status.textContent = e.message; }
  });
})();
