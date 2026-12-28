"use strict";
// Decision board (only what needs the user) + launchpad tracker
// (done-check before pickup, proof before close). textContent only.
(function () {
  const box = document.getElementById("decisions-app");
  // Visible persistent label per control (form_check helper pattern).
  function field(host, id, label, kind, placeholder) {
    const lab = el("label", label); lab.htmlFor = id; host.append(lab);
    const n = document.createElement(kind || "input"); n.id = id;
    n.autocomplete = "off";
    if (placeholder) n.placeholder = placeholder;
    host.append(n); return n;
  }
  if (!box || document.getElementById("dec-room")) return;
  box.replaceChildren();
  // Scope + generation fencing: a response for room A (or from
  // before Forget) must never render into room B / a cleared board.
  let scopeGen = 0;
  const scope = () => ({ room: room.value, gen: scopeGen });
  const stale = (sc) => sc.gen !== scopeGen || sc.room !== room.value;
  globalThis.clearDecisions = () => {
    scopeGen += 1;
    room.value = ""; notice.textContent = ""; out.textContent = "";
    list.replaceChildren();
    const cards = document.getElementById("launch-cards");
    if (cards) cards.replaceChildren();
    document.querySelectorAll("#launchpad-app input, "
      + "#launchpad-app textarea").forEach((n) => { n.value = ""; });
  };
  const roomHost = el("div", "");
  const load = el("button", "Load board"); load.type = "button";
  const notice = el("p", "", "meta"); notice.id = "dec-notice";
  const list = el("div", ""); list.id = "dec-list";
  const out = el("pre", ""); out.id = "dec-out";
  const row = el("div", "", "row"); row.append(load);
  box.append(el("p", "Only decisions waiting on you — answered " +
    "history stays off this board. The wake notice carries a count " +
    "only, never the question, so it is safe on a lock screen."),
    roomHost, row, notice, list, out);
  const room = field(roomHost, "dec-room", "Room name", "input",
    "Room name");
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
    const sc = scope();
    const b = await api("decision_board", {room: sc.room});
    if (stale(sc)) return;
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
        const input = field(card, "dec-answer-" + a.id,
          "Your answer", "input", "Your answer");
        const btn = el("button", "Answer"); btn.type = "button";
        btn.onclick = async () => {
          try {
            const r = await api("decision_answer",
              {ask_id: a.id, answer: input.value});
            show("Recorded: " + r.answer + ".");
            await refresh();
          } catch (e) { show(String(e.message || e)); }
        };
        card.append(btn);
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
  // proof must pass it before close. Release is confirm-click.
  const lp = document.getElementById("launchpad-app");
  if (!lp) return;
  lp.append(el("h3", "Launchpad tracker"),
    el("p", "No pickup without a done-check the room can " +
    "run, no close without proof that passes it. Who took it and " +
    "every failed proof stay on the card."));
  const title = field(lp, "launch-title", "Card title", "input",
    "Card title");
  const kind = field(lp, "launch-kind", "Done-check kind", "select");
  for (const k of ["contains", "not_contains", "sha256",
                   "min_words", "json_has_key", "matches"]) {
    const o = document.createElement("option");
    o.value = k; o.textContent = "done-check: " + k; kind.append(o);
  }
  const expect = field(lp, "launch-expect", "Check expects",
    "input", "Check expects… (text / digest / count / key)");
  const gateFields = {};
  for (const [key, label] of [["outcome", "Gate outcome"],
      ["check", "Gate pass/fail check"],
      ["research", "Gate research (one per line)"],
      ["examples", "Gate examples (one per line)"]]) {
    gateFields[key] = field(lp, "launch-gate-" + key, label,
      "input", label);
  }
  const add = el("button", "Add card"); add.type = "button";
  const cards = el("div", ""); cards.id = "launch-cards";
  lp.append(add, cards);
  add.onclick = async () => {
    try {
      await api("launchpad_create", {room: room.value,
        title: title.value, check_kind: kind.value,
        check_expect: expect.value,
        gate: {outcome: gateFields.outcome.value,
               check: gateFields.check.value,
               research: gateFields.research.value.split("\n")
                 .map((x) => x.trim()).filter(Boolean),
               interview: {status: "clear",
                 note: "entered in the launchpad form"},
               examples: gateFields.examples.value.split("\n")
                 .map((x) => x.trim()).filter(Boolean)}});
      title.value = ""; expect.value = "";
      await refreshCards();
    } catch (e) { show(String(e.message || e)); }
  };
  async function refreshCards() {
    if (!room.value) return;
    const sc = scope();
    const all = await api("launchpad_list", {room: sc.room});
    if (stale(sc)) return;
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
        const proof = field(card, "launch-proof-" + c.id, "Proof",
          "textarea", "Proof the done-check runs against");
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
        const rel = el("button", "Release", "secondary");
        rel.type = "button";
        let armed = false;
        rel.onclick = async () => {
          if (!armed) { armed = true;
            rel.textContent = "Confirm release";
            setTimeout(() => { armed = false;
              rel.textContent = "Release"; }, 4000);
            return; }
          try { await api("launchpad_release", {card_id: c.id});
            await refreshCards(); }
          catch (e) { show(String(e.message || e)); }
        };
        card.append(btn, rel);
      }
      if (c.state === "closed") {
        card.append(el("p", "✓ Closed · proof " +
          (c.proof_sha256 || "").slice(0, 12) + "…"));
      }
      cards.append(card);
    }
  }
})();
