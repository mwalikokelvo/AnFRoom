"use strict";
/* First-run form, lazy only when /health says bootstrap_required.
   createElement/textContent only. */
(() => {
  const inp = (id, type) => { const n = el("input");
    n.id = id; n.type = type; n.autocomplete = "off"; return n; };
  const lab = (id, text) => { const n = el("label", text);
    n.htmlFor = id; return n; };
  const box = el("div"); box.id = "bb";
  const name = inp("bn", "text"); name.id = "bn";
  const code = inp("bc", "password"); code.id = "bc";
  const go = el("button", "Create owner and sign in");
  go.id = "bgo"; go.type = "button";
  const row = el("div", null, "row form-actions"); row.append(go);
  box.append(el("h3", "First run: create the owner"),
    el("p", "No owner yet. Enter the one-time code from the " +
      "server console (shown in-app on Android). " +
      "Restarting the server replaces it."),
    lab("bn", "Owner name"), name,
    lab("bc", "Bootstrap code"), code, row);
  $("signin").append(box);
  go.onclick = async () => {
    const owner = name.value.trim(), presented = code.value.trim();
    if (!owner || !presented)
      return fieldError(owner ? code : name,
        "Name and console code required.");
    try {
      const r = await fetch("/api/register_agent", {method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({args: {name: owner,
          bootstrap_code: presented}})});
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.error || r.status);
      localStorage.setItem(tokenKey, d.token);
      document.body?.classList?.remove("signed-out");
      code.value = ""; name.value = ""; box.remove();
      document.dispatchEvent(new Event("anfroom-signed-in"));
      setStatus("Owner created.");
      await load().catch(() =>
        setStatus("Owner created; reload to finish loading."));
    } catch (e) { fieldError(code, e.message); }
  };
})();
