#!/usr/bin/env python3
"""Thumb-test checker gate for the KevoRoom web UI (static half).

Rule (user video, Dec 28 2026): a 24px icon fails the thumb test.
Thumb pad is ~7mm; WCAG 2.2 minimum is 24 CSS px, Apple asks 44pt,
Material asks 48dp (~9mm). So: keep the glyph small, grow the hit
area with padding/min-size to 48px. 44px is the hard floor, labelled
only -- never the target.

This gate fails when:
- any tappable selector declares height/width/min-height/min-width
  under 44px (no cascade excuses: a small declaration is a trap for
  the next edit, so it is removed, not overridden), or
- a tappable declaration lands in 44-47px without an allowlist entry
  naming the reason, or
- the 48px floor rules stop covering a tappable kind, or
- JS sets a small inline size on a control it builds.

Glyphs that are not themselves the target (checkbox/radio box inside
its 48px label, crest, seat initial, dots, spinner) are allowlisted
with reasons and reported, never silently skipped. The runtime half
(real DOM, both widths, dialogs/toolbox revealed, neighbour overlap)
is tools/thumb_audit.mjs; device proof stays UNVERIFIED until the
user's thumb says otherwise.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATIC = ROOT / "kevoroom" / "static"
CSS_FILES = ("styles.css", "motion.css")
FLOOR_PX = 44
TARGET_PX = 48

# (selector substring, property) -> reason the small box is not the target.
ALLOWLIST = {
    ('input[type="checkbox"]', "*"):
        "glyph inside its >=48px label; the label is the hit area",
    ('input[type="radio"]', "*"):
        "glyph inside its >=48px segmented/label; label is the hit area",
    (".segmented input", "*"):
        "radio glyph inside >=48px segmented label",
    ("fieldset input", "*"):
        "checkbox glyph inside >=48px label (label:has rule)",
    ("#ack-forms input", "*"):
        "checkbox glyph; wrapping label carries the >=48px hit area",
    (".sr-only", "*"): "screen-reader only, never tappable",
    (".crest", "*"): "brand glyph inside >=48px .brand link",
    (".seat-initial", "*"): "initial glyph inside >=48px .seat button",
    (".timeline-dot", "*"): "decorative dot, not tappable",
    ("#pill-dot", "*"): "state dot, not tappable",
    (".anf-busy::after", "*"): "spinner glyph inside >=48px button",
    (".anf-result", "*"): "status text, not tappable",
    (".update-progress", "*"): "progress bar, not tappable",
    (".avatar", "*"): "avatar glyph in a card, not a control",
}

TAPPABLE = re.compile(
    r"(^|[\s>+~,(])(button|input|select|textarea|summary|a\[href\]|a(?=[\s.:#\[]|$))"
    r"|\.button-link|\.view-chip|\.view-delete|\.seat(?![-\w])|\.brand"
    r"|\.intake-drop|\.segmented label|label:has|\[role=.?button"
    r"|\.anf-morphed|\.anf-cancel|\.anf-pressable|\.anf-updates-pill"
    r"|#pill button|\.rail button|audio\[controls\]|video\[controls\]"
)
SIZE_PROP = re.compile(
    r"(max-height|max-width|min-height|min-width|height|width)"
    r"\s*:\s*([0-9]*\.?[0-9]+)(px|rem|em)?\b")
# Kinds the 48px floor must keep covering (selector token in some rule
# whose min-height is >=48px, in the shipped CSS).
FLOOR_KINDS = ("button", ".button-link", "a[href]", "input", "select",
               "textarea", "summary", '[role="button"]',
               'label:has(>input[type="checkbox"])', ".segmented label",
               ".intake-drop")
WIDTH_KINDS = ("button", ".button-link", '[role="button"]', "a[href]")
JS_SMALL = re.compile(
    r"style\.(height|width|minHeight|minWidth)\s*=\s*[\"']"
    r"([0-9]*\.?[0-9]+)(px|rem)[\"']")


def _rules(css):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        sel = sel.strip()
        if sel.startswith("@") or sel in ("from", "to") or "%" in sel:
            continue
        yield sel, body


def _px(value, unit):
    return float(value) * (16.0 if unit in ("rem", "em") else 1.0)


def _allow_reason(selector, prop):
    for (needle, aprop), reason in ALLOWLIST.items():
        if needle in selector and aprop in ("*", prop):
            return reason
    return None


def audit_css(css_by_name):
    """Return (failures, reported) lists of strings."""
    failures, reported = [], []
    floor_covered = set()
    for name, css in css_by_name.items():
        for sel, body in _rules(css):
            for part in sel.split(","):
                part = part.strip()
                for prop, value, unit in SIZE_PROP.findall(body):
                    if not unit and float(value) != 0:
                        continue
                    px = _px(value, unit or "px")
                    if prop in ("min-height", "min-width") \
                            and px >= TARGET_PX:
                        for kind in FLOOR_KINDS + WIDTH_KINDS:
                            if part == kind or \
                                    part.startswith(kind + ":not"):
                                floor_covered.add((prop, kind))
                    tappable = TAPPABLE.search(part) or \
                        "cursor:pointer" in body.replace(" ", "") or \
                        re.search(r"\.(btn|button|chip|toggle|close|tab)"
                                  r"[-_\w]*", part)
                    if px >= TARGET_PX or not tappable:
                        continue
                    reason = _allow_reason(part, prop)
                    where = f"{name}: {part} {{{prop}:{value}{unit or ''}}}"
                    if reason:
                        reported.append(f"allowlisted {px:g}px {where} -- {reason}")
                    elif px < FLOOR_PX:
                        failures.append(
                            f"under {FLOOR_PX}px floor: {px:g}px {where}")
                    else:
                        failures.append(
                            f"{px:g}px is 44-47 (floor, not target) with no "
                            f"allowlist reason: {where}")
    for kind in FLOOR_KINDS:
        if ("min-height", kind) not in floor_covered:
            failures.append(f"48px floor no longer covers {kind} height")
    for kind in WIDTH_KINDS:
        if ("min-width", kind) not in floor_covered:
            failures.append(f"48px floor no longer covers {kind} width")
    return failures, reported


def audit_js(js_by_name):
    failures = []
    for name, js in js_by_name.items():
        for prop, value, unit in JS_SMALL.findall(js):
            px = _px(value, unit)
            if px < TARGET_PX:
                failures.append(
                    f"{name}: inline style.{prop}={value}{unit} "
                    f"({px:g}px) shrinks a built control under 48px")
    return failures


def audit(root=ROOT):
    static = pathlib.Path(root) / "kevoroom" / "static"
    css = {n: (static / n).read_text(encoding="utf-8")
           for n in CSS_FILES if (static / n).exists()}
    js = {p.name: p.read_text(encoding="utf-8")
          for p in sorted(static.glob("*.js"))}
    failures, reported = audit_css(css)
    failures += audit_js(js)
    return failures, reported


def main(argv=None):
    failures, reported = audit()
    for line in reported:
        print("REPORT", line)
    for line in failures:
        print("FAIL", line)
    print(f"thumb_check: {len(failures)} failure(s), "
          f"{len(reported)} allowlisted small glyph(s) reported; "
          f"target {TARGET_PX}px, floor {FLOOR_PX}px")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
