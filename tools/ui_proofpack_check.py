#!/usr/bin/env python3
"""UI proof-pack checker: functioning QC, not a panel.

Adopted from the Dec 31 2026 video dissection (mobile UI rules,
dashboard fixes, design tips, QC-agent governance). Each rule fails
loudly and names its replacement (correction -> check):

- UIP-001 gesture-only path ban. A swipe / long-press / touch / drag /
  hover handler in anfroom/static must carry a visible alternative
  marker within 6 lines: `gesture-alternative: <what a person taps
  instead, >=12 chars>`. Registration split across lines
  (addEventListener( then the event name) is still a handler.
  A gesture is never the only path (WCAG 2.5.1 / 2.5.7).
  Replacement: add a button/menu equivalent, then name it in
  the marker.
- UIP-002 concentric radius. CSS radius tokens must obey
  inner = outer - gap (clamped >= 0), not inner == outer. Checked
  for --radius/--radius-s (+ --radius-gap) and any
  --radius-outer/--radius-inner/--radius-gap set, including
  calc(var(--radius) - var(--radius-gap)) derivations. Commented
  tokens are not live tokens. No radius pair found at all fails:
  renamed-away tokens must not pass vacuously. Replacement:
  derive the inner token with calc(), do not copy the outer value.
- UIP-003 tap targets >= 44px. Interactive CSS selectors
  (button/input/select/textarea/a/.button-link/[role=button])
  may not declare min-height/min-width below 44px (2.75rem),
  !important or not; checkbox/radio inputs are exempt because
  their label is the target, but only when every interactive
  selector in the list is checkbox/radio. A base interactive
  min-height >= 44px must exist, so the check cannot pass
  vacuously. Replacement: raise the minimum to at least 2.75rem.
- UIP-004 proof-pack manifest governance. Every
  docs/proof-pack/*.json manifest must name a maker and a
  different checker (maker/checker separation), list at least
  one target, and every target's width and height must be
  >= 44 (CSS px). Gesture entries must name their visible
  alternative. A manifest with no targets is a claim without
  evidence and fails, and so does a missing or empty
  docs/proof-pack: manifests=0 is a failure, not a pass.
  Replacement: measure/declare the real targets and name an
  independent checker.

Stdlib only. Exit 1 with one line per problem; exit 0 prints the
counts actually checked (receipt, not just "ok").

Known limits, stated honestly: dynamically registered handlers
(addEventListener with a variable event name) and CSS :hover-only
reveals are not detected; tap-target CSS checks declared minima,
not rendered boxes. The manifest is where rendered/measured
targets belong, and device proof stays UNVERIFIED until a real
screenshot pack supplies them.
"""
import argparse
import json
import re
import sys
from pathlib import Path

GESTURE = re.compile(
    r"addEventListener\s*\(\s*['\"](?:touchstart|touchend|touchmove|"
    r"pointerdown|pointerup|contextmenu|gesturestart|gesturechange|"
    r"dragstart|dragenter|dragleave|dragover|drop|mouseenter|"
    r"mouseover)['\"]"
    r"|\bon(?:touchstart|touchend|touchmove|pointerdown|pointerup|"
    r"contextmenu|dragstart|drop|dragover|mouseenter|mouseover)\s*="
    r"|\b(?:longpress|long-press|onswipe|swipeleft|swiperight)\b",
    re.IGNORECASE)
MARKER = re.compile(r"gesture-alternative:\s*(\S.{11,})$")
INTERACTIVE = re.compile(
    r"(?:^|[\s,>+~])(?:button|input|select|textarea|a)\b"
    r"|\.button-link\b|\[role=[\"']?button[\"']?\]")
EXEMPT_INPUT = re.compile(r"input\[type=[\"']?(?:checkbox|radio)")
LENGTH = re.compile(r"^(-?(?:\d+(?:\.\d+)?|\.\d+))(px|rem|em)$")
TOKEN = re.compile(r"(--[a-z0-9-]+)\s*:\s*([^;{}]+?)(?:;|})")
RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
MIN_PX = 44.0
REM_PX = 16.0


IMPORTANT = re.compile(r"!\s*important\s*$", re.IGNORECASE)
CSS_COMMENT = re.compile(r"/\*.*?\*/", re.S)


def to_px(value):
    # !important changes priority, not size: 20px!important is
    # still a 20px target and must not escape UIP-003.
    m = LENGTH.match(IMPORTANT.sub("", value.strip()).strip())
    if not m:
        return None
    n = float(m.group(1))
    return n if m.group(2) == "px" else n * REM_PX


def check_gestures(root, problems):
    static = root / "anfroom" / "static"
    checked = 0
    if not static.is_dir():
        problems.append("UIP-001 anfroom/static missing; "
                        "nothing to check is a failure, not a pass")
        return checked
    for path in sorted(static.rglob("*")):
        if path.suffix not in (".js", ".html") or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        # Match across the full source: registration split over
        # lines (addEventListener( / "touchstart") is ordinary
        # formatting, not a way out of UIP-001. Map each match
        # offset back to its line for the marker window.
        for match in GESTURE.finditer(text):
            i = text.count("\n", 0, match.start())
            checked += 1
            window = lines[max(0, i - 6):i + 7]
            if not any(MARKER.search(w) for w in window):
                rel = path.relative_to(root).as_posix()
                line = lines[i] if i < len(lines) else ""
                problems.append(
                    f"UIP-001 {rel}:{i + 1} gesture handler without a "
                    f"visible alternative; add a button/menu path and "
                    f"mark it `gesture-alternative: <what to tap>` "
                    f"within 6 lines: {line.strip()[:90]}")
    return checked


def eval_token(name, tokens, seen=()):
    """Resolve a CSS token to px: literal, var(), or calc(a - b)."""
    if name in seen or name not in tokens:
        return None
    raw = IMPORTANT.sub("", tokens[name].strip()).strip()
    px = to_px(raw)
    if px is not None:
        return px
    m = re.fullmatch(r"var\((--[a-z0-9-]+)\)", raw)
    if m:
        return eval_token(m.group(1), tokens, seen + (name,))
    side_pat = r"(var\(--[a-z0-9-]+\)|-?(?:\d+(?:\.\d+)?|\.\d+)(?:px|rem|em))"
    m = re.fullmatch(
        r"calc\(\s*" + side_pat + r"\s*-\s*" + side_pat + r"\s*\)", raw)
    if m:
        def side(s):
            s = s.strip()
            vm = re.fullmatch(r"var\((--[a-z0-9-]+)\)", s)
            if vm:
                return eval_token(vm.group(1), tokens, seen + (name,))
            return to_px(s)
        a, b = side(m.group(1)), side(m.group(2))
        if a is not None and b is not None:
            return a - b
    return None


def check_radius(css_texts, problems):
    tokens = {}
    for text in css_texts.values():
        # A commented token is not a live token: it must neither
        # false-fail the real value nor hide a real violation.
        text = CSS_COMMENT.sub("", text)
        for name, value in TOKEN.findall(text):
            tokens[name] = value  # later definitions win, like CSS
    pairs = [("--radius", "--radius-s", "--radius-gap"),
             ("--radius-outer", "--radius-inner", "--radius-gap")]
    checked = 0
    for outer_n, inner_n, gap_n in pairs:
        if outer_n not in tokens and inner_n not in tokens:
            continue
        checked += 1
        outer = eval_token(outer_n, tokens)
        inner = eval_token(inner_n, tokens)
        gap = eval_token(gap_n, tokens)
        if outer is None or inner is None:
            problems.append(
                f"UIP-002 {outer_n}/{inner_n} present but not "
                f"resolvable to a length; use px/rem or "
                f"calc(var({outer_n}) - var({gap_n}))")
            continue
        if gap is not None:
            want = max(0.0, outer - gap)
            if abs(inner - want) > 0.51:
                problems.append(
                    f"UIP-002 {inner_n}={inner:g}px but inner must "
                    f"equal outer-gap = {outer:g}-{gap:g} = "
                    f"{want:g}px; derive it with "
                    f"calc(var({outer_n}) - var({gap_n}))")
        elif inner >= outer:
            problems.append(
                f"UIP-002 {inner_n}={inner:g}px is not smaller "
                f"than {outer_n}={outer:g}px; concentric corners "
                f"need inner = outer - gap, never inner == outer")
    if checked == 0:
        problems.append(
            "UIP-002 no radius token pair found "
            "(--radius/--radius-s or --radius-outer/--radius-inner); "
            "radius_pairs=0 is a failure, not a pass — renamed-away "
            "tokens must not vacate the concentric-radius check")
    return checked


def split_selectors(selector):
    """Split a selector list on top-level commas only, so commas
    inside [attr="a,b"] or :not(...) do not split a selector."""
    parts, depth, current = [], 0, []
    for ch in selector:
        if ch in "[(":
            depth += 1
        elif ch in "])":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
    parts.append("".join(current))
    return [p.strip() for p in parts if p.strip()]


def check_tap_targets(css_texts, problems):
    checked = 0
    base_ok = False
    for rel, text in css_texts.items():
        text = CSS_COMMENT.sub("", text)
        for selector, body in RULE.findall(text):
            selector = selector.strip()
            # Judge each selector in the list on its own: a
            # checkbox in the list exempts only itself, never a
            # button sharing the rule.
            interactive = [s for s in split_selectors(selector)
                           if INTERACTIVE.search(s)]
            if not interactive:
                continue
            if all(EXEMPT_INPUT.search(s) for s in interactive):
                continue
            for prop in ("min-height", "min-width"):
                for value in re.findall(prop + r"\s*:\s*([^;]+)", body):
                    px = to_px(value)
                    if px is None:
                        continue
                    checked += 1
                    if prop == "min-height" and px >= MIN_PX:
                        base_ok = True
                    if px < MIN_PX:
                        problems.append(
                            f"UIP-003 {rel} `{selector[:60]}` declares "
                            f"{prop}:{value.strip()} = {px:g}px < 44px; "
                            f"raise the tap target to at least 2.75rem")
    if not base_ok:
        problems.append(
            "UIP-003 no interactive selector declares min-height "
            ">= 44px; add a base button/input/select rule at "
            "2.75rem or more so targets are proven, not assumed")
    return checked


def check_manifests(root, problems):
    pack = root / "docs" / "proof-pack"
    checked = 0
    if not pack.is_dir():
        problems.append(
            "UIP-004 docs/proof-pack missing; manifests=0 is a "
            "failure, not a pass — a proof pack with no manifest "
            "is a claim without evidence")
        return checked
    paths = sorted(pack.glob("*.json"))
    if not paths:
        problems.append(
            "UIP-004 docs/proof-pack holds no *.json manifest; "
            "manifests=0 is a failure, not a pass — a proof pack "
            "with no manifest is a claim without evidence")
        return checked
    for path in paths:
        rel = path.relative_to(root).as_posix()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            problems.append(f"UIP-004 {rel} unreadable JSON: {exc}")
            continue
        checked += 1
        maker = str(data.get("maker", "")).strip()
        checker = str(data.get("checker", "")).strip()
        if not maker or not checker:
            problems.append(
                f"UIP-004 {rel} must name both maker and checker; "
                f"an unnamed check is not governance")
        elif maker.lower() == checker.lower():
            problems.append(
                f"UIP-004 {rel} maker and checker are the same "
                f"({maker!r}); the checker must not be the maker")
        targets = data.get("targets")
        if not isinstance(targets, list) or not targets:
            problems.append(
                f"UIP-004 {rel} lists no targets; a proof pack "
                f"without measured/declared targets is a claim "
                f"without evidence")
        else:
            for t in targets:
                name = t.get("name", "?") if isinstance(t, dict) else "?"
                w = t.get("width") if isinstance(t, dict) else None
                h = t.get("height") if isinstance(t, dict) else None
                if not isinstance(w, (int, float)) or \
                        not isinstance(h, (int, float)):
                    problems.append(
                        f"UIP-004 {rel} target {name!r} lacks numeric "
                        f"width/height in CSS px")
                elif w < MIN_PX or h < MIN_PX:
                    problems.append(
                        f"UIP-004 {rel} target {name!r} is {w:g}x{h:g}px "
                        f"< 44px; enlarge the target or drop the claim")
        for g in data.get("gestures", []) or []:
            alt = str(g.get("alternative", "")).strip() \
                if isinstance(g, dict) else ""
            if len(alt) < 12:
                problems.append(
                    f"UIP-004 {rel} gesture "
                    f"{g.get('name', '?') if isinstance(g, dict) else '?'!r} "
                    f"names no visible alternative; a gesture is "
                    f"never the only path")
    return checked


def check(root):
    root = Path(root)
    problems = []
    gestures = check_gestures(root, problems)
    css_texts = {}
    static = root / "anfroom" / "static"
    if static.is_dir():
        for path in sorted(static.rglob("*.css")):
            css_texts[path.relative_to(root).as_posix()] = \
                path.read_text(encoding="utf-8", errors="replace")
    if not css_texts:
        problems.append("UIP-002/003 no CSS under anfroom/static; "
                        "nothing to check is a failure, not a pass")
    radius = check_radius(css_texts, problems)
    targets = check_tap_targets(css_texts, problems)
    manifests = check_manifests(root, problems)
    counts = {"gesture_handlers": gestures, "radius_pairs": radius,
              "tap_target_decls": targets, "manifests": manifests}
    return problems, counts


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=str(
        Path(__file__).resolve().parents[1]))
    args = ap.parse_args(argv)
    problems, counts = check(args.root)
    for p in problems:
        print(p)
    print("ui-proofpack: " + ", ".join(
        f"{k}={v}" for k, v in counts.items()) +
        f", problems={len(problems)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
