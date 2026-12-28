/* Lazy update dialog: loaded by checkForUpdate() in app.js
   only after the dashboard renders, so its bytes stay out
   of the cold-load shell budget (tests/test_speed.py).
   Shares app.js globals: el, tokenKey, generation,
   lastDashboard. Not precached by the service worker. */
/* Auto-update popup: the server checks GitHub (cached 6h); this
   device only asks the room. Silent offline / no release. Later
   snoozes 24h, Skip hides that version only -- a newer one pops.
   One tap downloads the update inside the app with progress,
   pause/resume, cancel, retry and SHA-256 verification; the user
   is never rerouted to a release page or browser (Dec 28 rule).
   Activating is an honest, labelled OS step; nothing installs or
   restarts itself silently. */
const updateSkipKey = "kevoroom-update-skip";
const updateSnoozeKey = "kevoroom-update-snooze";
let updateShownFor = "";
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
  const find = (re) => assets.find((a) => re.test(a.name || "")) || null;
  if (/android/.test(ua)) return find(/\.apk$/i);
  if (/iphone|ipad|ipod/.test(ua)) return null; // no iOS build; chooser labels it
  if (/windows/.test(ua)) return find(/windows.*\.exe$/i) ||
    find(/windows.*\.zip$/i);
  if (/macintosh|mac os/.test(ua)) return find(/\.dmg$/i) ||
    find(/mac.*\.zip$/i);
  if (/linux|x11/.test(ua)) return find(/\.appimage$/i) ||
    find(/linux.*\.tar\.gz$/i);
  return assets.length === 1 ? assets[0] : null; // in-app chooser below
}
function updateActivateLabel(name) {
  // Honest OS step after the in-app download: no silent installs.
  const ua = (navigator.userAgent || "").toLowerCase();
  if (/\.apk$/i.test(name)) return "Android will ask you to confirm " +
    "the install over the existing app. Nothing installs silently.";
  if (/\.exe$/i.test(name)) return "Run the downloaded installer; " +
    "Windows may ask for confirmation. Your room data is kept.";
  if (/\.dmg$/i.test(name)) return "Open the downloaded disk image " +
    "and drag the app in; macOS may warn it is unsigned.";
  if (/\.appimage$/i.test(name)) return "Make the downloaded " +
    "AppImage executable and run it; your room data is kept.";
  return "Unzip beside the old folder (keep your database and " +
    "environment), stop the old server, run python -m kevoroom " +
    "from the new folder, then reload. Rollback is the old folder.";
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
  const title = el("h2", "Update available"); title.id = "update-title";
  dlg.append(el("p", "Kevo Room update", "eyebrow"), title);
  const when = info.published_at ? " · " + info.published_at.slice(0, 10) : "";
  dlg.append(el("p", "Version " + info.latest + when +
    " (you have " + info.current + ")", "meta"));
  if (info.name) dlg.append(el("p", info.name));
  if (info.notes) dlg.append(el("p", info.notes, "update-notes"));
  if (info.licence) dlg.append(el("p", info.licence, "meta"));
  const assets = Array.isArray(info.assets) ? info.assets : [];
  let chosen = pickUpdateAsset(info);
  const detail = el("p", "", "meta");
  const bar = document.createElement("progress");
  bar.className = "update-progress"; bar.max = 100; bar.value = 0;
  bar.hidden = true; bar.setAttribute("aria-label", "Download progress");
  const statusLine = el("p", "", "meta"); statusLine.hidden = true;
  const row = el("div", "", "row update-actions");
  const now = el("button", "Download update in app"); now.type = "button";
  const pauseBtn = el("button", "Pause", "secondary");
  pauseBtn.type = "button"; pauseBtn.hidden = true;
  const cancelBtn = el("button", "Cancel download", "secondary");
  cancelBtn.type = "button"; cancelBtn.hidden = true;
  const later = el("button", "Later", "secondary"); later.type = "button";
  const skip = el("button", "Skip this version", "secondary");
  skip.type = "button";
  row.append(now, pauseBtn, cancelBtn, later, skip);
  const after = el("div", "", "update-after"); after.hidden = true;
  dlg.append(detail, bar, statusLine, row, after);
  let poll = null;
  function describe() {
    if (!chosen) {
      detail.textContent = "No build matches this device. Pick a " +
        "file below to download it in the app, or update the room " +
        "host instead. You are never sent to a website to fetch it.";
      return;
    }
    const size = chosen.size != null ? " · " + updateSize(chosen.size) : "";
    const large = chosen.size >= 20971520
      ? " Large download — Wi-Fi recommended." : "";
    const sha = (chosen.sha256 || info.checksums_url)
      ? " SHA-256 will be verified before it can be used."
      : " No published checksum for this file; its SHA-256 will be " +
        "shown after download, unverified.";
    detail.textContent = chosen.name + size + "." + large + sha +
      " One tap starts the download here in the app.";
  }
  if (!chosen && assets.length) {
    const chooser = el("div", "", "row update-chooser");
    assets.forEach((a) => {
      const b = el("button", a.name +
        (a.size != null ? " · " + updateSize(a.size) : ""), "secondary");
      b.type = "button";
      b.addEventListener("click", () => { chosen = a; describe();
        now.disabled = false; now.focus(); });
      chooser.append(b);
    });
    dlg.insertBefore(chooser, bar);
    now.disabled = true;
  }
  if (info.rate_limited) {
    const note = el("p", "GitHub is rate-limiting the app-build " +
      "list right now, so only the source update can download. " +
      "Check again for the app build — still inside this app.", "meta");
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
        note.textContent = "Still rate-limited. The source update " +
          "below still downloads in the app.";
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
        ? "SHA-256 mismatch — this file was NOT verified and cannot " +
          "be installed. Retry downloads it again from scratch."
        : "Download failed: " + (st.error || "unknown error") +
          ". Retry resumes where it stopped.";
      now.hidden = false; now.textContent = "Retry download";
      now.disabled = false; pauseBtn.hidden = true;
      cancelBtn.hidden = false;
    } else if (st.status === "cancelled") {
      statusLine.textContent = "Download cancelled; partial file removed.";
      bar.hidden = true; now.hidden = false;
      now.textContent = "Download update in app"; now.disabled = !chosen;
      pauseBtn.hidden = true; cancelBtn.hidden = true;
    } else if (st.status === "done") {
      bar.value = 100;
      statusLine.textContent = (st.verified
        ? "Downloaded and SHA-256 verified. "
        : "Downloaded. No published checksum, so SHA-256 " +
          (st.sha256 || "").slice(0, 16) + "… is unverified. ") +
        updateActivateLabel(st.name || "");
      now.hidden = true; pauseBtn.hidden = true; cancelBtn.hidden = true;
      showActivate(st);
    }
  }
  function showActivate(st) {
    if (!after.hidden) return;
    after.hidden = false;
    const native = window.KevoRoomNative;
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
async function runUpdateCheck() {
  try {
    const token = localStorage.getItem(tokenKey);
    if (!token || !lastDashboard) return;
    const gen = generation;
    const r = await fetch("/update-check", {
      cache: "no-store", mode: "same-origin",
      headers: {"Authorization": "Bearer " + token}
    });
    if (!r.ok) return;
    const info = await r.json();
    if (gen !== generation || token !== localStorage.getItem(tokenKey)) return;
    if (!info || !info.available || !info.latest) return;
    if (localStorage.getItem(updateSkipKey) === info.latest) return;
    if (Number(localStorage.getItem(updateSnoozeKey) || 0) > Date.now()) return;
    showUpdate(info);
  } catch (e) { /* offline: silent, room unaffected */ }
}
setInterval(runUpdateCheck, 21600000);  // every 6 hours
