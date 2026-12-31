// Stack Desk panel: good/better/best picks filtered by house rules,
// cost calculator, ours-map + Cloudflare consolidation plan. Figures
// checked 2026-12-28 travel with receipts. Manual: signups, domains,
// payments, deploys are user taps — the desk creates no accounts.
(function () {
  var root = document.getElementById("stack-desk-app");
  if (!root) return;
  function el(tag, text) {
    var e = document.createElement(tag);
    if (text) e.textContent = text;
    return e;
  }
  var note = el("p", "Functioning here: 24 picks (8 categories) " +
    "filtered by no-spend / tracker-free / local-first / no-card / " +
    "no-pause, egress-MAU-email-event-fee cost math, ours-map and " +
    "consolidation plan. Manual, labelled: signups, domain " +
    "purchase, payment accounts, deploys — your taps only.");
  note.className = "meta"; root.appendChild(note);
  function field(label, id, value) {
    var wrap = el("label", label + " "); wrap.htmlFor = id;
    var input = el("input"); input.id = id; input.value = value;
    input.type = "number"; input.min = "0";
    wrap.appendChild(input); root.appendChild(wrap);
    return input;
  }
  function check(label, id, on) {
    var wrap = el("label", label + " "); wrap.htmlFor = id;
    var input = el("input"); input.id = id; input.type = "checkbox";
    input.checked = on; wrap.appendChild(input);
    root.appendChild(wrap); return input;
  }
  var noSpend = check("No-spend", "sd-nospend", true);
  var trackerFree = check("Tracker-free", "sd-tracker", true);
  var localFirst = check("Local-first", "sd-local", false);
  var noCard = check("No card", "sd-nocard", false);
  var noPause = check("No pause", "sd-nopause", true);
  var stored = field("Stored GB", "sd-stored", "50");
  var egress = field("Egress GB/mo", "sd-egress", "500");
  var mau = field("Monthly users", "sd-mau", "1000");
  var emails = field("Emails/mo", "sd-emails", "3000");
  var emailsDay = field("Peak emails/day", "sd-emails-day", "100");
  var events = field("Events/mo", "sd-events", "100000");
  var price = field("Sale price $", "sd-price", "5");
  var sales = field("Sales/mo", "sd-sales", "20");
  var reads = field("Read ops (millions/mo)", "sd-reads", "10");
  var writes = field("Write ops (millions/mo)", "sd-writes", "1");
  var intl = check("International sales", "sd-intl", false);
  var out = el("pre"); out.setAttribute("aria-live", "polite");
  out.textContent = "Owner token required. Run picker, cost, " +
    "catalogue or consolidation plan.";
  function call(method, args) {
    var token = localStorage.getItem("kevoroom-owner-token") || "";
    if (!token) { out.textContent = "Enter your owner token first."; return; }
    out.textContent = "Running " + method + "…";
    fetch("/api/" + method, {method: "POST",
      headers: {"Content-Type": "application/json",
        "Authorization": "Bearer " + token},
      body: JSON.stringify({args: args})
    }).then(function (r) { return r.json(); }).then(function (j) {
      out.textContent = JSON.stringify(j.result || j, null, 2);
    }).catch(function (e) { out.textContent = "Failed: " + e; });
  }
  function btn(label, fn) {
    var b = el("button", label); b.type = "button";
    b.addEventListener("click", fn); root.appendChild(b);
  }
  btn("Pick by house rules", function () {
    call("stack_pick", {spec: {no_spend: noSpend.checked,
      tracker_free: trackerFree.checked,
      local_first: localFirst.checked, no_card: noCard.checked,
      no_pause: noPause.checked}});
  });
  btn("Cost calculator", function () {
    call("stack_cost", {spec: {stored_gb: Number(stored.value),
      egress_gb_month: Number(egress.value), mau: Number(mau.value),
      emails_month: Number(emails.value),
      emails_day_peak: Number(emailsDay.value),
      events_month: Number(events.value),
      sale_price: Number(price.value),
      sales_month: Number(sales.value),
      read_ops_millions: Number(reads.value),
      write_ops_millions: Number(writes.value),
      international: intl.checked}});
  });
  btn("Catalogue (24 picks)", function () { call("stack_catalog", {}); });
  btn("Ours + consolidation plan", function () { call("stack_plan", {}); });
  root.appendChild(out);
})();
