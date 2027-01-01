let shownFor = "", shownAt = 0;
if (!document.getElementById("update-popup-css")) {
  const css = document.createElement("link");
  css.id = "update-popup-css"; css.rel = "stylesheet";
  css.href = "/update.css"; document.head.append(css);
}
function size(b) {
  if (b == null) return "";
  if (b < 1024) return b + " B";
  const u = b < 1048576 ? " KB" : " MB";
  return Math.round(b / (u === " KB" ? 102.4 : 104857.6)) / 10 + u;
}
function pickUpdateAsset(info) {
  const list = Array.isArray(info.assets) ? info.assets
    : (info.asset ? [info.asset] : []);
  const ua = (navigator.userAgent || "").toLowerCase();
  const arch = /arm64|aarch64/.test(ua) ? /x86_64|amd64|x64/
    : /x86_64|amd64|win64|x64/.test(ua) ? /arm64|aarch64/ : null;
  const find = (re) => list.find((a) => re.test(a.name || "")
    && (arch ? !arch.test((a.name || "").toLowerCase())
        : !/arm64|aarch64|x86_64|amd64|x64/.test((a.name || "").toLowerCase()))) || null;
  if (/android/.test(ua)) return find(/\.apk$/i);
  if (/iphone|ipad|ipod|cros|chromeos/.test(ua)) return null;
  if (/macintosh|mac os/.test(ua) && navigator.maxTouchPoints > 1)
    return null;
  if (/windows/.test(ua))
    return find(/windows.*\.exe$/i) || find(/windows.*\.zip$/i);
  if (/macintosh|mac os/.test(ua))
    return find(/\.dmg$/i) || find(/mac.*\.zip$/i);
  if (/linux|x11/.test(ua))
    return find(/\.appimage$/i) || find(/linux.*\.tar\.gz$/i);
  return list.length === 1 && /-source\.zip$/i.test(list[0].name || "") ? list[0] : null;
}
function activateLabel(name) {
  if (/\.apk$/i.test(name)) return "Android asks to confirm install.";
  if (/\.exe$/i.test(name)) return "Run the installer.";
  if (/\.dmg$/i.test(name)) return "Open it and drag the app in.";
  if (/\.appimage$/i.test(name)) return "Make it executable and run it.";
  return "Unzip beside the old folder, stop the old server, run python -m anfroom there, reload. Rollback is the old folder.";
}
async function api(path, args) {
  const r = await fetch(path, {cache: "no-store", mode: "same-origin", method: args ? "POST" : "GET",
    headers: {"Authorization": "Bearer " + localStorage.getItem(tokenKey),
      ...(args ? {"Content-Type": "application/json"} : {})}, ...(args ? {body: JSON.stringify(args)} : {})});
  const out = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(out.error || "request failed");
  return out;
}
const meta = (t) => el("p", t, "meta");
function btn(label, cls, fn) {
  const b = el("button", label, cls); b.type = "button";
  if (fn) b.addEventListener("click", fn);
  return b;
}
function showUpdate(info, force) {
  if (!force && shownFor === info.latest
      && Date.now() - shownAt < 86400000) return;
  shownFor = info.latest; shownAt = Date.now();
  const dlg = el("dialog", "", "update-dialog");
  dlg.id = "update-dialog";
  dlg.setAttribute("aria-labelledby", "update-title");
  const title = el("h2", "AnFRoom " + info.latest);
  title.id = "update-title";
  const head = el("div", "", "update-head");
  head.append(el("span", "Update available", "update-badge"), title);
  dlg.append(head, el("p", "You have " + info.current + (info.published_at ? " · " + info.published_at.slice(0, 10) : ""), "meta"));
  const notes = Array.isArray(info.notes) ? info.notes.slice(0, 3) : [];
  if (notes.length) {
    const box = el("div", "", "update-whatsnew");
    const list = el("ul");
    notes.forEach((n) => list.append(el("li", String(n))));
    box.append(el("strong", "What's new"), list);
    dlg.append(box);
  }
  dlg.append(el("p", "Installs over AnFRoom; do not uninstall.", "update-installover"));
  let pick = pickUpdateAsset(info);
  const list = Array.isArray(info.assets) ? info.assets : [];
  const more = el("details", "", "update-more");
  more.append(el("summary", "More detail"));
  if (info.name) more.append(meta(info.name));
  if (info.licence) more.append(meta(info.licence));
  const fileP = meta("");
  const choices = el("div", "", "row update-chooser");
  more.append(fileP, choices);
  const line = meta("");
  const bar = document.createElement("progress");
  bar.className = "update-progress"; bar.max = 100; bar.value = 0;
  bar.hidden = true; bar.setAttribute("aria-label", "Download progress");
  const status = meta(""); status.hidden = true;
  const row = el("div", "", "row update-actions");
  const now = btn("Download now");
  const pauseB = btn("Pause", "secondary");
  const cancelB = btn("Cancel download", "secondary");
  const later = btn("Remind me later", "secondary");
  const skip = btn("Skip version", "secondary");
  pauseB.hidden = cancelB.hidden = true;
  row.append(now, pauseB, cancelB, later, skip);
  const after = el("div", "", "update-after"); after.hidden = true;
  dlg.append(line, more, bar, status, row, after);
  let poll = null;
  function describe() {
    if (!pick) {
      line.textContent = "No build for this device.";
      fileP.textContent = list.length
        ? "Picking one downloads in-app."
        : "No downloadable build published.";
      now.disabled = true;
      now.textContent = "No build for this device";
      return;
    }
    now.disabled = false;
    if (now.textContent.startsWith("No build"))
      now.textContent = "Download now";
    fileP.textContent = "File: " + pick.name + (pick.size != null ? " · " + size(pick.size) : "") +
      (pick.sha256 ? ". SHA-256 checked before use. Published: " + pick.sha256
        : info.checksums_url ? ". Published sums checked when they list this file."
        : ". No published checksum; SHA-256 shown after, unverified.");
    line.textContent = (pick.size != null
      ? size(pick.size) + " · " : "") + "Downloads in-app." + (pick.size >= 20971520 ? " Wi-Fi recommended." : "") +
      (pick.sha256 ? " Checked before install."
        : info.checksums_url ? " Published sums checked when listed."
        : " No published check for this file.");
  }
  list.forEach((a) => choices.append(btn(a.name + (a.size != null ? " · " + size(a.size) : ""), "secondary", () => { pick = a; describe(); now.textContent = "Download now"; now.focus(); })));
  if (info.rate_limited) {
    const note = meta("Rate-limited.");
    const again = btn("Check again", "secondary", async () => {
      again.disabled = true;
      try {
        const fresh = await api("/update-check?force=1");
        if (fresh.available && !fresh.rate_limited) {
          dlg.close(); showUpdate(fresh, true); return;
        }
        note.textContent = fresh.available
          ? "Still rate-limited."
          : fresh.status === "up_to_date"
          ? "Up to date (" + fresh.current + ")."
          : "Could not check now" + (fresh.reason === "rate_limited" ? ": rate-limited" : "") + "; nothing claimed.";
      } catch (e) { note.textContent = "Failed."; }
      again.disabled = false;
    });
    dlg.insertBefore(note, bar); dlg.insertBefore(again, bar);
  }
  describe();
  function render(st) {
    bar.hidden = status.hidden = false;
    const pct = st.percent != null ? st.percent : 0;
    bar.value = pct;
    const got = size(st.downloaded || 0) + (st.size != null ? " of " + size(st.size) : "");
    const busy = (label) => { now.hidden = true;
      choices.querySelectorAll("button").forEach(b => b.disabled = true);
      pauseB.hidden = cancelB.hidden = false;
      pauseB.textContent = label; };
    if (st.status === "downloading") {
      status.textContent = "Downloading in app… " + pct + "% (" + got + ")";
      busy("Pause");
    } else if (st.status === "paused") {
      status.textContent = "Paused at " + pct + "% (" + got + ").";
      busy("Resume");
    } else if (st.status === "failed") {
      status.textContent = st.error === "checksum_mismatch"
        ? "SHA-256 mismatch. Cannot install."
        : "Failed: " + (st.error || "unknown") + ".";
      now.hidden = false; now.textContent = "Retry download";
      choices.querySelectorAll("button").forEach(b => b.disabled = false);
      now.disabled = false; pauseB.hidden = true;
      cancelB.hidden = false;
    } else if (st.status === "done") {
      bar.value = 100;
      status.textContent = (st.verified
        ? "Downloaded and SHA-256 verified. "
        : (pick && (pick.sha256 || info.checksums_url)
          ? "Downloaded, unverified. "
          : "Downloaded, unverified (no checksum). ")) + activateLabel(st.name || "");
      if (st.sha256) fileP.textContent = "File: " + st.name + ". SHA-256 " + st.sha256 + (st.verified ? " (verified)."
        : " (unverified).");
      now.hidden = pauseB.hidden = cancelB.hidden = true;
      choices.querySelectorAll("button").forEach(b => b.disabled = true);
      showActivate(st);
    } else {
      bar.hidden = true;
      status.textContent = st.status === "cancelled"
        ? "Cancelled; partial removed."
        : "No download is running.";
      choices.querySelectorAll("button").forEach(b => b.disabled = false);
      now.hidden = false; now.disabled = !pick;
      now.textContent = pick ? "Download now"
        : "No build for this device";
      pauseB.hidden = cancelB.hidden = true;
    }
  }
  function showActivate(st) {
    if (!after.hidden) return;
    after.hidden = false;
    const native = window.AnFRoomNative || window.KevoRoomNative;
    if (native && /\.apk$/i.test(st.name || "") && native.installUpdate)
      after.append(btn(st.verified ? "Install update" : "Install unverified update", "", () => {
        const msg = native.installUpdate(st.name);
        if (msg) status.textContent = msg;
      }));
    after.append(btn("Keep a copy", "secondary", async (ev) => {
        ev.currentTarget.disabled = true;
        try {
          const r = await fetch("/update-download-file", {cache: "no-store", mode: "same-origin", headers:
             {"Authorization": "Bearer " + localStorage.getItem(tokenKey)}});
          if (!r.ok) throw new Error("file not available");
          const a = el("a");
          a.href = URL.createObjectURL(await r.blob());
          a.download = st.name; a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 4000);
        } catch (e) {
          status.textContent = "Copy failed: " + e.message;
        }
        ev.currentTarget.disabled = false;
      }), btn("Reload app", "secondary", () => window.location.reload()));
  }
  async function pollStatus() {
    try {
      const st = await api("/update-download-status");
      if (!st || st.status === "idle") return;
      if (!pick || st.name !== pick.name) {
        if (["downloading", "paused"].includes(st.status)) {
          status.hidden = false;
          status.textContent = st.status + ": " + st.name;
        }
        return;
      }
      render(st);
      if (["done", "failed", "cancelled", "paused"]
          .includes(st.status) && poll) {
        clearInterval(poll); poll = null;
      }
    } catch (e) {}
  }
  function startPolling() {
    if (!poll) poll = setInterval(pollStatus, 500);
    pollStatus();
  }
  now.addEventListener("click", async () => {
    if (!pick) return;
    now.disabled = true;
    bar.hidden = false; bar.value = 0; status.hidden = false;
    status.textContent = "Starting download in app…";
    try {
      render(await api(now.textContent.startsWith("Retry")
        ? "/update-download/retry" : "/update-download", {name: pick.name}));
      startPolling();
    } catch (e) {
      bar.hidden = true;
      status.textContent = "Could not start: " + e.message;
      now.textContent = "Retry download"; now.disabled = false;
    }
  });
  pauseB.addEventListener("click", async () => {
    const resume = pauseB.textContent === "Resume";
    try {
      render(await api(resume ? "/update-download/resume"
        : "/update-download/pause", {}));
      if (resume) startPolling();
    } catch (e) { status.hidden = false;
      status.textContent = e.message; }
  });
  cancelB.addEventListener("click", async () => {
    try { render(await api("/update-download/cancel", {})); }
    catch (e) { status.hidden = false;
      status.textContent = e.message; }
  });
  later.addEventListener("click", () => {
    localStorage.setItem(updateSnoozeKey, String(Date.now() + 86400000));
    dlg.close();
  });
  skip.addEventListener("click", () => {
    localStorage.setItem(updateSkipKey, info.latest);
    dlg.close();
  });
  dlg.addEventListener("cancel", () =>
    localStorage.setItem(updateSnoozeKey, String(Date.now() + 86400000)));
  dlg.addEventListener("close", () => {
    if (poll) clearInterval(poll);
    dlg.remove();
  });
  document.body.append(dlg);
  if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
  pollStatus();
  (pick ? now : later).focus();
}
globalThis.showUpdate = showUpdate;
globalThis.manualUpdateCheck = function () {
  const el2 = document.getElementById("update-status");
  const say = (s) => { if (el2) el2.textContent = s; };
  say("Checking\u2026");
  checkForUpdate({manual: true, say: (info) => say(!info
    ? "Check failed; nothing claimed."
    : info.status === "signed_out"
    ? "Sign in first, then retry."
    : info.status === "load_failed"
    ? "Version " + info.latest + " available, but the dialog " + "could not load. Nothing downloaded."
    : info.available && info.rate_limited
    ? "Version " + info.latest + " available; app-build list " + "rate-limited, source only for now."
    : info.available && !pickUpdateAsset(info)
    ? "Version " + info.latest + " available, but no build " + "for this device yet."
    : info.available ? "Version " + info.latest + " available."
    : info.status === "up_to_date"
    ? "Up to date (" + info.current + ")."
    : info.status === "disabled"
    ? "Update checks are off here."
    : info.reason === "rate_limited"
    ? "Could not check: rate-limited; nothing claimed."
    : "Could not check; nothing claimed.")});
};
