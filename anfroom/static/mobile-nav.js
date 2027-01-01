"use strict";
/* Mobile shell: hide the top actions only on a fast downward scroll.
   Hysteresis: hiding needs speed + distance past the top; restoring
   needs a longer deliberate scroll up, reaching near the top, focus
   entering the actions, or scrolling stopping. No animation is added,
   so prefers-reduced-motion needs no special case here. */
(function mobileNav() {
  const bar = document.querySelector(".top-actions");
  if (!bar) return;
  const mq = window.matchMedia("(max-width: 820px)");
  let y = window.scrollY, ay = y, at = Date.now(), up = 0, timer = 0;
  const show = () => { // reset anchor: a jitter down after restore
    document.body.classList.remove("top-actions-hidden"); // must not
    ay = window.scrollY; at = Date.now(); up = 0; }; // re-hide
  const hide = () => {
    if (mq.matches && !bar.contains(document.activeElement)) {
      document.body.classList.add("top-actions-hidden");
    }
  };
  window.addEventListener("scroll", () => {
    const now = Date.now(), ny = window.scrollY, dy = ny - y;
    if (now - at > 160) { ay = ny; at = now; }
    up = dy < 0 ? up - dy : 0;
    if (ny > 240 && ny - ay > 56 && (ny - ay) / Math.max(now - at, 1) > 1) hide();
    if (up > 72 || ny <= 120) show();
    y = ny;
    clearTimeout(timer);
    timer = setTimeout(show, 700);
  }, { passive: true });
  bar.addEventListener("focusin", show);
  if (mq.addEventListener) mq.addEventListener("change", show);
})();
