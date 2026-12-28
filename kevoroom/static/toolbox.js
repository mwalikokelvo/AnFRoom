// Toolbox: functioning tools run via /api/toolbox_run; catalogue labels
// manual / not-built tools honestly instead of presenting them as features.
(function () {
  var root = document.getElementById("toolbox-app");
  if (!root) return;
  function el(tag, text) {
    var e = document.createElement(tag);
    if (text) e.textContent = text;
    return e;
  }
  var search = el("input"); search.type = "search";
  search.placeholder = "Search 92 tools…"; search.setAttribute("aria-label", "Search tools");
  var select = el("select"); select.setAttribute("aria-label", "Functioning tool");
  var input = el("textarea"); input.rows = 4;
  input.placeholder = "Input (text, colour #336699, expression, subtitle…)";
  input.setAttribute("aria-label", "Tool input");
  var extra = el("input"); extra.type = "text";
  extra.placeholder = 'Extra options as JSON, e.g. {"fg":"#000","bg":"#fff"}';
  extra.setAttribute("aria-label", "Extra options JSON");
  var runBtn = el("button", "Run tool"); runBtn.type = "button";
  var copyBtn = el("button", "Copy result"); copyBtn.type = "button";
  copyBtn.className = "secondary";
  var out = el("pre"); out.setAttribute("aria-live", "polite");
  out.textContent = "Sign in, pick a functioning tool, run it — result appears here.";
  var list = el("ul"); list.className = "meta";
  var tools = [];
  function renderList() {
    var q = search.value.toLowerCase();
    list.textContent = "";
    tools.filter(function (t) {
      return !q || (t.name + " " + t.category + " " + t.status).toLowerCase().indexOf(q) >= 0;
    }).forEach(function (t) {
      list.appendChild(el("li",
        t.name + " (" + t.category + ") — " + t.status + ": " + t.note));
    });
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
  function load() {
    api("toolbox_catalog", {}).then(function (cat) {
      tools = cat.tools;
      select.textContent = "";
      tools.filter(function (t) { return t.status === "functioning"; })
        .forEach(function (t) {
          var o = el("option", t.name + " — " + t.category);
          o.value = t.slug; select.appendChild(o);
        });
      out.textContent = cat.total + " tools catalogued: " +
        cat.counts.functioning + " functioning, " + cat.counts.manual +
        " manual/planner only, " + cat.counts.not_built +
        " not built (labelled, not features).";
      renderList();
    }).catch(function (e) { out.textContent = e.message; });
  }
  runBtn.addEventListener("click", function () {
    var args = {input: input.value};
    if (extra.value.trim()) {
      try { Object.assign(args, JSON.parse(extra.value)); }
      catch (e) { out.textContent = "Extra options must be valid JSON."; return; }
    }
    api("toolbox_run", {tool: select.value, args: args})
      .then(function (r) { out.textContent = JSON.stringify(r, null, 2); })
      .catch(function (e) { out.textContent = "Error: " + e.message; });
  });
  copyBtn.addEventListener("click", function () {
    if (navigator.clipboard) navigator.clipboard.writeText(out.textContent);
  });
  search.addEventListener("input", renderList);
  [search, select, input, extra, runBtn, copyBtn, out, list]
    .forEach(function (e) { root.appendChild(e); });
  load();
  document.addEventListener("kevoroom-signed-in", load);
  document.addEventListener("kevoroom-signed-out", function () {
    tools = []; select.textContent = ""; list.textContent = "";
    out.textContent = "Sign in, pick a functioning tool, run it — result appears here.";
  });
})();
