// Security scan desk panel: runs the owner-only static scan via
// /api/security_scan and renders the receipt. Static only — the
// label says so; this is not a penetration test.
(function () {
  var root = document.getElementById("security-desk-app");
  if (!root) return;
  function el(tag, text) {
    var e = document.createElement(tag);
    if (text) e.textContent = text;
    return e;
  }
  var note = el("p", "Static scan only — not a penetration test. " +
    "Files are read, nothing is executed, no network is touched. " +
    "A clean receipt is not proof of safety.");
  note.className = "meta";
  var pathLabel = el("label", "Local repo path to scan");
  pathLabel.htmlFor = "security-path";
  var path = el("input"); path.type = "text"; path.id = "security-path";
  path.placeholder = "Local repo path to scan";
  var runBtn = el("button", "Run static scan"); runBtn.type = "button";
  var out = el("pre"); out.setAttribute("aria-live", "polite");
  out.textContent = "Enter a local repo path, then run the scan. " +
    "Owner token required; findings never echo secret values.";
  root.appendChild(note); root.appendChild(pathLabel);
  root.appendChild(path);
  root.appendChild(runBtn); root.appendChild(out);
  runBtn.addEventListener("click", function () {
    var token = localStorage.getItem("kevoroom-owner-token") || "";
    if (!token) { out.textContent = "Enter your owner token first."; return; }
    if (!path.value.trim()) { out.textContent = "Path required."; return; }
    out.textContent = "Scanning…";
    fetch("/api/security_scan", {
      method: "POST",
      headers: {"Content-Type": "application/json",
                "Authorization": "Bearer " + token},
      body: JSON.stringify({args: {path: path.value.trim()}})
    }).then(function (r) {
      return r.json().then(function (j) {
        if (!r.ok) throw new Error(j.error || ("HTTP " + r.status));
        return j.result !== undefined ? j.result : j;
      });
    }).then(function (receipt) {
      var c = receipt.counts;
      var lines = [receipt.label, "",
        "Verdict: " + receipt.verdict,
        "Files scanned: " + c.files_scanned +
          " (skipped " + c.files_skipped + ")",
        "Dependencies: " + c.dependencies +
          " (" + c.unpinned + " unpinned)",
        "Findings: " + c.findings.high + " high, " +
          c.findings.medium + " medium, " + c.findings.low + " low", ""];
      receipt.findings.forEach(function (f) {
        lines.push("[" + f.severity.toUpperCase() + "] " + f.kind +
          " " + f.path + (f.line ? ":" + f.line : "") +
          " — " + f.detail);
      });
      if (!receipt.findings.length) {
        lines.push("No findings in the static checks above.");
      }
      lines.push("", "Not checked: " + receipt.not_checked.join("; "));
      out.textContent = lines.join("\n");
    }).catch(function (err) {
      out.textContent = "Scan failed: " + err.message;
    });
  });
})();
