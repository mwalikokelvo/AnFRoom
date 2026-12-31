// Free Shelf panel: external free resources beside the own-app shelf.
// Search/filter run on the catalogue from the server; each card opens
// the official site. This shelf downloads nothing itself — no fake
// in-app download for other people's tools.
(function () {
  var root = document.getElementById("free-shelf-app");
  if (!root) return;
  function el(tag, text) {
    var e = document.createElement(tag);
    if (text) e.textContent = text;
    return e;
  }
  function token() {
    return localStorage.getItem("kevoroom-owner-token") || "";
  }
  function api(method, args) {
    return fetch("/api/" + method, {
      method: "POST",
      headers: {"Content-Type": "application/json",
                "Authorization": "Bearer " + token()},
      body: JSON.stringify({args: args || {}})
    }).then(function (r) {
      return r.json().then(function (j) {
        if (!r.ok) throw new Error(j.error || ("HTTP " + r.status));
        return j.result !== undefined ? j.result : j;
      });
    });
  }

  var note = el("p", "Free resources for development, tools, privacy " +
    "and learning — official sites only, honestly labelled. This " +
    "shelf downloads nothing itself: open the official site for any " +
    "download, account or terms. “Verify on site” means the licence " +
    "and cost were not evident and must be checked there.");
  note.className = "meta";
  root.appendChild(note);

  var searchLabel = el("label", "Search the Free Shelf");
  searchLabel.htmlFor = "free-shelf-search";
  var search = el("input");
  search.type = "search"; search.id = "free-shelf-search";
  search.placeholder = "e.g. wireguard, dashboard, API";
  root.appendChild(searchLabel); root.appendChild(search);

  var catLabel = el("label", "Category");
  catLabel.htmlFor = "free-shelf-category";
  var cat = el("select"); cat.id = "free-shelf-category";
  [["", "All categories"], ["dev", "Dev"], ["tools", "Tools"],
   ["privacy", "Privacy"], ["learning", "Learning"]].forEach(function (o) {
    var opt = el("option", o[1]); opt.value = o[0]; cat.appendChild(opt);
  });
  root.appendChild(catLabel); root.appendChild(cat);

  var status = el("p", "Loading Free Shelf…");
  status.className = "meta";
  status.setAttribute("aria-live", "polite");
  root.appendChild(status);
  var out = el("div");
  root.appendChild(out);

  var entries = [];
  function accountText(v) {
    if (v === true) return "account needed";
    if (v === false) return "no account needed";
    return "account: check on site";
  }
  function render() {
    var q = search.value.trim().toLowerCase();
    var c = cat.value;
    out.textContent = "";
    var shown = 0;
    entries.forEach(function (e) {
      if (c && e.category !== c) return;
      if (q && (e.name + " " + e.blurb + " " + e.category)
          .toLowerCase().indexOf(q) === -1) return;
      shown += 1;
      var card = el("article");
      card.appendChild(el("h3", e.name));
      card.appendChild(el("p", e.blurb));
      var meta = el("p", e.category + " · licence: " + e.licence +
        " · cost: " + e.cost + " · " + accountText(e.account_needed) +
        " · checked " + e.checked);
      meta.className = "meta"; card.appendChild(meta);
      var link = el("a", "Open official site");
      link.href = e.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      card.appendChild(link);
      out.appendChild(card);
    });
    status.textContent = shown + " of " + entries.length +
      " resources shown.";
  }
  search.addEventListener("input", render);
  cat.addEventListener("change", render);

  if (!token()) {
    status.textContent = "Enter your owner token first — the Free " +
      "Shelf catalogue comes through this room's server.";
    return;
  }
  api("free_shelf_catalog", {}).then(function (r) {
    entries = r.entries || [];
    render();
  }).catch(function (e) {
    status.textContent = "Free Shelf failed to load: " + e.message +
      " — nothing claimed.";
  });
})();
