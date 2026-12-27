"use strict";
// Decision board (only what needs the user) + launchpad tracker
// (done-check before pickup, proof before close). textContent only.
(function () {
  const box = document.getElementById("decisions-app");
  if (!box || document.getElementById("dec-room")) return;
  const room = document.createElement("input");
  room.id = "dec-room"; room.placeholder = "Room name";
  room.autocomplete = "off";
  const load = el("button", "Load board"); load.type = "button";
  const notice = el("p", "", "meta"); notice.id = "dec-notice";
  const list = el("div", ""); list.id = "dec-list";
  const out = el("pre", ""); out.id = "dec-out";
  const row = el("div", "", "row"); row.append(load);
  box.append(el("p", "Only decisions waiting on you — answered " +
    "history stays off this board. The wake notice carries a count " +
    "only, never the question, so it is safe on a lock screen."),
    room, row, notice, list, out);
  const show = (t) => { out.textContent = t; };
  // Micro-interaction slice: button becomes its own progress while
  // the request runs; reduced-motion users get text, not motion.
  const busy = (btn, label) => {
    const old = btn.textContent, calm =
      matchMedia("(prefers-reduced-motion: reduce)").matches;
    btn.disabled = true;
    btn.textContent = calm ? label : label + " …";
    return () => { btn.disabled = false; btn.textContent = old; };
  };
  async function refresh() {
    const b = await api("decision_board", {room: room.value});
    notice.textContent = b.wake_notice.text;
    list.replaceChildren();
    if (!b.pending.length && !b.escalated.length) {
      list.append(el("p", "Nothing needs you. 🎉"));
    }
    for (const a of b.pending) {
      const card = el("article", "", "card");
      card.append(el("h3", a.question),
        el("p", a.workstream + (a.recommendation ?
          " · Recommended: " + a.recommendation : ""), "meta"));
      const answers = a.options.length ? a.options : null;
      if (answers) {
        for (const opt of answers) {
          const btn = el("button", opt); btn.type = "button";
          btn.onclick = async () => {
            const done = busy(btn, "Recording");
            try {
              const r = await api("decision_answer",
                {ask_id: a.id, answer: opt});
              show("Recorded: " + r.answer +
                ". Nothing was executed — acting on it is separate.");
              await refresh(); await refreshCards();
            } catch (e) { show(String(e.message || e)); }
            done();
          };
          card.append(btn);
        }
      } else {
        const input = document.createElement("input");
        input.placeholder = "Your answer";
        const btn = el("button", "Answer"); btn.type = "button";
        btn.onclick = async () => {
          try {
            const r = await api("decision_answer",
              {ask_id: a.id, answer: input.value});
            show("Recorded: " + r.answer + ".");
            await refresh();
          } catch (e) { show(String(e.message || e)); }
        };
        card.append(input, btn);
      }
      list.append(card);
    }
    for (const e of b.escalated) {
      list.append(el("p", "⚠ Review escalated: " + e.workstream +
        " (epoch " + e.epoch + ") — clear it after a fresh look."));
    }
  }
  load.onclick = async () => {
    const done = busy(load, "Loading");
    try { await refresh(); await refreshCards(); }
    catch (e) { show(String(e.message || e)); }
    done();
  };

  // Launchpad: card needs a runnable done-check before pickup;
  // proof must pass it before close. Release is hold-to-confirm.
  const lp = document.getElementById("launchpad-app");
  if (!lp) return;
  const title = document.createElement("input");
  title.placeholder = "Card title";
  const kind = document.createElement("select");
  for (const k of ["contains", "not_contains", "sha256",
                   "min_words", "json_has_key", "matches"]) {
    const o = document.createElement("option");
    o.value = k; o.textContent = "done-check: " + k; kind.append(o);
  }
  const expect = document.createElement("input");
  expect.placeholder = "Check expects… (text / digest / count / key)";
  const add = el("button", "Add card"); add.type = "button";
  const cards = el("div", ""); cards.id = "lp-cards";
  lp.append(el("p", "No pickup without a done-check the room can " +
    "run, no close without proof that passes it. Who took it and " +
    "every failed proof stay on the card."),
    title, kind, expect, add, cards);
  add.onclick = async () => {
    try {
      await api("launchpad_create", {room: room.value,
        title: title.value, check_kind: kind.value,
        check_expect: expect.value});
      title.value = ""; expect.value = "";
      await refreshCards();
    } catch (e) { show(String(e.message || e)); }
  };
  async function refreshCards() {
    if (!room.value) return;
    const all = await api("launchpad_list", {room: room.value});
    cards.replaceChildren();
    if (!all.length) cards.append(el("p", "No launchpad cards yet."));
    for (const c of all) {
      const card = el("article", "", "card");
      card.append(el("h3", c.title), el("p",
        c.state + (c.taker_name ? " · taker: " + c.taker_name : "") +
        " · check: " + c.done_check.kind + " " +
        c.done_check.expect + " · attempts: " + c.attempts, "meta"));
      if (c.state === "open") {
        const btn = el("button", "Pick up"); btn.type = "button";
        btn.onclick = async () => {
          try { await api("launchpad_pickup", {card_id: c.id});
            await refreshCards(); }
          catch (e) { show(String(e.message || e)); }
        };
        card.append(btn);
      }
      if (c.state === "taken") {
        const proof = document.createElement("textarea");
        proof.placeholder = "Proof the done-check runs against";
        const btn = el("button", "Submit proof"); btn.type = "button";
        btn.onclick = async () => {
          const done = busy(btn, "Running check");
          try {
            const r = await api("launchpad_proof",
              {card_id: c.id, proof: proof.value});
            show(r.receipt); await refreshCards();
          } catch (e) { show(String(e.message || e)); }
          done();
        };
        const rel = el("button", "Hold to release", "secondary");
        rel.type = "button";
        let timer = null;
        const start = () => { timer = setTimeout(async () => {
          try { await api("launchpad_release", {card_id: c.id});
            await refreshCards(); }
          catch (e) { show(String(e.message || e)); }
        }, 900); };
        const stop = () => clearTimeout(timer);
        rel.addEventListener("pointerdown", start);
        rel.addEventListener("pointerup", stop);
        rel.addEventListener("pointerleave", stop);
        card.append(proof, btn, rel);
      }
      if (c.state === "closed") {
        card.append(el("p", "✓ Closed · proof " +
          (c.proof_sha256 || "").slice(0, 12) + "…"));
      }
      cards.append(card);
    }
  }
})();
