/* Auto-update dialog, lazy (SPEED.md): one tap downloads in-app
   with progress, pause/resume, cancel, retry, SHA-256 verify;
   never rerouted to a browser. Activating is the labelled OS step.
   Globals el/tokenKey/updateSkipKey/updateSnoozeKey from app.js. */
let updateShownFor = "";
/* Popup-only styles are lazy too, not shell budget. */
if (!document.getElementById("update-popup-css")) {
  const css = document.createElement("link");
  css.id = "update-popup-css";
  css.rel = "stylesheet";
  css.href = "/update.css";
  document.head.append(css);
}
function updateSize(bytes) {
  if (!bytes && bytes !== 0) return "";
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1048576) return Math.round(bytes / 102.4) / 10 + " KB";
  return Math.round(bytes / 104857.6) / 10 + " MB";
}
function pickUpdateAsset(info) {
  const assets = Array.isArray(info.assets) ? info.assets
    : (info.asset ? [info.asset] : []);
  const ua = (navigator.userAgent || "").toLowerCase();
  // Wrong-architecture builds are never offered when named.
  const arch = /arm64|aarch64/.test(ua) ? "arm"
    : /x86_64|amd64|win64|x64/.test(ua) ? "x64" : "";
  const archOk = (a) => {
    const name = (a.name || "").toLowerCase();
    if (!arch) return true;
    if (arch === "arm") return !/x86_64|amd64|x64/.test(name);
    return !/arm64|aarch64/.test(name);
  };
  const find = (re) => assets.find((a) =>
    re.test(a.name || "") && archOk(a)) || null;
  if (/android/.test(ua)) return find(/\.apk$/i);
  if (/iphone|ipad|ipod/.test(ua)) return null; // no iOS build
  // iPad desktop agent: Macintosh UA + touch points.
  if (/macintosh|mac os/.test(ua) && navigator.maxTouchPoints > 1)
    return null;
  if (/windows/.test(ua)) return find(/windows.*\.exe$/i) ||
    find(/windows.*\.zip$/i);
  if (/macintosh|mac os/.test(ua)) return find(/\.dmg$/i) ||
    find(/mac.*\.zip$/i);
  if (/linux|x11/.test(ua)) return find(/\.appimage$/i) ||
    find(/linux.*\.tar\.gz$/i);
  // Unknown agent: source zip only, never a guess.
  return assets.length === 1 && /-source\.zip$/i.test(assets[0].name || "")
    ? assets[0] : null;
}
function updateActivateLabel(name) {
  const ua = (navigator.userAgent || "").toLowerCase();
  if (/\.apk$/i.test(name)) return "Android will ask you to " +
    "confirm installing over the existing app.";
  if (/\.exe$/i.test(name)) return "Run the installer; your " +
    "room data is kept.";
  if (/\.dmg$/i.test(name)) return "Open it and drag the app " +
    "in; macOS may warn it is unsigned.";
  if (/\.appimage$/i.test(name)) return "Make it executable " +
    "and run it; your room data is kept.";
  return "Unzip beside the old folder, stop the old server, " +
    "run python -m anfroom from the new folder, then reload. " +
    "Rollback is the old folder.";
}
async function updateApi(path, args) {
  const token = localStorage.getItem(tokenKey);
  const r = await fetch(path, {method: "POST", cache: "no-store",
    mode: "same-origin",
    headers: {"Authorization": "Bearer " + token,
              "Content-Type": "application/json"},
    body: JSON.stringify(args || {})});
  const out = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(out.error || "download request failed");
  return out;
}
function showUpdate(info) {
  if (updateShownFor === info.latest) return;
  updateShownFor = info.latest;
  const dlg = el("dialog", "", "update-dialog");
  dlg.id = "update-dialog";
  dlg.setAttribute("aria-labelledby", "update-title");
  const title = el("h2", "AnFRoom " + info.latest); title.id = "update-title";
  const head = el("div", "", "update-head");
  head.append(el("span", "Update available", "update-badge"), title);
  dlg.append(head);
  const when = info.published_at ? " · " + info.published_at.slice(0, 10) : "";
  dlg.append(el("p", "You have " + info.current + when, "meta"));
  const notes = Array.isArray(info.notes) ? info.notes.slice(0, 3) : [];
  if (notes.length) {
    const box = el("div", "", "update-whatsnew");
    box.append(el("strong", "What's new"));
    const list = el("ul");
    notes.forEach((note) => list.append(el("li", String(note))));
    box.append(list);
    dlg.append(box);
  }
  dlg.append(el("p", "Installs over your current AnFRoom — do not " +
    "uninstall first, or your room data goes with it.",
    "update-installover"));
  let chosen = pickUpdateAsset(info);
  const detail = el("p", "", "meta");
  const bar = document.createElement("progress");
  bar.className = "update-progress"; bar.max = 100; bar.value = 0;
  bar.hidden = true; bar.setAttribute("aria-label", "Download progress");
  const statusLine = el("p", "", "meta"); statusLine.hidden = true;
  const row = el("div", "", "row update-actions");
  const now = el("button", "Download now"); now.type = "button";
  const pauseBtn = el("button", "Pause", "secondary");
  pauseBtn.type = "button"; pauseBtn.hidden = true;
  const cancelBtn = el("button", "Cancel download", "secondary");
  cancelBtn.type = "button"; cancelBtn.hidden = true;
  const later = el("button", "Remind me later", "secondary"); later.type = "button";
  const skip = el("button", "Skip version", "secondary");
  skip.type = "button";
  row.append(now, pauseBtn, cancelBtn, later, skip);
  const after = el("div", "", "update-after"); after.hidden = true;
  dlg.append(detail, bar, statusLine, row, after);
  let poll = null;
  function describe() {
    if (!chosen) {
      detail.textContent = "No build for this device yet. Nothing " +
        "was downloaded — check again later, or update the room " +
        "host from its own device.";
      return;
    }
    const size = chosen.size != null ? updateSize(chosen.size) + " · " : "";
    const large = chosen.size >= 20971520 ? " Wi-Fi recommended." : "";
    const checked = chosen.sha256
      ? " Checked before install."
      : info.checksums_url
        ? " Published sums are checked when they list this file."
        : " No published check for this file.";
    detail.textContent = size + "Downloads here in the app." +
      large + checked;
  }
  if (!chosen) now.disabled = true;
  if (info.rate_limited) {
    const note = el("p", "Rate-limited right now; only the " +
      "source update can download. Check again in-app.", "meta");
    const again = el("button", "Check again", "secondary");
    again.type = "button";
    again.addEventListener("click", async () => {
      again.disabled = true;
      try {
        const token = localStorage.getItem(tokenKey);
        const r = await fetch("/update-check?force=1",
          {cache: "no-store", mode: "same-origin",
           headers: {"Authorization": "Bearer " + token}});
        const fresh = await r.json();
        if (fresh && fresh.available && !fresh.rate_limited) {
          updateShownFor = ""; dlg.close(); showUpdate(fresh); return;
        }
        note.textContent = "Still rate-limited; source update " +
          "still downloads in-app.";
      } catch (e) { note.textContent = "Check failed: " + e.message; }
      again.disabled = false;
    });
    dlg.insertBefore(note, bar); dlg.insertBefore(again, bar);
  }
  describe();
  function render(st) {
    bar.hidden = false; statusLine.hidden = false;
    const pct = st.percent != null ? st.percent : 0;
    bar.value = pct;
    const got = updateSize(st.downloaded || 0);
    const total = st.size != null ? " of " + updateSize(st.size) : "";
    if (st.status === "downloading") {
      statusLine.textContent = "Downloading in app… " + pct + "% (" +
        got + total + ")";
      now.hidden = true; pauseBtn.hidden = false;
      pauseBtn.textContent = "Pause"; cancelBtn.hidden = false;
    } else if (st.status === "paused") {
      statusLine.textContent = "Paused at " + pct + "% (" + got +
        total + "). Resume continues where it stopped.";
      now.hidden = true; pauseBtn.hidden = false;
      pauseBtn.textContent = "Resume"; cancelBtn.hidden = false;
    } else if (st.status === "failed") {
      statusLine.textContent = st.error === "checksum_mismatch"
        ? "That download did not check out, so it cannot be " +
          "installed. Retry downloads it again."
        : "Download failed: " + (st.error || "unknown error") +
          ". Retry resumes where it stopped.";
      now.hidden = false; now.textContent = "Retry download";
      now.disabled = false; pauseBtn.hidden = true;
      cancelBtn.hidden = false;
    } else if (st.status === "cancelled") {
      statusLine.textContent = "Download cancelled; partial file removed.";
      bar.hidden = true; now.hidden = false;
      now.textContent = "Download now"; now.disabled = !chosen;
      pauseBtn.hidden = true; cancelBtn.hidden = true;
    } else if (st.status === "done") {
      bar.value = 100;
      statusLine.textContent = (st.verified
        ? "Downloaded and checked. "
        : "Downloaded (no published check for this file). ") +
        updateActivateLabel(st.name || "");
      now.hidden = true; pauseBtn.hidden = true; cancelBtn.hidden = true;
      showActivate(st);
    }
  }
  function showActivate(st) {
    if (!after.hidden) return;
    after.hidden = false;
    const native = window.AnFRoomNative || window.KevoRoomNative;
    if (native && /\.apk$/i.test(st.name || "") &&
        native.installUpdate) {
      const install = el("button", "Install update");
      install.type = "button";
      install.addEventListener("click", () => {
        const msg = native.installUpdate(st.name);
        if (msg) statusLine.textContent = msg;
      });
      after.append(install);
    }
    const save = el("button", "Keep a copy on this device", "secondary");
    save.type = "button";
    save.addEventListener("click", async () => {
      save.disabled = true;
      try {
        const token = localStorage.getItem(tokenKey);
        const r = await fetch("/update-download-file",
          {cache: "no-store", mode: "same-origin",
           headers: {"Authorization": "Bearer " + token}});
        if (!r.ok) throw new Error("file not available");
        const blob = await r.blob();
        const a = el("a"); a.href = URL.createObjectURL(blob);
        a.download = st.name; a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 4000);
      } catch (e) { statusLine.textContent = "Copy failed: " + e.message; }
      save.disabled = false;
    });
    const reload = el("button", "Reload app", "secondary");
    reload.type = "button";
    reload.addEventListener("click", () => window.location.reload());
    after.append(save, reload);
  }
  async function pollStatus() {
    try {
      const token = localStorage.getItem(tokenKey);
      const r = await fetch("/update-download-status",
        {cache: "no-store", mode: "same-origin",
         headers: {"Authorization": "Bearer " + token}});
      if (!r.ok) return;
      const st = await r.json();
      if (!chosen || st.name !== chosen.name) return;
      render(st);
      if (["done", "failed", "cancelled", "paused"].includes(st.status)
          && poll) { clearInterval(poll); poll = null; }
    } catch (e) { /* next poll retries; download runs on the host */ }
  }
  function startPolling() {
    if (!poll) poll = setInterval(pollStatus, 500);
    pollStatus();
  }
  now.addEventListener("click", async () => {
    if (!chosen) return;
    now.disabled = true;
    try {
      const retrying = now.textContent.startsWith("Retry");
      render(await updateApi(retrying ? "/update-download/retry"
        : "/update-download", {name: chosen.name}));
      startPolling();
    } catch (e) {
      statusLine.hidden = false;
      statusLine.textContent = "Could not start: " + e.message;
      now.disabled = false;
    }
  });
  pauseBtn.addEventListener("click", async () => {
    const resume = pauseBtn.textContent === "Resume";
    try {
      render(await updateApi(resume ? "/update-download/resume"
        : "/update-download/pause", {}));
      if (resume) startPolling();
    } catch (e) { statusLine.textContent = e.message; }
  });
  cancelBtn.addEventListener("click", async () => {
    try { render(await updateApi("/update-download/cancel", {})); }
    catch (e) { statusLine.textContent = e.message; }
  });
  later.addEventListener("click", () => {
    localStorage.setItem(updateSnoozeKey, String(Date.now() + 86400000));
    dlg.close();
  });
  skip.addEventListener("click", () => {
    localStorage.setItem(updateSkipKey, info.latest);
    dlg.close();
  });
  dlg.addEventListener("cancel", () => {
    localStorage.setItem(updateSnoozeKey, String(Date.now() + 86400000));
  });
  dlg.addEventListener("close", () => {
    if (poll) clearInterval(poll);
    dlg.remove();
  });
  document.body.append(dlg);
  if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
  // A download already running/paused/finished on the host (app was
  // closed mid-download) shows its real state, not a fresh button.
  pollStatus();
  now.focus();
}
globalThis.showUpdate = showUpdate;
/* Manual check: honest status, bypasses skip/snooze. */
globalThis.manualUpdateCheck = function () {
  updateShownFor = ""; // a manual check may always reopen the popup
  const el2 = document.getElementById("update-status");
  const say = (s) => { if (el2) el2.textContent = s; };
  say("Checking\u2026");
  checkForUpdate({manual: true, say: (info) => say(!info
    ? "Sign in first, or check failed; nothing claimed."
    : info.available ? "Version " + info.latest + " available."
    : info.status === "up_to_date"
    ? "Up to date (" + info.current + ")."
    : info.status === "disabled"
    ? "Update checks are off on this host."
    : "Could not check; nothing claimed.")});
};
