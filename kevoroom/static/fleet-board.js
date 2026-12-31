"use strict";
/* Fleet Board, lazy on first More open. Owner-only fleet_route decides
   placement; this panel only collects the registry + one thread and
   shows the decision. Last-seen is typed by hand (minutes ago) and is
   labelled manual everywhere — no live heartbeat is claimed, nothing
   is dispatched, and approving here records your tap on this device
   only; a real runner must still enforce it. */
(function fleetBoard() {
  const host = $("fleet-app");
  if (!host || host.firstChild) return;
  const KEY = "kevoroom-fleet-registry";
  const example = [
    {id: "laptop", role: "controller", os: "windows", awake: false,
     capabilities: ["agent-thread"], projects: ["KevoRoom"],
     last_seen_minutes_ago: 5},
    {id: "linux-box", always_on: true,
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
    return input;
  }
  const note = el("p",
    "Registry (JSON, saved on this device only). Per machine: role, "
    + "always_on, capabilities (ci / linux-vm / windows-vm / ios-build / "
    + "macos-vm / agent-thread), projects it has checked out, and "
    + "last_seen_minutes_ago typed by hand — manual entry — not a live heartbeat. "
    + "Over 15 minutes old counts stale and gets zero jobs.",
    "meta");
  const registry = el("textarea");
  registry.id = "fleet-registry"; registry.rows = 12;
  registry.value = localStorage.getItem(KEY)
    || JSON.stringify(example, null, 2);
  const registryLabel = el("label", "Machine registry");
  registryLabel.htmlFor = "fleet-registry";
  const threadId = text("fleet-thread", "thread-1");
  const project = text("fleet-project", "KevoRoom");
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
  host.append(note, registryLabel, registry,
    field("Thread", threadId), field("Project", project),
    field("Kind", kind), field("Routing (prefer/normal/manual)", mode),
    field("Preferred / pinned machine", target),
    field("Access", access),
    field("Must read the controller", needsData),
    routeBtn, approveBtn, out);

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
      const machines = JSON.parse(registry.value).map((m) => {
        const copy = Object.assign({}, m);
        if (copy.last_seen_minutes_ago !== undefined) {
          const ago = Number(copy.last_seen_minutes_ago);
          if (!Number.isFinite(ago) || ago < 0) {
            throw new Error("last_seen_minutes_ago must be a number >= 0");
          }
          copy.last_seen = now - ago * 60;
          delete copy.last_seen_minutes_ago;
        }
        return copy;
      });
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
        + "\n" + r.note;
      approveBtn.textContent = d.access === "full"
        ? "Approve full access" : "Approve controller read";
      approveBtn.hidden = d.status !== "awaiting-approval";
    } catch (e) { out.textContent = "Fleet Board: " + e.message; }
  });
})();
