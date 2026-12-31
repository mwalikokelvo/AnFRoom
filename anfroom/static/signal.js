"use strict";
// Lazy: loaded on first Prepare tap (SPEED.md accounting).
let signalRequest = 0;
let signalSession = null;
// Owner-only local signal: fixed fields.
function clearSignalReceipt() {
  signalRequest++;
  signalSession = null;
  $("signal-preview")?.replaceChildren();
  $("signal-status")?.replaceChildren();
  const save = $("signal-save");
  if (save) save.disabled = true;
}
function signalJson(raw) {
  const unknown = "UNVERIFIED";
  const pending = ["uptime_seconds", "soak", "drops", "reconnects", "live_partner",
    "queue_round_trip", "core_journey", "crash", "log_tail"];
  const scope = "owner_authenticated_database_probe";
  if (raw?.schema !== 1 || (raw.app !== "anfroom" && raw.app !== "kevoroom") ||
      raw.platform_scope !== "room_host" || raw.self_test_scope !== scope ||
      !["PASS", "FAIL"].includes(raw.self_test) ||
      !["windows", "linux", "macos", "android", unknown].includes(raw.platform) ||
      (raw.version !== unknown && (typeof raw.version !== "string" || !/^\d{1,6}\.\d{1,6}\.\d{1,6}(?![\s\S])/.test(raw.version))) ||
      pending.some(k => raw[k] !== unknown)) throw new Error("Invalid proof");
  const out = {schema: 1, app: "anfroom", version: raw.version, platform: raw.platform,
    platform_scope: "room_host", self_test: raw.self_test, self_test_scope: scope};
  for (const k of pending) out[k] = unknown;
  return JSON.stringify(out, null, 2);
}
async function runSignalReceipt(download = false) {
  if (!download) clearSignalReceipt();
  const gen = generation, request = ++signalRequest;
  const latest = () => gen === generation && request === signalRequest;
  const preview = $("signal-preview"), note = $("signal-status"), save = $("signal-save");
  let token;
  const current = () => {
    if (!latest()) return false;
    try { if (token === localStorage.getItem(tokenKey)) return true; } catch {}
    clearSignalReceipt(); return false;
  };
  try {
    token = localStorage.getItem(tokenKey);
    if (!token || (download && (!signalSession?.() || !preview.textContent))) throw Error();
    const previous = preview.textContent;
    save.disabled = true;
    note.textContent = "Checking host…";
    const json = signalJson(await api("signal_receipt", {}));
    if (!current()) return;
    preview.textContent = json;
    signalSession = () => gen === generation && token === localStorage.getItem(tokenKey);
    save.disabled = false;
    if (!download || previous !== json) {
      note.textContent = "Review before saving.";
      return;
    }
    const url = URL.createObjectURL(new Blob([json], {type: "application/json"}));
    try {
      if (!current()) return;
      const a = document.createElement("a");
      a.href = url; a.download = "anfroom-signal-proof.json";
      document.body.append(a);
      try { if (current()) a.click(); } finally { a.remove(); }
      if (current()) note.textContent = "Download requested.";
    } finally { setTimeout(() => URL.revokeObjectURL(url), 1000); }
  } catch (e) {
    if (!current()) return;
    clearSignalReceipt();
    note.textContent = "Proof unavailable. Sign in and retry.";
  }
}
$("signal-prepare")?.addEventListener("click", () => runSignalReceipt());
$("signal-save")?.addEventListener("click", () => runSignalReceipt(true));
window.addEventListener("storage", e => { if (e.key === tokenKey || e.key === null) clearSignalReceipt(); });
window.addEventListener("pagehide", clearSignalReceipt);


globalThis.clearSignalReceipt = clearSignalReceipt;
