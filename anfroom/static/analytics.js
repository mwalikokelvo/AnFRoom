"use strict";
// Local analytics panel. Loading this panel records NOTHING: it only
// reads the consent state from this room's own server. Events are
// recorded only by explicit capture calls after opt-in, and only
// ever to this device. No third party is contacted by this file.
window.loadAnalytics = async () => {
  const s = await api("la_consent_state").catch(() => null);
  if (!s) return;
  $("la-state").textContent = "Consent: " + s.label + ". " + s.network + ".";
  const snap = await api("la_snapshot").catch(() => null);
  if (snap) {
    $("la-counts").textContent = snap.consent
      ? "Your local rows: " + snap.events + " events, " + snap.errors +
        " errors, " + snap.surveys + " survey answers."
      : "Your local rows: none (consent off).";
  }
};
$("la-opt-in").addEventListener("click", async () => {
  try {
    await api("la_consent_set", {granted: true});
    setStatus("Local analytics ON. Events stay on this device.");
    await loadAnalytics();
  } catch (e) { setStatus(e.message); }
});
$("la-revoke").addEventListener("click", async () => {
  try {
    const out = await api("la_consent_set", {granted: false});
    const d = out.deleted_on_revoke || {};
    setStatus("Consent revoked. Deleted " + (d.events || 0) + " events, " +
      (d.errors || 0) + " errors, " + (d.surveys || 0) + " survey answers.");
    await loadAnalytics();
  } catch (e) { setStatus(e.message); }
});
$("la-funnel-run").addEventListener("click", async () => {
  try {
    const steps = $("la-funnel-steps").value.split(",")
      .map((s) => s.trim()).filter(Boolean);
    const out = await api("la_funnel", {steps});
    $("la-funnel-out").textContent = out.consent
      ? out.steps.map((s) => s.step + ": " + s.subjects +
          " (" + s.from_first_pct + "% of first)").join(" -> ")
      : out.label;
  } catch (e) { setStatus(e.message); }
});
$("la-flag-run").addEventListener("click", async () => {
  try {
    const out = await api("la_flag_evaluate",
      {key: $("la-flag-key").value.trim()});
    $("la-flag-out").textContent = out.key + ": " +
      (out.enabled ? "ON" : "OFF") +
      (out.variant ? " (" + out.variant + ")" : "") +
      " - evaluated locally, nothing stored or sent.";
  } catch (e) { setStatus(e.message); }
});
$("la-export").addEventListener("click", async () => {
  try {
    const out = await api("la_export");
    $("la-export-out").textContent = JSON.stringify(out);
  } catch (e) { setStatus(e.message); }
});
$("la-delete").addEventListener("click", async () => {
  try {
    const out = await api("la_delete");
    setStatus("Deleted your local rows: " + JSON.stringify(out.deleted));
    await loadAnalytics();
  } catch (e) { setStatus(e.message); }
});
