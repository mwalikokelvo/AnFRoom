"use strict";
/* Bridge Desk, lazy on first More open. Preview/planner only: opens no
   database, writes nothing; export downloads the checklist markdown.
   Checklist toggles are buttons (aria-pressed), labelled by their text. */
(function bridgeDesk() {
  const host = $("br-app");
  if (!host || host.firstChild) return;
  const note = el("p", "Paste a legacy schema or evidence JSON; preview "
    + "the typed contract (read-only, sensitive columns excluded); export "
    + "the gated-write checklist. Planner only — the bridge itself runs "
    + "in the bridge-builder tool, writes gated by approval + token + "
    + "backup + receipt.");
  const schemaLabel = el("label", "Schema / evidence");
  schemaLabel.htmlFor = "br-s";
  const schema = el("textarea");
  schema.id = "br-s";
  schema.rows = 6;
  const previewBtn = el("button", "Preview contract");
  previewBtn.type = "button";
  const tableLabel = el("label", "Table");
  tableLabel.htmlFor = "br-t";
  const table = el("input");
  table.id = "br-t";
  table.type = "text";
  const opLabel = el("label", "Op");
  opLabel.htmlFor = "br-o";
  const op = el("select");
  op.id = "br-o";
  ["insert", "update", "delete"].forEach((name) => {
    const option = el("option", name);
    option.value = name;
    op.append(option);
  });
  const exportBtn = el("button", "Export checklist");
  exportBtn.type = "button";
  const row = el("div", "", "row");
  row.append(previewBtn, tableLabel, table, opLabel, op, exportBtn);
  const out = el("pre", "", "meta");
  const checklist = el("div");
  host.append(note, schemaLabel, schema, row, out, checklist);

  previewBtn.addEventListener("click", async () => {
    try {
      const p = await api("bridge_preview", {schema_text: schema.value});
      const names = Object.keys(p.tables);
      out.textContent = "Read-only contract: " + names.join(", ")
        + " | sensitive excluded: "
        + (p.sensitive_columns.join(", ") || "none")
        + " | relations: " + p.relations.map(
            (r) => r.from + "->" + r.to + " (" + r.confidence + ")")
            .join("; ");
      table.value = names.find((n) => p.tables[n].kind === "table") || "";
      const c = await api("bridge_checklist", {schema_text: schema.value,
        table: table.value, op: op.value, checked: []});
      checklist.replaceChildren(...c.items.map((item) => {
        const b = el("button", "☐ " + item.label, "secondary");
        b.type = "button";
        b.dataset.item = item.id;
        b.setAttribute("aria-pressed", "false");
        b.addEventListener("click", () => {
          const on = b.getAttribute("aria-pressed") !== "true";
          b.setAttribute("aria-pressed", String(on));
          b.textContent = (on ? "☑ " : "☐ ") + item.label;
        });
        const itemRow = el("div", "", "row");
        itemRow.append(b);
        return itemRow;
      }));
    } catch (e) { out.textContent = "Bridge Desk: " + e.message; }
  });

  exportBtn.addEventListener("click", async () => {
    try {
      const checked = [...checklist.querySelectorAll(
        'button[aria-pressed="true"]')].map((b) => b.dataset.item);
      const r = await api("bridge_export", {schema_text: schema.value,
        table: table.value, op: op.value, checked});
      const a = el("a");
      a.href = URL.createObjectURL(new Blob([r.markdown],
        {type: "text/markdown"}));
      a.download = r.filename;
      a.click();
      URL.revokeObjectURL(a.href);
      out.textContent = "Exported " + r.filename + " — "
        + (r.ready ? "READY" : "NOT READY (missing named in file)");
    } catch (e) { out.textContent = "Bridge Desk: " + e.message; }
  });
})();
