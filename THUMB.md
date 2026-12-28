# Thumb test — hit areas

User video, Dec 28 2026: a 24px icon fails the thumb test. Thumb pad
is ~7mm; WCAG 2.2 minimum is 24 CSS px, Apple asks 44pt, Material
asks 48dp (~9mm). Rule here: keep the glyph/icon small, grow the hit
area with padding/min-size to **48px**, neighbours at least 8px apart
and never overlapping. **44px is the hard floor, labelled only** —
never the target. The Vuesax funnel from the video is not adopted.

## Audit (Dec 28 2026, headless Chromium harness, device UNVERIFIED)

Every tappable in the room — rail/nav, panels, lazy toolbox, forms,
dialogs (drawer + update), icon/ghost buttons, view chips, toggles,
drawer close X, checkboxes/radios (measured through their label,
the real hit area), segmented options, range, file inputs, inline
links, intake drop zone, listening pill — revealed and measured at
1280px and 390px with `tools/thumb_audit.mjs` (after-counts include
the stack-desk/drift-gates panels that landed on main mid-lane and
were re-audited the same way):

| | audited | <48px | <44px |
|---|---|---|---|
| before, desktop 1280 | 345 | 1 (tip-jar inline link, 324x20) | 1 |
| before, mobile 390 | 345 | 1 (same link, 258x44, floor-labelled) | 0 |
| after, desktop 1280 | 370 | 0 | 0 |
| after, mobile 390 | 370 | 0 | 0 |

Also fixed, outside the DOM count: motion.css loaded after
styles.css, so its 44px rules (`.anf-morphed`, `button.anf-pressable`,
`.anf-cancel`, `.anf-updates-pill`) beat the 48px floor — all 48px
now, with `motion_ui`/`design_gate`/`glossary` tokens raised to match
(48 target; gate messages say so). Sub-48 declarations that a later
rule happened to override (ghost 40px, view-delete 35px, rail 42px,
pill buttons 44px, `.seat` min-height:0) were raised in place: a
small declaration is a trap for the next edit, not a style.
Neighbour overlap in the natural state: 0 at both widths. The fixed
listening pill floats over scrolled content by design (body carries
bottom padding so the end of the page clears it); that is labelled
in the audit, not counted as a neighbour clash.

Remaining <48, labelled: checkbox/radio glyphs (24px/20px box inside
a >=48px label row — the label is the hit area) and non-tappable
glyphs (crest, seat initial, dots, spinner, progress). The checker
reports each with its reason; none is silently skipped.

## Gates

- `python3 tools/thumb_check.py` — static gate, wired into
  `tests/test_thumb.py` (with seeded 24px/44px/zero/cap failures
  proving it bites). Fails under 44px, fails 44-47px without an
  allowlist reason, fails if the 48px floor stops covering a
  tappable kind (height or width), fails JS inline shrink.
- `CHROME=/path/to/chrome node tools/thumb_audit.mjs 1280|390
  [--shots DIR]` — runtime DOM audit above; exits non-zero under
  44px, on a bare checkbox/radio, or on neighbour overlap.
  Screenshots carry a harness banner; they are not device proof.
- CSS-first: no page JS added, toolbox stays lazy/deferred, speed
  budgets untouched. `tools/dom_audit.mjs` remains the glass/frame
  audit; its thumb check excludes checkbox/radio and mis-sizes
  mobile, so this audit supersedes that half.
