"use strict";
// Portable context: export/import actually run through dispatch and
// return receipts. textContent only; bundle text is data, not HTML.
function buildPortable() {
  const box = document.getElementById("portable-app");
  if (!box || document.getElementById("portable-export")) return;
  const roomLabel = el("label", "Room name");
  roomLabel.htmlFor = "portable-room";
  const room = document.createElement("input");
  room.id = "portable-room"; room.placeholder = "Room name";
  room.autocomplete = "off";
  const row = el("div", "", "row");
  const exp = el("button", "Export bundle"); exp.id = "portable-export";
  exp.type = "button";
  const list = el("button", "List records", "secondary");
  list.type = "button";
  const fileLabel = el("label", "Import a bundle file");
  fileLabel.htmlFor = "portable-file";
  const file = document.createElement("input");
  file.type = "file"; file.accept = ".json,application/json";
  file.id = "portable-file";
  const out = el("pre", ""); out.id = "portable-out";
  row.append(exp, list);
  box.append(el("p",
    "Carry context between providers: export downloads a bundle " +
    "file with a hash receipt; import stores it here and refuses " +
    "tampered or conflicting records whole. Private records stay " +
    "private. Nothing leaves this machine unless you move the file."),
    roomLabel, room, row, fileLabel, file, out);
  const show = (label, data) => {
    out.textContent = label + "\n" + JSON.stringify(data, null, 2);
  };
  exp.onclick = async () => {
    try {
      const r = await api("portable_export", {room: room.value});
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([r.bundle],
        {type: "application/json"}));
      a.download = "kevoroom-records.json"; a.click();
      URL.revokeObjectURL(a.href);
      show("Exported. Receipt:", r.receipt);
    } catch (e) { show("Export failed:", String(e.message || e)); }
  };
  list.onclick = async () => {
    try {
      show("Records:", await api("portable_list",
        {room: room.value}));
    } catch (e) { show("List failed:", String(e.message || e)); }
  };
  file.onchange = async () => {
    try {
      const text = await file.files[0].text();
      const r = await api("portable_import",
        {room: room.value, bundle: text});
      show("Imported. Receipt:", r.receipt);
    } catch (e) { show("Import refused:", String(e.message || e)); }
  };
}
buildPortable();
