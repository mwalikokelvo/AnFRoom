"use strict";
/* Comment on the picture: versions with factor tags, notes scoped
   by factor intersection, before/after answers, human-only
   approve/share/post/delete with honest receipts, JSON export. */
(function pictureReview() {
  const host = document.getElementById("picture-app");
  if (!host) return;
  let snap = {versions: [], notes: [], receipts: []};

  function mk(tag, text, cls) {
    const n = document.createElement(tag);
    if (text) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  }
  function field(label, id, placeholder) {
    const wrap = mk("label", label + " ");
    const input = mk("input");
    input.id = id; input.type = "text";
    if (placeholder) input.placeholder = placeholder;
    wrap.append(input);
    return [wrap, input];
  }
  function button(text, fn) {
    const b = mk("button", text, "secondary");
    b.type = "button";
    b.addEventListener("click", fn);
    return b;
  }
  async function act(method, args, ok) {
    try {
      const out = await api(method, args);
      if (ok) ok(out);
      await load();
      return out;
    } catch (e) { setStatus(e.message); return null; }
  }

  function render() {
    host.textContent = "";
    const status = mk("p", snap.versions.length + " version(s) · " +
      snap.notes.length + " note(s) · " + snap.receipts.length +
      " gate receipt(s). Approve / share / post / delete are " +
      "human-only; an agent attempt is blocked with a receipt. "
      + "Local. Device UNVERIFIED.",
      "meta");
    host.append(status);

    const addBox = mk("div", null, "row");
    const [tL, title] = field("Version title", "pr-title",
      "e.g. Opening cut A");
    const [oL, opening] = field("Opening", "pr-opening", "hook");
    const [sL, size] = field("Size", "pr-size", "9:16");
    const [lL, length] = field("Length", "pr-length", "15s");
    addBox.append(tL, oL, sL, lL, button("Add version", () => {
      const factors = {};
      if (opening.value.trim()) factors.opening = opening.value.trim();
      if (size.value.trim()) factors.size = size.value.trim();
      if (length.value.trim()) factors.length = length.value.trim();
      act("picture_version_add",
        {title: title.value, factors},
        () => setStatus("Version added."));
    }));
    host.append(addBox);

    const list = mk("ul");
    for (const v of snap.versions) {
      const li = mk("li");
      const check = mk("input");
      check.type = "checkbox"; check.className = "pr-pick";
      check.value = v.id;
      check.setAttribute("aria-label", "Pick " + v.title +
        " for a note");
      const tags = Object.entries(v.factors)
        .map(([k, val]) => k + "=" + val).join(" · ");
      li.append(check, mk("strong", " " + v.title + " "),
        mk("span", tags + " · " + v.state, "meta"));
      for (const verb of ["approve", "share", "post", "delete"]) {
        li.append(" ", button(verb, () =>
          act("picture_gate", {verb, version_id: v.id}, (out) =>
            setStatus(out.detail))));
      }
      list.append(li);
    }
    host.append(list);

    const noteBox = mk("div", null, "row");
    const [nL, note] = field("Note on picked version(s)", "pr-note",
      "Comment on the picture…");
    noteBox.append(nL, button("Leave note", () => {
      const ids = [...host.querySelectorAll(".pr-pick:checked")]
        .map((c) => c.value);
      act("picture_note_add", {version_ids: ids, body: note.value},
        (out) => setStatus("Note scope: " + out.scope_label));
    }));
    host.append(noteBox);

    const notes = mk("ul");
    for (const n of snap.notes) {
      const li = mk("li");
      li.append(mk("strong", n.body + " "),
        mk("span", "scope: " + n.scope_label + " · applies to " +
          n.applies_to.length + " version(s)", "meta"));
      if (n.answered) {
        li.append(mk("p", "Before: " + n.before, "meta"),
          mk("p", "After: " + n.after, "meta"));
      } else {
        const [bL, before] = field("Before", "pr-before-" + n.id);
        const [aL, after] = field("After", "pr-after-" + n.id);
        li.append(bL, aL, button("Answer note", () =>
          act("picture_note_answer",
            {note_id: n.id, before: before.value,
             after: after.value},
            () => setStatus("Note answered (before/after)."))));
      }
      notes.append(li);
    }
    host.append(notes);

    if (snap.receipts.length) {
      const rec = mk("ul");
      for (const r of snap.receipts) {
        rec.append(mk("li", r.verb + " · " + r.outcome + " · " +
          r.actor_kind + " · " + r.detail, "meta"));
      }
      host.append(mk("h3", "Gate receipts"), rec);
    }

    const exportBox = mk("div", null, "row");
    const out = mk("textarea");
    out.id = "pr-export"; out.rows = 6;
    out.setAttribute("aria-label", "Review JSON export");
    exportBox.append(button("Export review JSON", () =>
      act("picture_export", {}, (res) => {
        out.value = res.json;
        setStatus("Exported " + res.versions + " version(s), " +
          res.notes + " note(s) as JSON.");
      })), out);
    host.append(exportBox);
  }

  async function load() {
    const s = await api("picture_snapshot").catch(() => null);
    if (s) { snap = s; render(); }
  }
  window.loadPictureReview = load;
  load();
})();
