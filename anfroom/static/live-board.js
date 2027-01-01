"use strict";
/* Live board: one-glance status map over the owner dashboard
   payload only (counts, activity, presence). No invented numbers.
   Denominators, stated in the UI fold: KPI/bar counts are the
   dashboard totals (same as the hero chips, partner rows
   included); dots are task/decision rows from the up-to-100
   urgency-sorted activity rows sent, at most 24 per district.
   Loaded on first signed-in dashboard, never signed-out. */
(function buildLiveBoard() {
  const NS = "http://www.w3.org/2000/svg";
  const STATES = [
    ["waiting", "Waiting", "#f5d67b", "needs-h"],
    ["working", "Working", "#5eead4", "flight-h"],
    ["blocked", "Blocked", "#fb7185", "blocked-h"],
    ["done", "Done shown", "#9fb8ad", "done-h"]];
  const DOT_CAP = 24, PARTNER_CAP = 14;
  const layers = {tasks: true, partners: true, labels: true};
  let zoom = 1, panX = 0, panY = 0, last = null, detailId = null, foldOpen = false;

  const svgEl = (tag, attrs, text) => {
    const n = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, v);
    if (text) n.textContent = text;
    return n;
  };
  const hash = (s) => {
    let h = 2166136261;
    for (const ch of String(s)) { h ^= ch.codePointAt(0); h = Math.imul(h, 16777619); }
    return (h >>> 0) / 4294967295;
  };
  const age = (secs) => {
    secs = Math.max(0, Math.floor(secs || 0));
    if (secs < 60) return secs + "s";
    if (secs < 3600) return Math.floor(secs / 60) + "m";
    if (secs < 86400) return Math.floor(secs / 3600) + "h";
    return Math.floor(secs / 86400) + "d";
  };
  const hourBuckets = (items, now) => {
    const out = new Array(12).fill(0);
    for (const i of items) {
      if (!i.at) continue;
      const h = Math.floor((now - i.at) / 3600);
      if (h >= 0 && h < 12) out[11 - h] += 1;
    }
    return out;
  };
  const partnerState = (p) => p.paused ? "paused" :
    p.stale ? "stale" : p.online ? "online" : "offline";
  globalThis.__liveBoard = {hash, age, hourBuckets, partnerState, STATES};

  const host = document.getElementById("live-board-app");
  if (!host || document.getElementById("lb-map")) return;

  function toggle(label, key) {
    const b = el("button", label, "secondary lb-toggle");
    b.type = "button"; b.dataset.focusKey = "toggle-" + key;
    b.setAttribute("aria-pressed", String(layers[key]));
    b.addEventListener("click", () => {
      layers[key] = !layers[key];
      if (last) render(last);
    });
    return b;
  }
  function zoomBtn(label, fn) {
    const b = el("button", label, "secondary lb-toggle");
    b.type = "button"; b.dataset.focusKey = label;
    b.setAttribute("aria-label", "Map " + label);
    b.addEventListener("click", () => { fn(); if (last) render(last); });
    return b;
  }

  function map(d, rowsAll, focusKey) {
    const W = 720, H = 432, pad = 14, gap = 12;
    const dw = (W - pad * 2 - gap) / 2, dh = (H - 46 - pad - gap) / 2;
    const vw = W / zoom, vh = H / zoom;
    panX = Math.max(0, Math.min(W - vw, panX));
    panY = Math.max(0, Math.min(H - vh, panY));
    const svg = svgEl("svg", {id: "lb-map", viewBox:
      `${panX} ${panY} ${vw} ${vh}`,
      role: "group",
      "aria-label": "Status map: dots are task and decision rows"});
    let firstDot = true;
    STATES.forEach(([state, label, color], idx) => {
      const x = pad + (idx % 2) * (dw + gap);
      const y = pad + Math.floor(idx / 2) * (dh + gap);
      svg.append(svgEl("rect", {x, y, width: dw, height: dh, rx: 18,
        fill: color, "fill-opacity": "0.07", stroke: color,
        "stroke-opacity": "0.45"}));
      for (let g = 1; g < 4; g++) {
        svg.append(svgEl("line", {x1: x + dw * g / 4, y1: y + 8,
          x2: x + dw * g / 4, y2: y + dh - 8, stroke: color,
          "stroke-opacity": "0.12"}));
        svg.append(svgEl("line", {x1: x + 8, y1: y + dh * g / 4,
          x2: x + dw - 8, y2: y + dh * g / 4, stroke: color,
          "stroke-opacity": "0.12"}));
      }
      const rows = rowsAll.filter((i) => i.state === state);
      if (layers.labels) {
        svg.append(svgEl("text", {x: x + 16, y: y + 30, fill: color,
          "font-size": "17", "font-weight": "800"}, label));
        svg.append(svgEl("text", {x: x + dw - 16, y: y + 30, fill: color,
          "font-size": "17", "font-weight": "800", "text-anchor": "end"},
          rows.length > DOT_CAP ? DOT_CAP + "+" : String(rows.length)));
      }
      if (layers.tasks) rows.slice(0, DOT_CAP).forEach((i) => {
        const cx = x + 30 + hash(i.id + "x") * (dw - 60);
        const cy = y + 56 + hash(i.id + "y") * (dh - 86);
        svg.append(svgEl("circle", {cx, cy, r: 8, fill: color,
          "aria-hidden": "true"}));
        const hit = svgEl("circle", {cx, cy, r: 27, fill: "transparent",
          tabindex: firstDot && !(focusKey || "").startsWith("dot-") ? "0" : "-1", role: "button",
          "data-focus-key": "dot-" + i.id,
          "aria-label": `${i.title}, ${label}, ${age(i.age_seconds)} old`});
        hit.dataset.focusKey = "dot-" + i.id;
        firstDot = false;
        const pick = () => { detailId = i.id; if (last) render(last); };
        hit.addEventListener("click", pick);
        hit.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault(); pick(); return;
          }
          if (!e.key.startsWith("Arrow")) return;
          e.preventDefault();
          const dots = [...svg.querySelectorAll('circle[role="button"]')];
          const at = dots.indexOf(hit);
          const step = (e.key === "ArrowRight" || e.key === "ArrowDown") ? 1 : -1;
          const next = dots[(at + step + dots.length) % dots.length];
          if (next) { hit.setAttribute("tabindex", "-1");
            next.setAttribute("tabindex", "0"); next.focus(); }
        });
        hit.append(svgEl("title", {}, i.title));
        svg.append(hit);
      });
    });
    if (layers.partners) {
      const people = partners(d);
      people.slice(0, PARTNER_CAP).forEach((p, idx) => {
        const span = Math.max(1, Math.min(people.length, PARTNER_CAP) - 1);
        const cx = pad + 24 + idx * ((W - pad * 2 - 48) / span);
        const state = partnerState(p);
        const ring = {online: "#5eead4", stale: "#f5d67b",
          paused: "#fb7185", offline: "#9fb8ad"}[state];
        const g = svgEl("g", {role: "img",
          "aria-label": p.name + ", " + state});
        g.append(svgEl("title", {}, p.name + " · " + state));
        g.append(svgEl("circle", {cx, cy: H - 18, r: 11, fill: "#04110f",
          stroke: ring, "stroke-width": "2.5"}));
        g.append(svgEl("text", {x: cx, y: H - 14, fill: ring,
          "font-size": "10", "font-weight": "800", "text-anchor": "middle"},
          (p.name || "?").slice(0, 2).toUpperCase()));
        svg.append(g);
      });
    }
    if (zoom > 1) {
      svg.style.cursor = "grab";
      svg.style.touchAction = "none";
      let drag = null;
      // gesture-alternative: Zoom out button shows the whole map
      svg.addEventListener("pointerdown", (e) => {
        drag = {x: e.clientX, y: e.clientY, panX, panY};
        svg.setPointerCapture(e.pointerId);
      });
      svg.addEventListener("pointermove", (e) => {
        if (!drag) return;
        const scale = vw / svg.getBoundingClientRect().width;
        panX = drag.panX - (e.clientX - drag.x) * scale;
        panY = drag.panY - (e.clientY - drag.y) * scale;
        panX = Math.max(0, Math.min(W - vw, panX));
        panY = Math.max(0, Math.min(H - vh, panY));
        svg.setAttribute("viewBox", `${panX} ${panY} ${vw} ${vh}`);
      });
      const end = () => { drag = null; };
      // gesture-alternative: Zoom out button shows the whole map
      svg.addEventListener("pointerup", end);
      svg.addEventListener("pointercancel", end);
    }
    const wrap = el("div", "", "lb-mapwrap");
    wrap.append(svg);
    return wrap;
  }
  const partners = (d) => (d.presence || [])
    .filter((p) => !p.revoked && p.role !== "owner");

  function render(d) {
    last = d;
    const focusKey = document.activeElement?.dataset?.focusKey;
    const c = d.counts || {};
    const needs = (c.decisions || 0) + (c.needs_tasks || 0);
    const people = partners(d);
    const online = people.filter((p) => partnerState(p) === "online").length;
    const rowsAll = (d.activity || []).filter((i) => i.kind !== "agent");
    const meta = document.getElementById("live-board-meta");
    if (meta) meta.textContent =
      (d.global_paused ? "Paused · " : "Live · ") + "updated " +
      new Date(d.generated_at * 1000).toLocaleTimeString() +
      " · refreshes every 15s";
    host.replaceChildren();

    const kpis = el("div", "", "lb-kpis");
    [["Needs you", needs, "#f5d67b"],
     ["Working", c.activity_working || 0, "#5eead4"],
     ["Blocked", c.activity_blocked || 0, "#fb7185"],
     ["Done today", c.done_today || 0, "#9fb8ad"],
     ["Partners online", online + "/" + people.length, "#5eead4"]]
      .forEach(([label, value, color]) => {
        const card = el("div", "", "lb-kpi");
        const big = el("strong", String(value));
        big.style.color = color;
        card.append(big, el("span", label, "meta"));
        kpis.append(card);
      });
    host.append(kpis);

    const bar = el("div", "", "lb-bar");
    bar.setAttribute("role", "img");
    bar.setAttribute("aria-label", STATES.map(([s, label]) =>
      (s === "done" ? "Done" : label) + " " +
      (c["activity_" + s] || 0)).join(", "));
    let total = 0;
    STATES.forEach(([s, label, color]) => {
      const n = c["activity_" + s] || 0;
      total += n;
      if (!n) return;
      const seg = el("span", String(n), "lb-seg");
      seg.style.background = color;
      seg.style.flexGrow = String(n);
      seg.title = (s === "done" ? "Done" : label) + ": " + n;
      bar.append(seg);
    });
    if (!total) bar.append(el("span", "No activity yet", "meta"));
    host.append(bar);

    const tools = el("div", "", "row lb-tools");
    tools.append(toggle("Tasks", "tasks"), toggle("Partners", "partners"),
      toggle("Labels", "labels"),
      zoomBtn("Zoom in", () => { zoom = Math.min(2.5, zoom * 1.25); }),
      zoomBtn("Zoom out", () => { zoom = Math.max(1, zoom / 1.25); if (zoom === 1) { panX = 0; panY = 0; } }));
    host.append(tools, map(d, rowsAll, focusKey));

    const note = el("p", "", "meta");
    const detail = detailId && rowsAll.find((i) => i.id === detailId);
    if (detail) {
      const jump = STATES.find(([s]) => s === detail.state);
      note.textContent = detail.title + " · " + detail.state + " · " +
        [detail.room, detail.agent, age(detail.age_seconds) + " old"]
          .filter(Boolean).join(" · ") + "  ";
      if (jump) {
        const a = el("a", "Open section", "button-link secondary-link");
        a.href = "#" + jump[3];
        a.dataset.focusKey = "detail-jump";
        note.append(a);
      }
    } else {
      if (detailId) detailId = null;
      note.textContent = "Tap a dot for its detail. Dots sit in their " +
        "true state district; position inside it carries no meaning. " +
        "Map scrolls sideways on small screens; drag to pan when zoomed.";
    }
    host.append(note);

    const grid = el("div", "", "lb-grid");
    const hours = el("div", "", "lb-panel");
    hours.append(el("h3", "Activity rows, last 12 hours"));
    const buckets = hourBuckets(rowsAll, d.generated_at);
    const peak = Math.max(1, ...buckets);
    const bars = el("div", "", "lb-hours");
    buckets.forEach((n, idx) => {
      const col = el("div", "", "lb-hour");
      const fill = el("span", "", "lb-hour-fill");
      fill.style.height = (n ? Math.max(8, Math.round(n / peak * 100)) : 0) + "%";
      fill.title = n + " row(s)";
      const when = new Date((d.generated_at - (11 - idx) * 3600) * 1000);
      col.append(fill, el("small", String(when.getHours())));
      bars.append(col);
    });
    hours.append(bars);
    const feed = el("div", "", "lb-panel");
    feed.append(el("h3", "Newest rows sent"));
    const rows = [...rowsAll].sort((a, b) => (b.at || 0) - (a.at || 0)).slice(0, 6);
    if (!rows.length) feed.append(el("p", "Nothing yet. The room is quiet.", "empty"));
    rows.forEach((i) => {
      const row = el("p", "", "lb-feed-row");
      const dot = el("span", "● ");
      dot.style.color = (STATES.find(([s]) => s === i.state) || [])[2] || "";
      row.append(dot, document.createTextNode(
        i.title + " · " + i.state + " · " + age(i.age_seconds)));
      feed.append(row);
    });
    grid.append(hours, feed);
    host.append(grid);

    const fold = document.createElement("details");
    fold.className = "fold";
    fold.open = foldOpen;
    fold.addEventListener("toggle", () => { foldOpen = fold.open; });
    const sum = document.createElement("summary");
    sum.textContent = "How to read this board";
    sum.dataset.focusKey = "fold";
    fold.append(sum, el("p",
      "Real room data only, refreshed with the dashboard. KPI and " +
      "bar counts are the dashboard totals, same as the hero chips, " +
      "partner rows included; Done today is today's total, while " +
      "the Done shown district holds done rows among those sent. " +
      "Dots, hours and feed use task/decision rows from the up to " +
      "100 urgency-sorted activity rows the dashboard sends, so " +
      "recent done rows can be cut when the room is busy; at most " +
      DOT_CAP + " dots per district (count shows " + DOT_CAP +
      "+ beyond that) and " + PARTNER_CAP + " partner markers. " +
      "Partner markers exclude the owner: teal online, gold stale, " +
      "rose paused, grey offline; feed shows the newest 6 rows " +
      "sent. No revenue, riders or delivery " +
      "figures exist in this room, so none are shown.", "meta"));
    host.append(fold);

    if (focusKey) {
      let again = host.querySelector(
        `[data-focus-key="${CSS.escape(focusKey)}"]`);
      if (!again && focusKey.startsWith("dot-"))
        again = host.querySelector('circle[role="button"]');
      if (again) { again.setAttribute("tabindex", "0"); again.focus();
        again.scrollIntoView?.({block: "nearest", inline: "nearest"}); }
    }
  }

  globalThis.renderLiveBoard = render;
  globalThis.clearLiveBoard = () => {
    last = null; detailId = null;
    host.replaceChildren(el("p", "Sign in to load the board.", "empty"));
    const meta = document.getElementById("live-board-meta");
    if (meta) meta.textContent = "Sign in to load the board.";
  };
  if (typeof lastDashboard !== "undefined" && lastDashboard) render(lastDashboard);
  else globalThis.clearLiveBoard();
})();
