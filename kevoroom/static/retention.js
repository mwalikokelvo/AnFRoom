"use strict";
// Retention preview handler, lazy on first Work open (shell budget;
// the section markup stays in index.html for rail grouping). Dry-run
// only; generation fencing preserved verbatim from app.js.
$("retention-run").addEventListener("click", async () => {
  const gen = generation;
  const out = $("retention-out"); out.textContent = "";
  try {
    const days = Number($("retention-days").value) || 90;
    const r = await api("retention_preview", {keep_days: days});
    if (gen !== generation) return;
    out.append(el("p", "Dry run \u2014 deletes nothing. Eligible: " +
      r.totals.eligible + " \u00b7 protected: " + r.totals.protected +
      " \u00b7 in notice window (sample): " + r.totals.in_notice_window +
      " \u00b7 overdue (sample): " + r.totals.overdue, "meta"));
    Object.entries(r.domains).forEach(([name, d]) => {
      out.append(el("p", name + ": " + d.eligible + " eligible, " +
        d.protected + " protected" +
        (d.sample_truncated ? " (sample bounded)" : ""), "meta"));
    });
  } catch (e) { if (gen === generation) setStatus(e.message); }
});
