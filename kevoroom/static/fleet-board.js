"use strict";
/* Fleet Board, lazy on first More open. Owner-only fleet_route decides
   placement; this panel only collects the registry + one thread and
   shows the decision. The registry starts empty (every install starts
   empty); sample machines load only on an explicit tap. Last-seen is
   typed by hand and labelled manual everywhere — no live heartbeat is
   claimed, nothing is dispatched, and approving here records your tap
   on this device only; a real runner must still enforce it. A typed
   last_seen_minutes_ago is converted once to an absolute last_seen
   timestamp and persisted, so it ages honestly instead of refreshing
   on every route or reopen. */
(function fleetBoard() {
  const host = $("fleet-app");
  // Retry after a failed lazy load: the loader leaves a "could not
  // load" text node in the host; that is not an initialized panel.
  if (!host || host.querySelector("#fleet-registry")) return;
  host.textContent = "";
  const KEY = "kevoroom-fleet-registry";
  const sample = [
    {id: "laptop", role: "controller", os: "windows", awake: false,
     often_offline: true, balance: "manual-only",
     capabilities: ["agent-thread"], projects: ["KevoRoom"],
     last_seen_minutes_ago: 5},
    {id: "linux-box", always_on: true, balance: "prefer",
     capabilities: ["agent-thread", "ci", "linux-vm", "windows-vm"],
     projects: ["KevoRoom"], last_seen_minutes_ago: 0},
    {id: "mini", os: "macos", arch: "arm64", apple_silicon: true,
     always_on: true,
     capabilities: ["agent-thread", "ios-build", "macos-build", "macos-vm"],
     projects: ["KevoRoom"], last_seen_minutes_ago: 0},
  ];
  function field(labelText, input) {
    const label = el("label", labelText);
    label.htmlFor = input.id;
    const wrap = el("div", "", "row");
    wrap.append(label, input);
    return wrap;
  }
  function text(id, value) {
    const input = el("input");
    input.id = id; input.type = "text"; input.value = value || "";
    return input;
  }
  function select(id, values) {
    const input = el("select");
    input.id = id;
    values.forEach((v) => {
      const option = el("option", v); option.value = v; input.append(option);
    });
    input.value = values[0];
    return input;
  }
  const note = el("p",
    "Bedroom datacenter pattern. Machine registry + thread routing "
    + "(prefer / normal / manual pin) + capability and project match. "
    + "Full access waits for your approval; read-only does not, unless "
    + "it must read the controller. Placement only: nothing is "
    + "dispatched, no tunnel is opened, and no private-network app is "
    + "installed from here. Device UNVERIFIED. Registry (JSON, saved "
    + "on this device only) starts empty — add your own machines, or "
    + "load the sample explicitly. Per machine: role, always_on, "
    + "capabilities (ci / linux-vm / windows-vm / ios-build / "
    + "macos-vm / agent-thread), projects it has checked out, and "
    + "last_seen_minutes_ago typed by hand — manual entry — not a live heartbeat. "
    + "On Route it becomes an absolute last_seen timestamp that is "
    + "saved and ages from then; it is never refreshed by routing or "
    + "reopening. Over 15 minutes old counts stale and gets zero jobs. "
    + "Optional per machine: balance (prefer / normal / less-often / "
    + "manual-only — manual-only is never auto-picked, pin it by hand), "
    + "often_offline (auto routing uses it only when nothing steadier "
    + "fits), and watts (your declared draw; the board estimates "
    + "always-on kWh/month from declared watts only, unknown stays "
    + "unknown).",
    "meta");
  const registry = el("textarea");
  registry.id = "fleet-registry"; registry.rows = 12;
  registry.value = localStorage.getItem(KEY) || "[]";
  const registryLabel = el("label", "Machine registry");
  registryLabel.htmlFor = "fleet-registry";
  const sampleBtn = el("button", "Load sample machines (example only)",
    "secondary");
  sampleBtn.type = "button";
  const threadId = text("fleet-thread", "thread-1");
  const project = text("fleet-project", "");
  const kind = select("fleet-kind",
    ["agent-thread", "ci", "linux-vm", "windows-vm", "ios-build",
     "macos-build", "macos-vm", "local-model", "overflow-compute"]);
  const mode = select("fleet-mode", ["normal", "prefer", "manual"]);
  const target = text("fleet-target", "");
  const access = select("fleet-access", ["read-only", "full"]);
  const needsData = el("input");
  needsData.id = "fleet-needs-data"; needsData.type = "checkbox";
  const routeBtn = el("button", "Route thread");
  routeBtn.type = "button";
  const out = el("pre", "", "meta");
  out.setAttribute("role", "status");
  out.setAttribute("aria-live", "polite");
  const approveBtn = el("button", "Approve full access", "secondary");
  approveBtn.type = "button";
  approveBtn.hidden = true;
  host.append(note, registryLabel, registry, sampleBtn,
    field("Thread", threadId), field("Project", project),
    field("Kind", kind), field("Routing (prefer/normal/manual)", mode),
    field("Preferred / pinned machine", target),
    field("Access", access),
    field("Must read the controller", needsData),
    routeBtn, approveBtn, out);

  sampleBtn.addEventListener("click", () => {
    registry.value = JSON.stringify(sample, null, 2);
    out.textContent = "Sample machines loaded as an example only — "
      + "edit them into your real machines before routing. Nothing "
      + "is saved until you route.";
  });

  approveBtn.addEventListener("click", () => {
    approveBtn.hidden = true;
    out.textContent += "\nApproved by your tap just now, on this device "
      + "only. Placement only — nothing was dispatched; a runner must "
      + "still enforce this approval before any write/run.";
  });

  routeBtn.addEventListener("click", async () => {
    approveBtn.hidden = true;
    try {
      const now = Date.now() / 1000;
      const parsed = JSON.parse(registry.value);
      if (!Array.isArray(parsed)) {
        throw new Error("registry must be a JSON array of machines");
      }
      if (!parsed.length) {
        throw new Error("registry is empty — add your machines "
          + "first, or load the sample to see the shape");
      }
      const machines = parsed.map((m) => {
        const copy = Object.assign({}, m);
        if (copy.last_seen_minutes_ago !== undefined) {
          const ago = Number(copy.last_seen_minutes_ago);
          if (!Number.isFinite(ago) || ago < 0) {
            throw new Error("last_seen_minutes_ago must be a number >= 0");
          }
          // Convert the hand-typed observation once, to an absolute
          // timestamp, and persist it below: later routes/reopens
          // reuse it unchanged, so the entry goes stale honestly.
          copy.last_seen = now - ago * 60;
          delete copy.last_seen_minutes_ago;
        }
        return copy;
      });
      registry.value = JSON.stringify(machines, null, 2);
      localStorage.setItem(KEY, registry.value);
      const job = {id: threadId.value.trim(), kind: kind.value,
        project: project.value.trim(), routing_mode: mode.value,
        access: access.value,
        needs_controller_data: needsData.checked};
      if (mode.value === "prefer") {
        job.preferred_machine = target.value.trim();
      }
      if (mode.value === "manual") {
        job.pinned_machine = target.value.trim();
      }
      const r = await api("fleet_route", {machines, jobs: [job], now});
      const d = r.decisions[0];
      const health = Object.entries(r.health).map(([id, h]) =>
        id + ": last-seen " + h.state + " (" + h.source + ")").join("\n");
      out.textContent =
        d.job_id + " → " + (d.machine_id || "queued — no eligible machine")
        + "\nstatus: " + d.status + " · " + d.routing_mode + " · "
        + d.access + " access"
        + (d.project ? " · project " + d.project : "")
        + "\n" + d.reasons.join("\n")
        + (Object.keys(d.rejected).length
          ? "\npassed over: " + Object.entries(d.rejected)
              .map(([id, why]) => id + " (" + why + ")").join("; ")
          : "")
        + (health ? "\n" + health : "")
        + (r.summary && r.summary.power
            && r.summary.power.est_kwh_month !== null
          ? "\nalways-on power: est. " + r.summary.power.est_kwh_month
            + " kWh/month from declared watts"
            + (r.summary.power.partial
              ? " (partial — some always-on machines declare no watts)"
              : "")
          : "")
        + "\n" + r.note;
      approveBtn.textContent = d.access === "full"
        ? "Approve full access" : "Approve controller read";
      approveBtn.hidden = d.status !== "awaiting-approval";
    } catch (e) { out.textContent = "Fleet Board: " + e.message; }
  });
})();
