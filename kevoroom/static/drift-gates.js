// Drift gates panel: opinion along the process, batched needs-you
// list, gate presets, synthetic proof. House deep-green/gold,
// 48px targets. Honest scope: drift measures declared intent vs
// actual; cost units are an estimate; no external AI is called.
(function () {
  var root = document.getElementById("drift-gates-app");
  if (!root) return;
  function el(tag, text) {
    var e = document.createElement(tag);
    if (text) e.textContent = text;
    return e;
  }
  function btn(text) {
    var b = el("button", text);
    b.type = "button";
    b.style.minHeight = "48px";
    b.style.minWidth = "48px";
    b.style.background = "#0b3d2e";
    b.style.color = "#f5d67b";
    b.style.border = "1px solid #c9a227";
    b.style.borderRadius = "10px";
    b.style.padding = "10px 14px";
    b.style.margin = "4px";
    return b;
  }
  var state = el("p", "Drift gates: checking…");
  state.className = "meta"; state.setAttribute("aria-live", "polite");
  var queue = el("div");
  var out = el("pre"); out.setAttribute("aria-live", "polite");
  out.textContent = "Owner token required. Only the drifted " +
    "stage waits; safe parallel work continues. Turning gates " +
    "off needs your permission; danger still pauses.";
  var presets = ["every_stage", "drift_threshold", "danger_only",
                 "off"];
  var presetBtns = presets.map(function (p) {
    var b = btn("Preset: " + p.replace(/_/g, " "));
    b.setAttribute("aria-label", "Set drift gate preset " + p);
    b.addEventListener("click", function () {
      if (p === "off" && !confirm("Turn drift gates off? This " +
          "tap is your permission. Danger flags will still pause " +
          "for you.")) return;
      api("drift_set_preset", {preset: p}).then(function (s) {
        render(s);
        out.textContent = "Preset is now " + s.preset +
          " (threshold " + s.threshold + ").";
      }).catch(function (e) { out.textContent = e.message; });
    });
    return b;
  });
  var proofBtn = btn("Run synthetic proof");
  proofBtn.addEventListener("click", function () {
    out.textContent = "Running synthetic proof…";
    api("drift_synthetic_proof").then(function (r) {
      out.textContent = "Synthetic proof: seeded job drifted at " +
        "stage 2 (build) " + r.drift_score + "/100 (" + r.band +
        ") → gate caught it, parallel job still advanced, owner " +
        "opinion corrected course, recheck " + r.recheck_score +
        "/100. Cost estimate: rework now " +
        r.cost.rework_units_now + " units vs at end " +
        r.cost.rework_units_at_end + " (saved " +
        r.cost.units_saved_by_correcting_now + "). " + r.note;
      refresh();
    }).catch(function (e) { out.textContent = e.message; });
  });
  root.appendChild(state);
  presetBtns.forEach(function (b) { root.appendChild(b); });
  root.appendChild(proofBtn);
  root.appendChild(queue);
  root.appendChild(out);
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
    state.textContent = "Drift gates preset: " + s.preset +
      " (threshold " + s.threshold + ") · stages: " +
      s.stages.join(" → ") + " · waiting for your opinion: " +
      s.needs_you.count + ". " + s.label;
    queue.textContent = "";
    if (!s.needs_you.decisions.length) {
      queue.appendChild(el("p", "Needs-you list is empty. Safe " +
        "work continues."));
      return;
    }
    queue.appendChild(el("h3", "Needs you — one numbered list (" +
      s.needs_you.count + ")"));
    s.needs_you.decisions.forEach(function (d) {
      var box = el("div");
      box.style.border = "1px solid #c9a227";
      box.style.borderRadius = "10px";
      box.style.padding = "10px";
      box.style.margin = "6px 0";
      box.appendChild(el("p", d.n + ". " + d.question +
        " Cost estimate: correct now " +
        d.cost.rework_units_now + " units vs at end " +
        d.cost.rework_units_at_end + " (saved " +
        d.cost.units_saved_by_correcting_now + ")."));
      var opinionLabel = el("label", "Your opinion ");
      var input = el("input");
      input.type = "text"; input.id = "drift-opinion-" + d.n;
      opinionLabel.htmlFor = input.id;
      input.placeholder = "Your opinion, in your words";
      input.setAttribute("aria-label",
        "Your opinion for decision " + d.n);
      input.style.minHeight = "48px";
      input.style.width = "100%";
      opinionLabel.appendChild(input);
      box.appendChild(opinionLabel);
      ["correct_course", "update_intent", "accept_drift"]
        .forEach(function (action) {
          var b = btn(action.replace(/_/g, " "));
          b.addEventListener("click", function () {
            var args = {check_id: d.check_id, action: action,
                        opinion: input.value};
            if (action === "update_intent") {
              var items = prompt("New intended items for stage " +
                d.stage + ", comma-separated:");
              if (!items) return;
              args.new_intent = items.split(",").map(
                function (x) { return x.trim(); })
                .filter(Boolean);
            }
            api("drift_inject_opinion", args).then(function (r) {
              out.textContent = "Opinion applied: " + r.applied;
              refresh();
            }).catch(function (e) {
              out.textContent = e.message;
            });
          });
          box.appendChild(b);
        });
      queue.appendChild(box);
    });
  }
  function refresh() {
    api("drift_status").then(render).catch(function (e) {
      state.textContent = "Drift gates: " + e.message;
    });
  }
  refresh();
})();
