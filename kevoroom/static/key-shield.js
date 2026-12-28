// Key Shield panel: register a secret once (owner only); after
// that only the {{secret:name}} placeholder is ever shown. The
// secret input is password-type and cleared after every submit,
// success or failure. Demo is client-side only with a fake key:
// it never calls the register tool and nothing is sent anywhere.
(function () {
  var root = document.getElementById("key-shield-app");
  if (!root) return;
  function el(tag, text) {
    var e = document.createElement(tag);
    if (text) e.textContent = text;
    return e;
  }
  function field(labelText, id, type, placeholder) {
    var label = el("label", labelText);
    label.htmlFor = id;
    var input = el("input");
    input.type = type; input.id = id;
    input.placeholder = placeholder || labelText;
    input.autocomplete = "off";
    root.appendChild(label); root.appendChild(input);
    return input;
  }
  var note = el("p",
    "Memory-only on this machine: secrets are never written to " +
    "the database, disk or logs, clear on restart, and expire on " +
    "their TTL (default 15 minutes). Not a vault against local " +
    "malware. OS keychain self-delete is the desktop side, not " +
    "this room. Agents only ever hold {{secret:name}}.");
  note.className = "meta";
  root.appendChild(note);

  var name = field("Shield name", "ks-name", "text", "e.g. demo_api");
  var host = field("Approved host[:port]", "ks-host", "text",
                   "e.g. api.example.com");
  var header = field("Approved header", "ks-header", "text",
                     "Authorization");
  header.value = "Authorization";
  var ttl = field("TTL seconds (10-3600)", "ks-ttl", "number", "900");
  ttl.value = "900"; ttl.min = "10"; ttl.max = "3600";
  var agents = field("Granted agents (comma ids/names, optional)",
                     "ks-agents", "text",
                     "agents granted send-only access to this shield");
  var maxUses = field("Max uses (optional)", "ks-max-uses",
                      "number", "e.g. 20");
  var scheme = field("Scheme", "ks-scheme", "text", "https");
  scheme.value = "https";
  var secret = field("Secret (never shown again)", "ks-secret",
                     "password", "paste once, then it is shielded");
  secret.autocomplete = "off";
  var registerBtn = el("button", "Register shield");
  registerBtn.type = "button";
  var demoBtn = el("button", "DEMO: fake key transfer");
  demoBtn.type = "button"; demoBtn.className = "secondary";
  var refreshBtn = el("button", "Refresh shields + audit");
  refreshBtn.type = "button"; refreshBtn.className = "secondary";
  var demoOut = el("p", ""); demoOut.setAttribute("aria-live", "polite");
  demoOut.className = "meta";
  var out = el("pre"); out.setAttribute("aria-live", "polite");
  out.textContent = "Owner token required. Register a shield, " +
    "then hand agents only its {{secret:name}} placeholder.";
  var listBox = el("div");
  root.appendChild(registerBtn); root.appendChild(demoBtn);
  root.appendChild(refreshBtn); root.appendChild(demoOut);
  root.appendChild(listBox); root.appendChild(out);

  var serverOffset = 0; // server_now - client_now, for countdowns
  var shields = [];
  var timer = null;

  function call(tool, args) {
    var token = localStorage.getItem("kevoroom-owner-token") || "";
    if (!token) return Promise.reject(
      new Error("Enter your owner token first."));
    return fetch("/api/" + tool, {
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

  function renderList() {
    listBox.textContent = "";
    if (!shields.length) {
      listBox.appendChild(el("p", "No active shields."));
      return;
    }
    var now = Date.now() / 1000 + serverOffset;
    shields.forEach(function (s) {
      var left = Math.max(0, Math.round(s.expires_at - now));
      var row = el("p",
        s.placeholder + " -> " + (s.scheme || "https") + "://" + s.host +
        (s.port ? ":" + s.port : "") + " via " + s.header +
        " · " + left + "s left · " + s.uses + " use(s)");
      var forget = el("button", "Forget now");
      forget.type = "button"; forget.className = "secondary";
      forget.addEventListener("click", function () {
        call("key_shield_forget", {name: s.name}).then(function (r) {
          out.textContent = "Forgot " + r.forgotten +
            ". Receipt: " + JSON.stringify(r.receipt);
          refresh();
        }).catch(function (e) {
          out.textContent = "Forget failed: " + e.message;
        });
      });
      row.appendChild(forget);
      listBox.appendChild(row);
    });
  }

  function refresh() {
    return Promise.all([call("key_shield_list"),
                        call("key_shield_audit")])
      .then(function (pair) {
        shields = pair[0].shields;
        serverOffset = pair[0].server_now - Date.now() / 1000;
        renderList();
        var lines = ["Audit (never contains secret values):"];
        pair[1].audit.slice(-30).forEach(function (a) {
          lines.push(a.event + " " + a.name + " " + a.host +
                     " " + a.detail);
        });
        pair[1].receipts.slice(-10).forEach(function (r) {
          lines.push("receipt " + r.reason + " " + r.name +
                     " uses=" + r.uses);
        });
        out.textContent = lines.join("\n");
        if (timer) clearInterval(timer);
        timer = setInterval(function () {
          renderList(); // local tick; server stays the truth
          var now = Date.now() / 1000 + serverOffset;
          if (shields.some(function (s) {
                return s.expires_at <= now; })) {
            clearInterval(timer); refresh();
          }
        }, 1000);
      }).catch(function (e) {
        out.textContent = "Key Shield: " + e.message;
      });
  }

  registerBtn.addEventListener("click", function () {
    var payload = {name: name.value.trim(), host: host.value.trim(),
                   header: header.value.trim(),
                   secret: secret.value,
                   ttl_seconds: Number(ttl.value) || 900,
                   agents: agents.value.trim() || null,
                   max_uses: Number(maxUses.value) || null,
                   scheme: scheme.value.trim() || "https"};
    secret.value = ""; // cleared before the request even resolves
    var pending = call("key_shield_register", payload);
    delete payload.secret; // body already stringified in call()
    pending.then(function (r) {
      out.textContent = "Shielded. Hand agents only " +
        r.placeholder + " (approved: " + r.host + " via " +
        r.header + ", expires in " + r.seconds_left + "s).";
      refresh();
    }).catch(function (e) {
      out.textContent = "Register refused: " + e.message;
    });
  });
  refreshBtn.addEventListener("click", refresh);

  // DEMO: fake key only. Scramble animation resolves to the demo
  // placeholder. No fetch, no registration, nothing real moves.
  demoBtn.addEventListener("click", function () {
    var target = "{{secret:demo}}";
    var chars = "ABCDEFGHJKLMNPQRSTUVWXYZ" +
                "abcdefghijkmnpqrstuvwxyz23456789";
    var frame = 0, frames = 18;
    demoOut.textContent = "DEMO — fake key, nothing registered, " +
      "nothing sent: ";
    var iv = setInterval(function () {
      frame += 1;
      var keep = Math.floor(target.length * frame / frames);
      var text = target.slice(0, keep);
      for (var i = keep; i < target.length; i++) {
        text += chars[Math.floor(Math.random() * chars.length)];
      }
      demoOut.textContent = "DEMO — fake key, nothing registered, " +
        "nothing sent: " + text;
      if (frame >= frames) {
        clearInterval(iv);
        demoOut.textContent = "DEMO — fake key, nothing " +
          "registered, nothing sent: " + target +
          " (the placeholder is all an agent ever holds)";
      }
    }, 60);
  });
})();
