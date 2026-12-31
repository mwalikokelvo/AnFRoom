// Self-improvement panel: default ON in the buildup, one-tap
// pause/opt-out + resume, synthetic proof, ledger export.
// Honest scope: local loop over registered check targets; no
// external AI is called and nothing leaves the room.
(function () {
  var root = document.getElementById("self-improve-app");
  if (!root) return;
  function el(tag, text) {
    var e = document.createElement(tag);
    if (text) e.textContent = text;
    return e;
  }
  var state = el("p", "Self-improvement: checking…");
  state.className = "meta"; state.setAttribute("aria-live", "polite");
  var toggle = el("button", "Turn off — needs your permission");
  toggle.type = "button";
  var proofBtn = el("button", "Run synthetic proof");
  proofBtn.type = "button"; proofBtn.className = "secondary";
  var exportBtn = el("button", "Export ledger");
  exportBtn.type = "button"; exportBtn.className = "secondary";
  var out = el("pre"); out.setAttribute("aria-live", "polite");
  out.textContent = "Owner token required. The loop never spends, " +
    "posts/sends externally, uses secrets, merges, releases or " +
    "publishes — those actions are refused in code and ledgered.";
  root.appendChild(state); root.appendChild(toggle);
  root.appendChild(proofBtn); root.appendChild(exportBtn);
  root.appendChild(out);
  var enabled = true;
  function api(method, args) {
    var token = localStorage.getItem("kevoroom-owner-token") || "";
    if (!token) return Promise.reject(new Error(
      "Enter your owner token first."));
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
  function render(s) {
    enabled = s.enabled;
    state.textContent = "Self-improvement is " +
      (s.enabled ? "ON by default (granted in the buildup)"
                 : "PAUSED — you opted out; forward steps stop") +
      " · ledger entries: " + s.ledger_entries +
      " · targets: " + s.targets.length +
      " · cycles: " + s.cycles.length;
    toggle.textContent = s.enabled
      ? "Turn off — needs your permission"
      : "Resume self-improvement";
    if (s.pending_disable_requests &&
        s.pending_disable_requests.length) {
      state.textContent += " · " +
        s.pending_disable_requests.length +
        " agent request(s) to turn off waiting for your " +
        "permission (not applied)";
    }
  }
  function refresh() {
    api("self_improve_status").then(render).catch(function (e) {
      state.textContent = "Self-improvement: " + e.message;
    });
  }
  toggle.addEventListener("click", function () {
    if (enabled && !confirm("Turn off self-improvement? " +
        "The loop cannot turn itself off — this tap is your " +
        "permission. You can resume it here anytime.")) return;
    api("self_improve_set_enabled", {enabled: !enabled})
      .then(function (s) {
        render(s);
        out.textContent = s.enabled
          ? "Resumed. The loop may observe/propose/review/prove/apply locally again."
          : "Turned off with your permission. Observe/propose/review/fix/prove/apply now refuse; rollback, status and ledger still work.";
      }).catch(function (e) { out.textContent = e.message; });
  });
  proofBtn.addEventListener("click", function () {
    out.textContent = "Running synthetic proof…";
    api("self_improve_synthetic_proof").then(function (r) {
      out.textContent = "Synthetic proof: seeded " + r.target +
        "=" + r.seeded_value + " (" + r.rule + ") → detected, " +
        "proposed, hostile review named weakest, fixed, fresh " +
        "review approved, proof passed, applied; rollback " +
        "restored " + r.rollback_restored + "; second cycle " +
        "applied final value " + r.final_value + ". " + r.note;
      refresh();
    }).catch(function (e) { out.textContent = e.message; });
  });
  exportBtn.addEventListener("click", function () {
    api("self_improve_export").then(function (r) {
      out.textContent = r.markdown;
    }).catch(function (e) { out.textContent = e.message; });
  });
  refresh();
})();
