"use strict";
/* Agent control room: board, ACP registry, diff review, receipts. Server state only. */
(function buildControlRoom() {
  const box = document.getElementById("control-room-app");
  if (!box || document.getElementById("cr-board")) return;
  const STATUSES = ["needs_attention", "working", "idle", "done", "failed"];
  const GROUPS = [["needs_attention", "Needs attention"],
    ["working", "Working"], ["pinned", "Pinned"],
    ["idle_done", "Idle & done"]];
  let selected = null;      // session id the diff/receipt act on
  let diffState = null;     // last server diff payload
  let busy = false;
  let epoch = 0;
  let activeEpoch = 0;
  let activeGen = typeof generation !== "undefined" ? generation : 0;
  const stale = () => activeEpoch !== epoch ||
    (typeof generation !== "undefined" && activeGen !== generation);

  const out = el("p", "", "meta");
  out.setAttribute("aria-live", "polite");
  const boardBox = el("div", "", ""); boardBox.id = "cr-board";
  const agentsBox = el("div", "", "");
  const diffBox = el("div", "", "");

  let fieldSeq = 0;
  const field = (label, placeholder, multiline) => {
    const wrap = el("div", "", "");
    const input = document.createElement(multiline ? "textarea" : "input");
    if (multiline) input.rows = 5;
    input.id = "cr-field-" + (++fieldSeq);
    input.placeholder = placeholder || "";
    input.autocomplete = "off";
    const lab = el("label", label); lab.htmlFor = input.id;
    wrap.append(lab, input);
    return [wrap, input];
  };
  const select = (label, options) => {
    const wrap = el("div", "", "");
    const input = document.createElement("select");
    input.id = "cr-field-" + (++fieldSeq);
    for (const [value, text] of options) {
      const o = document.createElement("option");
      o.value = value; o.textContent = text; input.append(o);
    }
    const lab = el("label", label); lab.htmlFor = input.id;
    wrap.append(lab, input);
    return [wrap, input];
  };
  const button = (label, fn) => {
    const b = el("button", label, "secondary");
    b.type = "button";
    b.addEventListener("click", () => run(fn));
    return b;
  };
  async function run(fn) {
    if (busy) return;
    busy = true;
    activeEpoch = epoch;
    activeGen = typeof generation !== "undefined" ? generation : 0;
    box.querySelectorAll("button,input,select,textarea").forEach((b) => { b.disabled = true; });
    try { await fn(); }
    catch (e) { if (!stale()) out.textContent = "Failed: " + String(e.message || e); }
    finally {
      busy = false;
      box.querySelectorAll("button,input,select,textarea").forEach((b) => { b.disabled = false; });
    }
  }
  const download = (name, text, type) => {
    const url = URL.createObjectURL(new Blob([text], {type}));
    const a = document.createElement("a");
    a.href = url; a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  };

  /* ---------------------------------------------------------- board */
  function sessionCard(s) {
    const card = el("article", "", "card");
    const head = el("p", "", "");
    head.append(el("strong", s.title),
      el("span", " · " + s.status.replace("_", " ") +
        (s.pinned ? " · pinned" : "") +
        (s.agent ? " · " + s.agent : ""), "meta"));
    card.append(head);
    if (s.task) card.append(el("p", s.task, "meta"));
    if (s.evidence) card.append(el("p", "Evidence: " + s.evidence, "meta"));
    const row = el("div", "", "row");
    const [statusWrap, statusSel] = select("Move to",
      STATUSES.map((v) => [v, v.replace("_", " ")]));
    statusSel.value = s.status;
    row.append(statusWrap,
      button("Move", async () => {
        const r = await api("control_session_transition",
          {session_id: s.id, status: statusSel.value});
        if (stale()) return;
        out.textContent = s.title + " → " + r.status + " (saved)";
        await refresh();
      }),
      button(s.pinned ? "Unpin" : "Pin", async () => {
        await api("control_session_pin",
          {session_id: s.id, pinned: !s.pinned});
        if (stale()) return;
        await refresh();
      }),
      button("Review diff / receipt", async () => {
        const d = await api("control_diff_get", {session_id: s.id});
        if (stale()) return;
        selected = s.id;
        out.textContent = "Selected: " + s.title;
        renderDiff(d);
      }),
      button("Delete", async () => {
        await api("control_session_delete", {session_id: s.id});
        if (stale()) return;
        if (selected === s.id) { selected = null; diffBox.replaceChildren(); }
        await refresh();
      }));
    card.append(row);
    return card;
  }
  async function refresh() {
    const data = await api("control_board", {});
    if (stale()) return;
    boardBox.replaceChildren();
    for (const [key, label] of GROUPS) {
      const items = data.groups[key] || [];
      const total = (data.counts || {})[key] ?? items.length;
      boardBox.append(el("h3", label + " (" + total + ")" +
        (total > items.length ? " \u2014 showing " + items.length + " of " + total : "")));
      if (!items.length) boardBox.append(el("p", "Nothing here.", "meta"));
      for (const s of items) boardBox.append(sessionCard(s));
    }
    const agents = await api("control_agent_list", {});
    if (stale()) return;
    agentsBox.replaceChildren();
    if (!agents.agents.length) {
      agentsBox.append(el("p", "No agents registered yet.", "meta"));
    }
    for (const a of agents.agents) {
      const row = el("div", "", "row");
      const last = a.last_test
        ? " · last test " + (a.last_test.ok ? "passed" : "FAILED") +
          " — " + a.last_test.detail
        : " · never tested";
      row.append(el("span",
        a.name + " · " + a.transport +
        (a.mock ? " (mock — synthetic, not a real agent)" : " · " + a.target) +
        last, "meta"),
        button("Test connection", async () => {
          const r = await api("control_agent_test", {agent_id: a.id});
          if (stale()) return;
          out.textContent = a.name + ": " + r.detail +
            " (" + r.ms + " ms)";
          await refresh();
        }),
        button("Remove", async () => {
          await api("control_agent_remove", {agent_id: a.id});
          if (stale()) return;
          out.textContent = "Removed " + a.name;
          await refresh();
        }));
      agentsBox.append(row);
    }
  }

  /* ----------------------------------------------------------- diff */
  function renderDiff(d) {
    if (stale()) return;
    diffState = d;
    diffBox.replaceChildren();
    if (!d.files.length) {
      diffBox.append(el("p", d.note || "No diff attached yet.", "meta"));
      return;
    }
    const included = new Set(d.included);
    const incFiles = d.files.filter((f) => f.included);
    diffBox.append(el("p",
      incFiles.length + "/" + d.files.length + " files included · +" +
      incFiles.reduce((n, f) => n + f.additions, 0) + "/-" +
      incFiles.reduce((n, f) => n + f.deletions, 0) +
      " in included files (totals +" + d.additions + "/-" +
      d.deletions + ")", "meta"));
    for (const f of d.files) {
      const row = el("div", "", "row");
      const toggle = document.createElement("input");
      toggle.type = "checkbox";
      toggle.id = "cr-field-" + (++fieldSeq);
      toggle.checked = f.included;
      const lab = el("label", "Include " + f.path);
      lab.htmlFor = toggle.id;
      toggle.addEventListener("change", () => {
        if (busy) { toggle.checked = f.included; return; }
        run(async () => {
          const next = new Set(diffState.included);
          if (toggle.checked) next.add(f.index);
          else next.delete(f.index);
          const d = await api("control_diff_included",
            {session_id: selected, included: [...next]});
          if (stale()) return;
          renderDiff(d);
          out.textContent = f.path + (toggle.checked
            ? " included" : " pending (excluded)") + " — saved";
        });
      });
      row.append(toggle, lab);
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      summary.append(el("span",
        f.path + "  +" + f.additions + "/-" + f.deletions +
        (f.binary ? " · binary" : "") +
        (f.included ? "" : " · pending")));
      details.append(summary);
      const pre = el("pre", "", "meta");
      pre.style.whiteSpace = "pre-wrap";
      pre.style.overflowWrap = "anywhere";
      pre.textContent = f.lines.map((l) =>
        (l.kind === "add" ? "+ " : l.kind === "del" ? "- " :
         l.kind === "hunk" ? "" : "  ") + l.text).join("\n") +
        (f.truncated ? "\n… (lines truncated in view; counts are full)" : "");
      details.append(pre);
      diffBox.append(row, details);
    }
  }

  /* ---------------------------------------------------------- forms */
  const [titleWrap, titleIn] = field("New session title", "Fix the flaky test");
  const [agentWrap, agentIn] = field("Agent", "who is doing it");
  const [taskWrap, taskIn] = field("Task", "what was delegated");
  const [statusWrap, statusIn] = select("Start as",
    STATUSES.map((v) => [v, v.replace("_", " ")]));
  statusIn.value = "working";

  const [nameWrap, nameIn] = field("Agent name", "my-acp-agent");
  const [transportWrap, transportIn] = select("Transport",
    [["stdio", "stdio command"], ["http", "HTTP endpoint"],
     ["mock", "mock (synthetic, labelled)"]]);
  const [targetWrap, targetIn] = field("Command or endpoint",
    "my-agent --acp   or   http://127.0.0.1:7777/acp");

  const [diffWrap, diffIn] = field("Unified diff for selected session",
    "paste git diff output", true);

  box.append(
    el("p", "Sessions persist on this host with a real status history. " +
      "Registry test sends one ACP initialize handshake: stdio agents " +
      "run argv-only, owner-only, 6s cap, scrubbed environment " +
      "(PATH/SystemRoot/TEMP/LANG only) in a scratch folder; on " +
      "Windows a .cmd/.bat shim runs via cmd.exe /c. The mock answers " +
      "in-process and is labelled mock. Registering does not run tasks.",
      "meta"),
    out,
    el("h3", "Sessions"), boardBox,
    titleWrap, agentWrap, taskWrap, statusWrap,
    button("Add session", async () => {
      const s = await api("control_session_create",
        {title: titleIn.value, agent: agentIn.value,
         task: taskIn.value, status: statusIn.value});
      if (stale()) return;
      titleIn.value = ""; taskIn.value = "";
      selected = s.id;
      diffState = null; diffBox.replaceChildren(); diffIn.value = "";
      out.textContent = "Session added: " + s.title + " (" + s.status + ")";
      await refresh();
    }),
    button("Refresh board", refresh),
    el("h3", "ACP agent registry (settings)"), agentsBox,
    nameWrap, transportWrap, targetWrap,
    button("Add agent", async () => {
      const a = await api("control_agent_add",
        {name: nameIn.value, transport: transportIn.value,
         target: targetIn.value});
      if (stale()) return;
      nameIn.value = ""; targetIn.value = "";
      out.textContent = "Registered " + a.name + " (" + a.transport +
        (a.mock ? ", mock" : "") + ") — test it to verify.";
      await refresh();
    }),
    el("h3", "Session diff"), diffWrap,
    button("Attach diff to selected session", async () => {
      if (!selected) { out.textContent = "Select a session first " +
        "(Review diff / receipt)."; return; }
      const d = await api("control_diff_attach",
        {session_id: selected, diff: diffIn.value});
      if (stale()) return;
      renderDiff(d);
      out.textContent = "Diff attached and parsed.";
      await refresh();
    }),
    diffBox,
    el("h3", "Delegation receipt"),
    button("Export receipt (.md)", async () => {
      if (!selected) { out.textContent = "Select a session first."; return; }
      const r = await api("control_receipt", {session_id: selected});
      if (stale()) return;
      download("delegation-receipt.md", r.markdown, "text/markdown");
      out.textContent = "Receipt exported.";
    }),
    button("Export receipt (.json)", async () => {
      if (!selected) { out.textContent = "Select a session first."; return; }
      const r = await api("control_receipt", {session_id: selected});
      if (stale()) return;
      download("delegation-receipt.json",
        JSON.stringify(r.receipt, null, 2), "application/json");
      out.textContent = "Receipt exported.";
    }));
  globalThis.clearControlRoom = () => {
    epoch += 1;
    selected = null; diffState = null;
    boardBox.replaceChildren(); agentsBox.replaceChildren();
    diffBox.replaceChildren(); out.textContent = "";
    box.querySelectorAll("input,textarea").forEach((n) => {
      if (n.type === "checkbox") n.checked = false; else n.value = "";
    });
  };
  document.addEventListener("kevoroom-signed-out",
    () => globalThis.clearControlRoom());
  run(refresh).catch(() => {
    out.textContent = "Sign in as owner, then Refresh board.";
  });
})();
