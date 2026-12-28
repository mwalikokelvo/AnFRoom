// Agent-threat guards panel: live state from /api/guard_state --
// connected-tools risk map computed from actual grants, per-agent
// scopes with owner grant/revoke, pending approvals with
// approve/deny, monitor alerts and hash-chain verdict, trifecta
// verdicts. Enforcement lives in dispatch (agent_guard.py); this
// panel only shows and drives that real state.
(function () {
  var root = document.getElementById("agent-guard-app");
  if (!root) return;
  function el(tag, text) {
    var e = document.createElement(tag);
    if (text) e.textContent = text;
    return e;
  }
  function api(method, args) {
    var token = localStorage.getItem("kevoroom-owner-token") || "";
    if (!token) return Promise.reject(new Error("Enter your owner token first."));
    return fetch("/api/" + method, {
      method: "POST",
      headers: {"Content-Type": "application/json",
                "Authorization": "Bearer " + token},
      body: JSON.stringify({args: args || {}})
    }).then(function (r) {
      return r.json().then(function (j) {
        if (!r.ok) throw new Error(j.error || ("HTTP " + r.status));
        return j.result !== undefined ? j.result : j;
      });
    });
  }
  var out = el("div"); out.setAttribute("aria-live", "polite");
  var refresh = el("button", "Refresh guard state"); refresh.type = "button";
  root.appendChild(refresh); root.appendChild(out);

  function section(title) {
    var h = el("h3", title); out.appendChild(h); return h;
  }
  function line(text) { var p = el("p", text); p.className = "meta"; out.appendChild(p); }

  function render(state) {
    out.textContent = "";
    line(state.honest_boundary);
    section("Connected-tools risk map (from live grants)");
    state.risk_map.surfaces.forEach(function (s) {
      var who = s.access.length
        ? s.access.map(function (a) { return a.agent + ":" + a.action; }).join(", ")
        : "no agent connected";
      line(s.surface + " · sensitivity " + s.sensitivity + " · " + who +
           (state.tools[s.tool].executor_wired ? " · executor wired"
                                               : " · no executor wired (calls park)"));
    });
    if (state.risk_map.blast_radius.length) {
      section("Blast-radius paths");
      state.risk_map.blast_radius.forEach(function (b) {
        line("[" + b.severity + "] " + b.agent + ": " + b.path +
             " — " + b.mitigation);
      });
    }
    section("Agent scopes (least privilege, default-deny)");
    if (!state.scopes.length) line("No scopes granted. Every connected-tool call is denied.");
    state.scopes.forEach(function (g) {
      var row = el("p"); row.className = "meta";
      row.appendChild(el("span", g.agent + " · " + g.tool + " · " + g.action + " "));
      var btn = el("button", "Revoke"); btn.type = "button";
      btn.addEventListener("click", function () {
        api("guard_revoke", {agent_id: g.agent_id, tool: g.tool, action: g.action})
          .then(load).catch(showErr);
      });
      row.appendChild(btn); out.appendChild(row);
    });
    var form = el("div");
    var agentLab = el("label", "Agent"); agentLab.htmlFor = "guard-agent";
    var agentSel = el("select"); agentSel.id = "guard-agent";
    state.agents.forEach(function (a) {
      var o = el("option", a.name + " (" + a.role + ")"); o.value = a.agent_id;
      agentSel.appendChild(o);
    });
    var toolLab = el("label", "Connected tool"); toolLab.htmlFor = "guard-tool";
    var toolSel = el("select"); toolSel.id = "guard-tool";
    Object.keys(state.tools).forEach(function (t) {
      var o = el("option", t + " — " + state.tools[t].surface); o.value = t;
      toolSel.appendChild(o);
    });
    var actionLab = el("label", "Action"); actionLab.htmlFor = "guard-action";
    var actionSel = el("select"); actionSel.id = "guard-action";
    function fillActions() {
      actionSel.textContent = "";
      state.tools[toolSel.value].actions.forEach(function (a) {
        var o = el("option", a); o.value = a; actionSel.appendChild(o);
      });
    }
    toolSel.addEventListener("change", fillActions); fillActions();
    var grantBtn = el("button", "Grant scope (owner only)"); grantBtn.type = "button";
    grantBtn.addEventListener("click", function () {
      api("guard_grant", {agent_id: agentSel.value, tool: toolSel.value,
                          action: actionSel.value}).then(load).catch(showErr);
    });
    form.appendChild(agentLab); form.appendChild(agentSel);
    form.appendChild(toolLab); form.appendChild(toolSel);
    form.appendChild(actionLab); form.appendChild(actionSel);
    form.appendChild(grantBtn);
    out.appendChild(form);

    section("Pending approvals (send / delete / publish / spend)");
    if (!state.pending_approvals.length) line("None pending.");
    state.pending_approvals.forEach(function (a) {
      var row = el("p"); row.className = "meta";
      row.appendChild(el("span",
        a.action + " via " + a.tool + " · to " + a.destination +
        " · " + a.summary +
        " · payload " + a.payload_hash + " · " +
        a.classification.level + " · trifecta legs: " +
        Object.keys(a.trifecta).filter(function (k) { return a.trifecta[k]; })
          .join("+") + " "));
      ["Approve", "Deny"].forEach(function (label) {
        var btn = el("button", label); btn.type = "button";
        btn.addEventListener("click", function () {
          api("guard_approval_decide", {approval_id: a.approval_id,
              approve: label === "Approve"}).then(load).catch(showErr);
        });
        row.appendChild(btn);
      });
      out.appendChild(row);
    });

    section("Independent monitor");
    line(state.monitor.ok
      ? "Hash chain intact · " + state.monitor.receipts + " receipts. " +
        "The monitor cannot be disabled or cleared from inside the room."
      : "TAMPER DETECTED at receipt " + state.monitor.broken_at +
        ": " + state.monitor.reason);
    if (!state.alerts.length) line("No alerts.");
    state.alerts.forEach(function (a) {
      line("#" + a.seq + " " + a.kind + " · " + (a.tool || "-") + "/" +
           (a.action || "-") + " · " + JSON.stringify(a.detail));
    });
    var tri = state.recent_receipts.filter(function (r) {
      return r.kind === "trifecta_blocked" ||
             (r.detail && r.detail.trifecta);
    });
    section("Trifecta verdicts (private + untrusted + external)");
    if (!tri.length) line("No trifecta verdicts yet.");
    tri.forEach(function (r) {
      line("#" + r.seq + " " + r.kind + " · " + r.tool + "/" + r.action +
           " · " + JSON.stringify(r.detail));
    });
  }
  function showErr(err) { out.textContent = "Guard panel: " + err.message; }
  function load() { api("guard_state", {}).then(render).catch(showErr); }
  refresh.addEventListener("click", load);
  load();
})();
