"use strict";
/* Side-nav behaviour, lazy with nav.css on first non-Bar pick.
   Drawer modes close on select/Escape and return focus to the
   Sections toggle; permanent desktop rails stay put. Group map
   mirrors uiShell in app.js (test_nav_varieties asserts parity). */
(function () {
  const groups={overview:["hero-h","live-board-h","views-h","signin-h","as-h","activity-h","replay-h","needs-h","flight-h","blocked-h","done-h"],
    work:["decisions-h","control-room-h","partner-runs-h","portable-h","intake-h","workflow-h","work-h","board-h","routines-h","ack-tracker-h","tw-h","la-h","tip-h","notifications-h","retention-h"],
    partners:["presence-h","offline-h","seats-h","integrations-h"],
    code:["lanes-h","gate-h"],
    more:["reel-h","teachback-h","automation-h","bots-h","catalogue-h","folderlib-h","listing-h","moderation-h","optimizer-h","doctor-h","desk-h","update-h","bridge-h","fleet-h","stop-h","harness-h","toolbox-h","security-desk-h","agent-guard-h","self-improve-h","app-shelf-h","free-shelf-h","key-shield-h","seven-layers-h","stack-desk-h","drift-gates-h","paved-paths-h","fresh-probe-h","factory-dispatch-h","picture-h"]};
  const tog = document.getElementById("nav-toggle");
  const rail = document.getElementById("rail");
  function closeNav(refocus) {
    const drawer = document.body.dataset.nav === "overlay" ||
      matchMedia("(max-width:820px)").matches;
    if (!drawer) return;
    const hadFocus = refocus ||
      (rail && rail.contains(document.activeElement));
    document.body.classList.remove("nav-open");
    if (tog) tog.setAttribute("aria-expanded", "false");
    if (hadFocus && tog) tog.focus();
  }
  if (tog) tog.addEventListener("click", () => {
    const open = document.body.classList.toggle("nav-open");
    tog.setAttribute("aria-expanded", String(open));
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeNav(false);
  });
  document.addEventListener("click", (e) => {
    if (!document.body.classList.contains("nav-open")) return;
    if (rail.contains(e.target) || (tog && tog.contains(e.target)))
      return;
    closeNav(false);
  });
  rail.querySelectorAll("button").forEach((b) =>
    b.addEventListener("click", () => closeNav(true)));
  function fillRailSub(group) {
    const box = document.getElementById("rail-sub");
    if (!box) return;
    box.replaceChildren();
    (groups[group] || []).forEach((id) => {
      const h = document.getElementById(id);
      if (!h) return;
      const a = document.createElement("a");
      a.href = "#" + id;
      a.textContent = h.textContent.trim();
      a.addEventListener("click", (e) => {
        e.preventDefault();
        if (window.showGroup) window.showGroup(group);
        closeNav(true);
        history.pushState(null, "", "#" + id);
        h.tabIndex = -1;
        h.focus({preventScroll: true});
        h.scrollIntoView({behavior: matchMedia(
          "(prefers-reduced-motion: reduce)").matches ?
          "auto" : "smooth"});
      });
      box.append(a);
    });
    const active = rail.querySelector(
      'button[data-group="' + group + '"]');
    if (active) active.after(box);
    const expandable = ["accordion", "two-level"].includes(
      document.body.dataset.nav);
    rail.querySelectorAll("button").forEach((b) => {
      if (expandable) {
        b.setAttribute("aria-controls", "rail-sub");
        b.setAttribute("aria-expanded", String(b === active));
      } else {
        b.removeAttribute("aria-controls");
        b.removeAttribute("aria-expanded");
      }
    });
  }
  const fillPressed = () => {
    const pressed = rail.querySelector('[aria-pressed="true"]');
    fillRailSub(pressed ? pressed.dataset.group : "overview");
  };
  new MutationObserver(fillPressed).observe(rail,
    {attributes: true, subtree: true,
      attributeFilter: ["aria-pressed"]});
  new MutationObserver(fillPressed).observe(document.body,
    {attributes: true, attributeFilter: ["data-nav"]});
  fillPressed();
})();
