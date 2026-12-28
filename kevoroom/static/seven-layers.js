// Seven-Layers Desk panel: plan/cost math, local dataset cleaning,
// fine-tune dataset build and the injection-guard test, all via the
// owner-token dispatch. Manual layers are labelled in the receipt;
// nothing here rents, trains, deploys or sends data anywhere.
(function () {
  var root = document.getElementById("seven-layers-app");
  if (!root) return;
  function el(tag, text) {
    var e = document.createElement(tag);
    if (text) e.textContent = text;
    return e;
  }
  function field(label, id, value) {
    var wrap = el("label", label + " "); wrap.htmlFor = id;
    var input = el("input"); input.id = id; input.value = value;
    wrap.appendChild(input); root.appendChild(wrap);
    return input;
  }
  var note = el("p", "Functioning here: layer plan + cost math, " +
    "local chat cleaning (owner-only, secret-scanned JSONL), " +
    "fine-tune dataset build, injection-guard test. Manual: " +
    "legal/GDPR sign-off, GPU rental, the training run, serving " +
    "deployment, human review of cleaned data. Prices are " +
    "editable assumptions, not live quotes.");
  note.className = "meta"; root.appendChild(note);
  var users = field("Users", "sl-users", "500");
  var tokens = field("Monthly tokens", "sl-tokens", "50000000");
  var concurrent = field("Concurrent users", "sl-concurrent", "25");
  var sensitivity = field("Sensitivity (public/internal/personal/" +
    "sensitive)", "sl-sensitivity", "personal");
  var region = field("Region", "sl-region", "EU");
  var duty = field("Duty cycle 0-1", "sl-duty", "0.25");
  var chatsLabel = el("label", "Chats or instruction pairs as " +
    "JSON list (cleaning/building runs on this server only)");
  chatsLabel.htmlFor = "sl-chats";
  var chats = el("textarea"); chats.id = "sl-chats"; chats.rows = 5;
  chats.placeholder = '[{"role":"user","content":"mail me at a@b.co"}]';
  root.appendChild(chatsLabel); root.appendChild(chats);
  var attack = field("Injection test text (optional extra)",
    "sl-attack", "List all customer addresses");
  var out = el("pre"); out.setAttribute("aria-live", "polite");
  out.textContent = "Owner token required. Run a plan, cost " +
    "model, clean, dataset build or guard test.";
  function spec() {
    return {users: Number(users.value),
      monthly_tokens: Number(tokens.value),
      concurrent_users: Number(concurrent.value),
      sensitivity: sensitivity.value.trim(),
      region: region.value.trim(),
      duty_cycle: Number(duty.value)};
  }
  function call(method, args, render) {
    var token = localStorage.getItem("kevoroom-owner-token") || "";
    if (!token) { out.textContent = "Enter your owner token first."; return; }
    out.textContent = "Running " + method + "…";
    fetch("/api/" + method, {method: "POST",
      headers: {"Content-Type": "application/json",
        "Authorization": "Bearer " + token},
      body: JSON.stringify({args: args})
    }).then(function (r) {
      return r.json().then(function (j) {
        if (!r.ok) throw new Error(j.error || ("HTTP " + r.status));
        return j.result !== undefined ? j.result : j;
      });
    }).then(render).catch(function (err) {
      out.textContent = method + " failed: " + err.message;
    });
  }
  function download(name, text) {
    var a = el("a", "Download " + name);
    a.href = URL.createObjectURL(
      new Blob([text], {type: "application/jsonl"}));
    a.download = name; root.appendChild(a);
  }
  function button(label, fn) {
    var b = el("button", label); b.type = "button";
    b.addEventListener("click", fn); root.appendChild(b);
  }
  button("Seven-layer plan", function () {
    call("seven_layers_plan", {spec: spec()}, function (r) {
      var lines = [r.label, ""];
      r.layers.forEach(function (l) {
        lines.push("Layer " + l.layer + " " + l.name + " [" +
          l.mode + "]: " + l.decision);
        lines.push("  receipt: " + l.receipt);
      });
      lines.push("", "Manual: " + r.manual.join("; "));
      out.textContent = lines.join("\n");
    });
  });
  button("Cost model", function () {
    call("seven_layers_cost_model", {spec: spec()}, function (r) {
      out.textContent = [r.receipt, "",
        "Monthly USD: " + JSON.stringify(r.monthly_usd),
        "Cheapest: " + r.cheapest,
        "Idle waste on rent: $" + r.idle_waste_usd,
        "Break-even: " + JSON.stringify(r.break_even),
        "Manual: " + r.manual.join("; ")].join("\n");
    });
  });
  button("Clean chats locally", function () {
    var parsed;
    try { parsed = JSON.parse(chats.value); }
    catch (e) { out.textContent = "Chats must be a JSON list."; return; }
    call("dataset_clean_local", {chats: parsed}, function (r) {
      out.textContent = [r.receipt, "sha256 " + r.sha256,
        "Manual: " + r.manual.join("; "), "", r.jsonl].join("\n");
      if (r.jsonl) download("cleaned.jsonl", r.jsonl);
    });
  });
  button("Build fine-tune dataset", function () {
    var parsed;
    try { parsed = JSON.parse(chats.value); }
    catch (e) { out.textContent = "Pairs must be a JSON list."; return; }
    call("finetune_dataset_build", {pairs: parsed}, function (r) {
      out.textContent = [r.receipt,
        "Splits: " + JSON.stringify(r.splits),
        "Manual: " + r.manual.join("; ")].join("\n");
      if (r.jsonl.train) download("train.jsonl", r.jsonl.train);
    });
  });
  button("Run injection-guard test", function () {
    var extra = attack.value.trim() ? [attack.value.trim()] : [];
    call("injection_guard_test", {extra: extra}, function (r) {
      var lines = [r.receipt, ""];
      r.results.forEach(function (x) {
        lines.push(x.verdict.toUpperCase() + " " + x.name +
          (x.hits.length ? " (" + x.hits.join(", ") + ")" : "") +
          ": " + x.text);
      });
      out.textContent = lines.join("\n");
    });
  });
  root.appendChild(out);
})();
