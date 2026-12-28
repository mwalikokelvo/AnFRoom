"use strict";
/* Account sync client core (WebCrypto, no deps) + KevoRoom slice.
   masterKey = PBKDF2-HMAC-SHA256(password, salt, 600000), never sent.
   authProof = SHA-256(masterKey || "anf-auth-v1"). Records are
   AES-256-GCM(masterKey, random 12B iv), AAD namespace + "/" + id.
   The offline queue holds ciphertext records only. */
const AS_NS = "kevoroom";
const AS_ALL_NS = ["anf", "books", "spanish", "kevoroom"];
const $as = (id) => document.getElementById(id);
const asState = { key: null, email: null };
const asStore = {
  get(k, d) { try { const v = localStorage.getItem("as." + k); return v ? JSON.parse(v) : d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem("as." + k, JSON.stringify(v)); } catch {} },
  del(k) { try { localStorage.removeItem("as." + k); } catch {} },
};
const b64 = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf)))
  .replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
const unb64 = (s) => Uint8Array.from(
  atob(s.replaceAll("-", "+").replaceAll("_", "/")
       + "=".repeat((4 - s.length % 4) % 4)), (c) => c.charCodeAt(0));
const b64url = (buf) => b64(buf).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
const unb64url = (s) => unb64(s.replaceAll("-", "+").replaceAll("_", "/") + "=".repeat((4 - s.length % 4) % 4));
const enc = new TextEncoder(), dec = new TextDecoder();

async function asDeriveKey(secretBytes, salt) {
  const base = await crypto.subtle.importKey("raw", secretBytes, "PBKDF2", false, ["deriveKey"]);
  return crypto.subtle.deriveKey(
    { name: "PBKDF2", hash: "SHA-256", salt, iterations: 600000 },
    base, { name: "AES-GCM", length: 256 }, true, ["encrypt", "decrypt"]);
}
async function asProof(key, label) {
  const raw = new Uint8Array(await crypto.subtle.exportKey("raw", key));
  const digest = await crypto.subtle.digest("SHA-256",
    new Uint8Array([...raw, ...enc.encode(label)]));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
async function asRawProof(bytes, label) {
  const digest = await crypto.subtle.digest("SHA-256",
    new Uint8Array([...bytes, ...enc.encode(label)]));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
async function asWrap(masterKey, wrappingKey) {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const raw = await crypto.subtle.exportKey("raw", masterKey);
  const ct = await crypto.subtle.encrypt(
    { name: "AES-GCM", iv, additionalData: enc.encode("anf-recovery-v1") },
    wrappingKey, raw);
  return { iv: b64(iv), ciphertext: b64(ct) };
}
async function asUnwrap(wrapped, wrappingKey) {
  const raw = await crypto.subtle.decrypt(
    { name: "AES-GCM", iv: unb64(wrapped.iv), additionalData: enc.encode("anf-recovery-v1") },
    wrappingKey, unb64(wrapped.ciphertext));
  return crypto.subtle.importKey("raw", raw, "AES-GCM", true, ["encrypt", "decrypt"]);
}
/* Grouped base32 recovery key, shown once. */
const B32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
function asRecoveryText(bytes) {
  let bits = 0, value = 0, out = "";
  for (const byte of bytes) {
    value = (value << 8) | byte; bits += 8;
    while (bits >= 5) { out += B32[(value >>> (bits - 5)) & 31]; bits -= 5; }
  }
  if (bits) out += B32[(value << (5 - bits)) & 31];
  return out.match(/.{1,4}/g).join("-");
}
function asRecoveryBytes(text) {
  const clean = text.toUpperCase().replace(/[^A-Z2-7]/g, "");
  let bits = 0, value = 0; const out = [];
  for (const ch of clean) {
    value = (value << 5) | B32.indexOf(ch); bits += 5;
    if (bits >= 8) { out.push((value >>> (bits - 8)) & 255); bits -= 8; }
  }
  return new Uint8Array(out.slice(0, 32));
}

/* Section form built here (deferred) so the shell stays within
   budget; every id/label/copy matches the former static section. */
function asEl(tag, text, cls) {
  const n = document.createElement(tag);
  if (text) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
function asField(box, id, label, kind, opts) {
  const lab = asEl("label", label); lab.htmlFor = id; box.append(lab);
  const n = document.createElement(kind); n.id = id;
  Object.assign(n, opts || {}); box.append(n); return n;
}
function asBtn(row, id, text, secondary) {
  const b = asEl("button", text, secondary ? "secondary" : "");
  b.id = id; b.type = "button"; row.append(b); return b;
}
function asBuildSection() {
  const box = $as("as-form");
  if (!box || $as("as-login")) return;
  box.replaceChildren();
  box.append(asEl("p", "Same account on many devices, opt-in. Synced data is encrypted on this device before it leaves; the server stores ciphertext only and never sees your password. Lost password + lost recovery key = synced data unrecoverable, by design."));
  const out = asEl("div"); out.id = "as-signed-out"; box.append(out);
  asField(out, "as-server", "Sync server address (blank = this server)", "input",
    { type: "url", autocomplete: "off", autocapitalize: "none", spellcheck: false, placeholder: "https://your-server.example" });
  asField(out, "as-email", "Email", "input",
    { type: "email", autocomplete: "username", autocapitalize: "none", spellcheck: false });
  asField(out, "as-password", "Password", "input",
    { type: "password", autocomplete: "current-password" });
  asField(out, "as-device", "Device name", "input",
    { type: "text", autocomplete: "off", placeholder: "this device" });
  let row = asEl("div", "", "row"); out.append(row);
  asBtn(row, "as-login", "Sign in");
  asBtn(row, "as-register", "Create account", true);
  asBtn(row, "as-passkey-login", "Sign in with passkey", true);
  out.append(asEl("p", "A passkey signs you in; decrypting synced data still needs your password or recovery key.", "meta"));
  out.append(asEl("h3", "Forgot password?"));
  asField(out, "as-reset-recovery", "Recovery key", "input",
    { type: "text", autocomplete: "off", autocapitalize: "characters", spellcheck: false });
  asField(out, "as-reset-password", "New password", "input",
    { type: "password", autocomplete: "new-password" });
  row = asEl("div", "", "row"); out.append(row);
  asBtn(row, "as-reset", "Reset with recovery key", true);
  const inn = asEl("div"); inn.id = "as-signed-in"; inn.hidden = true; box.append(inn);
  const who = asEl("p"); who.id = "as-who"; inn.append(who);
  asField(inn, "as-unlock-password", "Password (unlock synced data on this device)", "input",
    { type: "password", autocomplete: "current-password" });
  row = asEl("div", "", "row"); inn.append(row);
  asBtn(row, "as-unlock", "Unlock", true);
  inn.append(asEl("h3", "Devices"));
  const devices = asEl("div"); devices.id = "as-devices"; inn.append(devices);
  inn.append(asEl("h3", "Synced identity & rooms"));
  asField(inn, "as-display-name", "Display name", "input", { type: "text", autocomplete: "off" });
  asField(inn, "as-rooms", "Rooms membership (one per line)", "textarea", { rows: 4 });
  row = asEl("div", "", "row"); inn.append(row);
  asBtn(row, "as-save-synced", "Save & sync");
  asBtn(row, "as-sync-now", "Sync now", true);
  asBtn(row, "as-passkey-add", "Add passkey", true);
  const receipts = asEl("p", "", "meta"); receipts.id = "as-receipts"; inn.append(receipts);
  row = asEl("div", "", "row"); inn.append(row);
  asBtn(row, "as-export", "Export account (ciphertext)", true);
  asBtn(row, "as-signout", "Sign out", true);
  asBtn(row, "as-signout-everywhere", "Sign out everywhere", true);
  asBtn(row, "as-delete", "Delete account", true);
  const rec = asEl("div"); rec.id = "as-recovery"; rec.hidden = true; box.append(rec);
  const recP = asEl("p"); rec.append(recP);
  recP.append(asEl("strong", "Recovery key — shown once, save it now:"));
  const recKey = asEl("p", "", "as-recovery-key"); recKey.id = "as-recovery-key"; rec.append(recKey);
  const status = asEl("p"); status.id = "as-status";
  status.setAttribute("role", "status"); status.setAttribute("aria-live", "polite");
  box.append(status);
}

function asBase() {
  const entered = ($as("as-server")?.value || "").trim().replace(/\/+$/, "");
  const base = entered || asStore.get("server", "");
  if (base && !/^https:\/\//.test(base)
      && !/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(base))
    throw new Error("Sync server address must start with https:// (http only for localhost).");
  return base;
}
async function asApi(method, path, body) {
  const token = asStore.get("token", null);
  const res = await fetch(asBase() + path, {
    method, headers: { "Content-Type": "application/json",
      ...(token ? { Authorization: "Bearer " + token } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || ("request failed: " + res.status));
  return data;
}
/* Merge rule identical to the server: vv dominance, else LWW, tie ->
   larger deviceId; loser named in a receipt. */
function asDominates(a, b) {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  return [...keys].every((k) => (a[k] || 0) >= (b[k] || 0))
    && [...keys].some((k) => (a[k] || 0) > (b[k] || 0));
}
function asMerge(existing, incoming) {
  if (!existing) return [incoming, null];
  const sameVv = JSON.stringify(existing.vv) === JSON.stringify(incoming.vv);
  if (sameVv) {
    if (existing.ciphertext === incoming.ciphertext
        && existing.tombstone === incoming.tombstone) return [existing, null];
    const winner = existing.ciphertext >= incoming.ciphertext ? existing : incoming;
    const loser = winner === existing ? incoming : existing;
    return [winner, { id: winner.id, reason: "same-vv", winnerVv: winner.vv, loserVv: loser.vv }];
  }
  if (!sameVv && asDominates(incoming.vv, existing.vv)) return [incoming, null];
  const receipt = (w, l, reason) => ({ id: w.id, reason, winnerVv: w.vv, loserVv: l.vv });
  if (!sameVv && asDominates(existing.vv, incoming.vv))
    return [existing, receipt(existing, incoming, "dominated")];
  const key = (r) => [r.updatedAt, r.deviceId || Object.keys(r.vv).sort().pop() || "", r.ciphertext];
  const [ke, ki] = [key(existing), key(incoming)];
  const incomingWins = ki[0] > ke[0] || (ki[0] === ke[0]
    && (ki[1] > ke[1] || (ki[1] === ke[1] && ki[2] > ke[2])));
  return incomingWins ? [incoming, receipt(incoming, existing, "concurrent")]
                      : [existing, receipt(existing, incoming, "concurrent")];
}
async function asEncryptRecord(id, value, tombstone = false) {
  const deviceId = asStore.get("deviceId", "device");
  const local = asStore.get("records", {});
  const vv = { ...(local[id]?.vv || {}) };
  vv[deviceId] = (vv[deviceId] || 0) + 1;
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = await crypto.subtle.encrypt(
    { name: "AES-GCM", iv, additionalData: enc.encode(AS_NS + "/" + id) },
    asState.key, enc.encode(JSON.stringify(value)));
  return { id, vv, updatedAt: Date.now(), tombstone, deviceId, iv: b64(iv), ciphertext: b64(ct) };
}
async function asDecryptRecord(ns, rec, key = asState.key) {
  const plain = await crypto.subtle.decrypt(
    { name: "AES-GCM", iv: unb64(rec.iv), additionalData: enc.encode(ns + "/" + rec.id) },
    key, unb64(rec.ciphertext));
  return JSON.parse(dec.decode(plain));
}
function asQueue(records) {
  const queue = asStore.get("queue", []);
  for (const rec of records) {
    const i = queue.findIndex((q) => q.id === rec.id);
    if (i >= 0) queue[i] = asMerge(queue[i], rec)[0]; else queue.push(rec);
  }
  asStore.set("queue", queue);
}
async function asSync() {
  if (!asStore.get("token", null)) return;
  const queue = asStore.get("queue", []);
  let receipts = [];
  try {
    const queueAll = asStore.get("queueAll", {});
    for (const ns of Object.keys(queueAll)) {
      if (queueAll[ns].length)
        await asApi("PUT", "/api/sync/" + ns, { records: queueAll[ns] });
      delete queueAll[ns];
    }
    asStore.set("queueAll", queueAll);
    const out = await asApi("PUT", "/api/sync/" + AS_NS, { records: queue });
    receipts = out.receipts || [];
    const local = asStore.get("records", {});
    for (const rec of out.records) {
      const [winner, receipt] = asMerge(local[rec.id], rec);
      local[rec.id] = winner;
      if (receipt && !receipts.some((r) => r.id === receipt.id)) receipts.push(receipt);
    }
    asStore.set("records", local);
    asStore.set("queue", []);
    asStore.set("lastSync", new Date().toISOString());
    if (receipts.length) asStore.set("receipts", receipts);
    asStatus("Synced " + new Date().toLocaleTimeString()
      + (receipts.length ? " — " + receipts.length + " conflict receipt(s), no edit lost silently." : "."));
    await asRenderSynced();
  } catch (e) {
    asStatus("Offline or sync failed (" + e.message + "). "
      + queue.length + " encrypted change(s) queued on this device.");
  }
  asRenderReceipts();
}
function asStatus(text) { const el = $as("as-status"); if (el) el.textContent = text; }
function asRenderReceipts() {
  const el = $as("as-receipts"); if (!el) return;
  const receipts = asStore.get("receipts", []);
  el.textContent = receipts.length
    ? "Last conflict receipts: " + receipts.map((r) =>
        r.id + " (" + r.reason + ", kept " + JSON.stringify(r.winnerVv)
        + " over " + JSON.stringify(r.loserVv) + ")").join("; ")
    : "No conflict receipts.";
}
async function asRenderSynced() {
  const local = asStore.get("records", {});
  for (const [id, field] of [["identity", "as-display-name"], ["rooms", "as-rooms"]]) {
    const rec = local[id], el = $as(field);
    if (!rec || !el || rec.tombstone || !asState.key) continue;
    try {
      const value = await asDecryptRecord(AS_NS, rec);
      el.value = id === "identity" ? (value.displayName || "") : (value.rooms || []).join("\n");
    } catch { asStatus("A synced record could not be decrypted with this password."); }
  }
}
async function asRenderDevices() {
  const el = $as("as-devices"); if (!el) return;
  if (!asStore.get("token", null)) { el.replaceChildren(); return; }
  try {
    const { devices } = await asApi("GET", "/api/account/devices");
    el.replaceChildren();
    for (const d of devices) {
      const row = document.createElement("div"); row.className = "row";
      const label = document.createElement("span");
      label.textContent = d.name + (d.current ? " (this device)" : "")
        + " — last seen " + new Date(d.lastSeen * 1000).toLocaleString()
        + (d.revoked ? " — revoked" : "");
      row.append(label);
      if (!d.revoked) {
        const btn = document.createElement("button");
        btn.type = "button"; btn.className = "secondary"; btn.textContent = "Revoke";
        btn.onclick = async () => {
          await asApi("POST", "/api/account/devices/" + d.id + "/revoke", {});
          if (d.current) asSignOutLocal();
          asRenderDevices(); asRenderAccount();
        };
        row.append(btn);
      }
      el.append(row);
    }
  } catch (e) { asStatus(e.message); }
}
function asClearLocal() {
  for (const k of ["token", "deviceId", "email", "queue", "queueAll",
                   "records", "receipts", "wrappedKey"]) asStore.del(k);
}
function asFenceAccount(email) {
  /* Queued ciphertext belongs to one account on one server. Signing
     in as someone else (or to another server) must never flush the
     previous account's queue under the new credentials. */
  const prevEmail = asStore.get("email", null);
  const prevServer = asStore.get("server", "");
  if ((prevEmail && prevEmail !== email) || prevServer !== asBase())
    asClearLocal();
}
function asSignOutLocal() {
  asState.key = null; asState.email = null;
  asClearLocal();
  /* Nothing sensitive stays on screen for the next person: recovery
     key text, passwords, reset fields, synced identity/rooms,
     device list and receipts all clear with the session. */
  for (const id of ["as-password", "as-reset-recovery",
                    "as-reset-password", "as-unlock-password",
                    "as-display-name", "as-rooms", "as-email"])
    if ($as(id)) $as(id).value = "";
  if ($as("as-recovery-key")) $as("as-recovery-key").textContent = "";
  if ($as("as-recovery")) $as("as-recovery").hidden = true;
  if ($as("as-devices")) $as("as-devices").replaceChildren();
  if ($as("as-receipts")) $as("as-receipts").textContent = "";
  if ($as("as-who")) $as("as-who").textContent = "";
}
function asRenderAccount() {
  const signedIn = Boolean(asStore.get("token", null));
  $as("as-signed-out").hidden = signedIn;
  $as("as-signed-in").hidden = !signedIn;
  if (signedIn) {
    $as("as-who").textContent = "Signed in as " + (asStore.get("email", "") || "")
      + (asState.key ? " — data unlocked on this device."
                     : " — enter your password to unlock synced data (a passkey alone cannot decrypt).");
    asRenderDevices(); asRenderReceipts();
  }
}
async function asRegister() {
  const email = $as("as-email").value.trim().toLowerCase();
  const password = $as("as-password").value;
  if (!email || password.length < 10) throw new Error("Use an email and a password of at least 10 characters.");
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const key = await asDeriveKey(enc.encode(password), salt);
  const recovery = crypto.getRandomValues(new Uint8Array(32));
  const wrapKey = await asDeriveKey(recovery, salt);
  const out = await asApi("POST", "/api/account/register", {
    email, salt: b64(salt), authProof: await asProof(key, "anf-auth-v1"),
    recoveryProof: await asRawProof(recovery, "anf-recovery-v1"),
    wrappedKey: await asWrap(key, wrapKey),
    deviceName: $as("as-device").value.trim() || "this device",
  });
  asFenceAccount(email);
  asState.key = key; asState.email = email;
  asStore.set("token", out.token); asStore.set("deviceId", out.deviceId);
  asStore.set("email", email); asStore.set("server", asBase());
  $as("as-recovery").hidden = false;
  $as("as-recovery-key").textContent = asRecoveryText(recovery);
  asStatus("Account created. Save the recovery key now — it is shown once. "
    + "Lost password + lost recovery key = synced data unrecoverable, by design.");
}
async function asLogin() {
  const email = $as("as-email").value.trim().toLowerCase();
  const { salt } = await asApi("POST", "/api/account/salt", { email });
  const key = await asDeriveKey(enc.encode($as("as-password").value), unb64(salt));
  const out = await asApi("POST", "/api/account/login", {
    email, authProof: await asProof(key, "anf-auth-v1"),
    deviceName: $as("as-device").value.trim() || "this device",
  });
  asFenceAccount(email);
  asState.key = key; asState.email = email;
  asStore.set("token", out.token); asStore.set("deviceId", out.deviceId);
  asStore.set("email", email); asStore.set("wrappedKey", out.wrappedKey);
  asStore.set("server", asBase());
  asStatus("Signed in.");
}
async function asUnlock() {
  const email = asStore.get("email", "");
  const { salt } = await asApi("POST", "/api/account/salt", { email });
  const key = await asDeriveKey(enc.encode($as("as-unlock-password").value), unb64(salt));
  /* Prove the password before trusting the key: with no local
     record to test-decrypt (fresh passkey sign-in), a wrong
     password would otherwise "unlock" and encrypt new records
     under the wrong key. Verify issues no session. */
  await asApi("POST", "/api/account/verify",
    { email, authProof: await asProof(key, "anf-auth-v1") });
  const probe = Object.values(asStore.get("records", {})).find((r) => !r.tombstone);
  if (probe) await asDecryptRecord(AS_NS, probe, key); // throws: wrong password
  asState.key = key;
  asStatus("Unlocked on this device.");
  await asSync();
}
async function asPasskeyRegister() {
  const opts = await asApi("POST", "/api/account/passkey/register/options", {});
  const cred = await navigator.credentials.create({ publicKey: {
    challenge: unb64url(opts.challenge), rp: opts.rp,
    user: { id: unb64url(opts.user.id), name: opts.user.name, displayName: opts.user.displayName },
    pubKeyCredParams: opts.pubKeyCredParams, timeout: opts.timeout,
    attestation: opts.attestation, authenticatorSelection: opts.authenticatorSelection,
    excludeCredentials: opts.excludeCredentials.map((c) => ({ type: c.type, id: unb64url(c.id) })),
  }});
  await asApi("POST", "/api/account/passkey/register/verify", {
    challengeId: opts.challengeId,
    clientDataJSON: b64url(cred.response.clientDataJSON),
    attestationObject: b64url(cred.response.attestationObject),
  });
  asStatus("Passkey added. It signs you in; decryption still needs your password or recovery key.");
}
async function asPasskeyLogin() {
  const email = $as("as-email").value.trim().toLowerCase();
  if (!email) throw new Error("Enter your email first.");
  const opts = await asApi("POST", "/api/account/passkey/login/options", { email });
  const cred = await navigator.credentials.get({ publicKey: {
    challenge: unb64url(opts.challenge), rpId: opts.rpId, timeout: opts.timeout,
    userVerification: opts.userVerification,
    allowCredentials: opts.allowCredentials.map((c) => ({ type: c.type, id: unb64url(c.id) })),
  }});
  const out = await asApi("POST", "/api/account/passkey/login/verify", {
    email, challengeId: opts.challengeId, credentialId: b64url(cred.rawId),
    clientDataJSON: b64url(cred.response.clientDataJSON),
    authenticatorData: b64url(cred.response.authenticatorData),
    signature: b64url(cred.response.signature),
    deviceName: $as("as-device").value.trim() || "this device",
  });
  asFenceAccount(email);
  asStore.set("token", out.token); asStore.set("deviceId", out.deviceId);
  asStore.set("email", email); asStore.set("wrappedKey", out.wrappedKey);
  asStore.set("server", asBase());
  asStatus(out.note || "Signed in with passkey.");
}
/* Recovery reset, atomic: unwrap the old master key, re-encrypt
   EVERY namespace under the new password's key locally, then send
   the re-encrypted records and the new credentials in ONE reset
   commit. The server swaps both in a single transaction, so a crash
   or failure anywhere leaves the old credentials and old-key records
   intact together — never a mix. If records changed mid-reset the
   server refuses (409) and this retries from a fresh prepare. */
async function asReset() {
  const email = $as("as-email").value.trim().toLowerCase();
  const recovery = asRecoveryBytes($as("as-reset-recovery").value);
  if (recovery.length !== 32) throw new Error("Recovery key looks incomplete.");
  const newPassword = $as("as-reset-password").value;
  if (newPassword.length < 10) throw new Error("New password needs at least 10 characters.");
  const recoveryProof = await asRawProof(recovery, "anf-recovery-v1");
  const newSalt = crypto.getRandomValues(new Uint8Array(16));
  const newKey = await asDeriveKey(enc.encode(newPassword), newSalt);
  const wrappedKey = await asWrap(newKey, await asDeriveKey(recovery, newSalt));
  const writer = "dev-" + [...crypto.getRandomValues(new Uint8Array(8))]
    .map((b) => b.toString(16).padStart(2, "0")).join("");
  let out = null, reencrypted = 0;
  for (let attempt = 0; attempt < 3 && !out; attempt++) {
    const prep = await asApi("POST", "/api/account/reset/prepare", {
      email, recoveryProof,
    });
    const oldKey = await asUnwrap(prep.wrappedKey,
      await asDeriveKey(recovery, unb64(prep.salt))); // throws if key wrong
    /* Unsynced local edits (offline queue) are old-key ciphertext
       the server has never seen. They are merged and re-encrypted
       in this same commit — never dropped. A queued record that
       will not decrypt under the old key belongs to another
       account: refuse the reset rather than lose it. */
    const pending = { kevoroom: asStore.get("queue", []) };
    for (const [ns, recs] of Object.entries(asStore.get("queueAll", {})))
      pending[ns] = [...(pending[ns] || []), ...recs];
    const records = {};
    reencrypted = 0;
    for (const ns of AS_ALL_NS) {
      const held = new Map((prep.records[ns] || []).map((r) => [r.id, r]));
      for (const rec of pending[ns] || []) {
        try {
          await crypto.subtle.decrypt(
            { name: "AES-GCM", iv: unb64(rec.iv),
              additionalData: enc.encode(ns + "/" + rec.id) },
            oldKey, unb64(rec.ciphertext));
        } catch {
          throw new Error("An unsynced change on this device cannot "
            + "be decrypted for this account, so the reset stopped "
            + "and nothing was changed. Sign in and sync it first.");
        }
        const [winner] = asMerge(held.get(rec.id), rec);
        held.set(rec.id, winner);
      }
      records[ns] = [];
      for (const rec of held.values()) {
        const vv = { ...rec.vv }; vv[writer] = (vv[writer] || 0) + 1;
        const iv = crypto.getRandomValues(new Uint8Array(12));
        const plain = await crypto.subtle.decrypt(
          { name: "AES-GCM", iv: unb64(rec.iv),
            additionalData: enc.encode(ns + "/" + rec.id) },
          oldKey, unb64(rec.ciphertext)); // raw bytes: format preserved
        const ct = await crypto.subtle.encrypt(
          { name: "AES-GCM", iv, additionalData: enc.encode(ns + "/" + rec.id) },
          newKey, plain);
        records[ns].push({ id: rec.id, vv, updatedAt: Date.now(),
          tombstone: rec.tombstone, deviceId: writer,
          iv: b64(iv), ciphertext: b64(ct) });
        reencrypted++;
      }
    }
    try {
      out = await asApi("POST", "/api/account/reset", {
        email, recoveryProof,
        newSalt: b64(newSalt), newAuthProof: await asProof(newKey, "anf-auth-v1"),
        newRecoveryProof: recoveryProof, wrappedKey, records,
        expected: prep.expected,
        deviceName: $as("as-device").value.trim() || "this device",
      });
    } catch (e) {
      if (!/changed during the reset/.test(e.message) || attempt === 2) throw e;
    }
  }
  asState.key = newKey; asState.email = email;
  asStore.set("token", out.token); asStore.set("deviceId", out.deviceId);
  asStore.set("email", email); asStore.set("server", asBase());
  // Queued edits were re-encrypted inside the commit above; the
  // old-key copies must never be flushed again. Pull fresh.
  asStore.del("queue"); asStore.del("queueAll"); asStore.set("records", {});
  await asSync();
  asStatus("Password reset with recovery key; " + reencrypted
    + " synced record(s) across all apps were re-encrypted under the "
    + "new password in the same step. Sign in on other devices with "
    + "the new password.");
}
async function asSaveSynced() {
  if (!asState.key) throw new Error("Unlock with your password first.");
  const identity = await asEncryptRecord("identity",
    { displayName: $as("as-display-name").value.trim() });
  const rooms = await asEncryptRecord("rooms",
    { rooms: $as("as-rooms").value.split("\n").map((s) => s.trim()).filter(Boolean) });
  const local = asStore.get("records", {});
  local.identity = identity; local.rooms = rooms;
  asStore.set("records", local);
  asQueue([identity, rooms]);
  await asSync();
}
function asWire() {
  asBuildSection();
  const run = (fn) => async () => {
    try { await fn(); } catch (e) { asStatus(e.message); }
    asRenderAccount();
  };
  $as("as-register").onclick = run(asRegister);
  $as("as-login").onclick = run(async () => { await asLogin(); await asSync(); });
  $as("as-passkey-login").onclick = run(asPasskeyLogin);
  $as("as-passkey-add").onclick = run(asPasskeyRegister);
  $as("as-unlock").onclick = run(asUnlock);
  $as("as-reset").onclick = run(asReset);
  $as("as-save-synced").onclick = run(asSaveSynced);
  $as("as-sync-now").onclick = run(asSync);
  $as("as-signout").onclick = run(async () => { asSignOutLocal(); asStatus("Signed out on this device."); });
  $as("as-signout-everywhere").onclick = run(async () => {
    await asApi("POST", "/api/account/signout-everywhere", {});
    asSignOutLocal(); asStatus("Signed out everywhere; all devices revoked.");
  });
  $as("as-export").onclick = run(async () => {
    const data = await asApi("GET", "/api/account/export");
    asStore.set("wrappedKey", data.wrappedKey);
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = "account-export.json"; a.click();
    URL.revokeObjectURL(a.href);
    asStatus("Exported ciphertext + metadata. Decrypt locally with your password or recovery key.");
  });
  $as("as-delete").onclick = run(async () => {
    if (!asState.key) throw new Error("Unlock with your password first.");
    if (!confirm("Delete your account and all synced ciphertext on the server? This cannot be undone.")) return;
    await asApi("DELETE", "/api/account",
      { authProof: await asProof(asState.key, "anf-auth-v1") });
    asSignOutLocal(); asStatus("Account deleted; server copy wiped.");
  });
  window.addEventListener("online", () => { asSync(); });
  asRenderAccount();
  if (asStore.get("token", null)) asSync();
}
if (document.readyState === "loading")
  document.addEventListener("DOMContentLoaded", asWire);
else asWire();
