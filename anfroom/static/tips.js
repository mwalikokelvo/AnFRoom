"use strict";
window.loadTips = async () => {
  const s = await api("tip_snapshot").catch(() => null);
  if (!s) return;
  const totals = Object.entries(s.totals_cents)
    .map(([c, v]) => c + " " + (v / 100).toFixed(2)).join(" · ");
  $("tip-counts").textContent =
    s.tips.length + " tip record(s)" + (totals ? " · " + totals : "") +
    " · " + s.entitlements.free_count + " features free · " +
    s.entitlements.locked_count + " locked";
  $("tip-features").textContent = s.entitlements.features
    .map(f => f.label + ": FREE").join(" · ");
  $("tip-thanks").textContent = s.thanks.length
    ? "Thanks (opt-in): " + s.thanks.map(t => t.supporter).join(", ")
    : "Thanks list is empty (opt-in only).";
};
$("tip-add").addEventListener("click", async () => {
  try {
    const dollars = Number($("tip-amount").value);
    if (!Number.isFinite(dollars) || dollars <= 0)
      throw new Error("amount must be a positive dollar amount");
    const out = await api("tip_add", {
      amount_cents: Math.round(dollars * 100),
      supporter: $("tip-supporter").value,
      source: "manual",
      thanks_opt_in: $("tip-optin").checked,
    });
    setStatus(out.deduped ? "Already recorded; not double-counted."
                          : "Tip recorded. It unlocks nothing.");
    await loadTips();
  } catch (e) { setStatus(e.message); }
});
$("tip-import").addEventListener("click", async () => {
  try {
    const out = await api("tip_import_csv", {csv: $("tip-csv").value});
    setStatus("Imported " + out.added + ", deduped " + out.deduped +
              ". Tips unlock nothing.");
    await loadTips();
  } catch (e) { setStatus(e.message); }
});
$("tip-export").addEventListener("click", async () => {
  try {
    const out = await api("tip_export_csv");
    $("tip-csv").value = out.csv;
    setStatus("Exported " + out.rows + " row(s) into the box above.");
  } catch (e) { setStatus(e.message); }
});
