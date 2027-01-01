#!/usr/bin/env python3
"""Mobile form UX checker for the AnFRoom web UI.

Rules (never regress):
- Every control has a visible, persistent label. Placeholder-only and
  aria-label-only are violations; the label stays while typing.
- Input text is at least 16px (smaller makes iOS zoom on focus).
- Date of birth is a number-pad mask (MM/DD/YYYY) with an age echo,
  never a calendar picker (type="date").
- Choice groups are segmented toggles, never tiny bare radios.
- Save sits in a thumb-pinned action bar on mobile.
- Errors are plain text directly under the box (.field-error +
  aria-invalid), not only a distant status line.

Counts every control: static HTML plus JS-built fields (labelled
helpers, the ACK form table, and direct createElement controls).
A hidden file picker is the one exemption: its visible drop zone /
button is the label a person taps.
"""
import pathlib
import re
import sys
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATIC = ROOT / "anfroom" / "static"
# Files with a labelled-field helper; every other JS file builds its
# controls one-by-one and is audited control-by-control below.
HELPERS = {"app.js", "partner-runs.js", "workflow-files.js",
           "listing-pack.js", "key-shield.js", "seven-layers.js",
           "stack-desk.js", "drift-gates.js", "decisions.js",
           "control-room.js", "fleet-board.js", "ack-forms.js",
           "folderlib.js"}


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.controls = []
        self.labels = {}       # for -> class
        self.save_buttons = []  # (text, classes, ancestor classes)
        self._button = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        ancestors = [x[1].get("class", "") for x in self.stack]
        if tag == "label" and a.get("for"):
            self.labels[a["for"]] = a.get("class", "")
        if tag in ("input", "textarea", "select"):
            self.controls.append({
                **a, "tag": tag, "line": self.getpos()[0],
                "wrapped": any(t == "label" for t, _ in self.stack),
                "segmented": any("segmented" in c.split()
                                 for c in ancestors),
            })
        if tag == "button":
            self._button = {"text": "", "class": a.get("class", ""),
                            "ancestors": ancestors}
        self.stack.append((tag, a))

    def handle_data(self, data):
        if self._button is not None:
            self._button["text"] += data

    def handle_endtag(self, tag):
        if tag == "button" and self._button is not None:
            if self._button["text"].strip().lower().startswith("save"):
                self.save_buttons.append(self._button)
            self._button = None
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break


def _read(static, name):
    path = static / name
    return path.read_text(encoding="utf-8") if path.exists() else ""


def audit(root=ROOT):
    static = pathlib.Path(root) / "anfroom" / "static"
    problems = []
    counts = {}

    # ---- static HTML -------------------------------------------------
    page = Page()
    page.feed(_read(static, "index.html"))
    counts["static"] = len(page.controls)
    for c in page.controls:
        if "hidden" in c or c.get("type") == "hidden":
            continue
        label_class = page.labels.get(c.get("id"))
        visible = c["wrapped"] or (
            label_class is not None and "sr-only" not in label_class.split())
        if not visible:
            problems.append(
                f"index.html:{c['line']} {c['tag']}#{c.get('id')} has no "
                "visible persistent label (placeholder/aria-only)")
        if c.get("type") == "radio" and not c["segmented"]:
            problems.append(
                f"index.html:{c['line']} radio#{c.get('id')} is not in a "
                ".segmented toggle")
        _check_dob(c, f"index.html:{c['line']}", problems)
    for btn in page.save_buttons:
        pinned = "save-pinned" in btn["class"].split() or any(
            "form-actions" in c.split() for c in btn["ancestors"])
        if not pinned:
            problems.append(
                f"index.html Save button {btn['text'].strip()!r} is not "
                "in .form-actions / .save-pinned (thumb-pinned on mobile)")

    # ---- JS-built controls -------------------------------------------
    js = {p.name: p.read_text(encoding="utf-8")
          for p in sorted(static.glob("*.js"))}
    app = js.get("app.js", "")
    ack_src = js.get("ack-forms.js", "")
    ack = ack_src[ack_src.index("const ACK_FORMS"):ack_src.index(
        "];", ack_src.index("const ACK_FORMS"))] \
        if "const ACK_FORMS" in ack_src else ""
    counts["ack-forms"] = len(re.findall(r'\["ack-', ack))
    counts["listing-pack"] = len(re.findall(
        r'lpField\(box', js.get("listing-pack.js", ""))) - 1  # definition
    # folderlib (#182): flField calls (folder path/name/purpose +
    # filled prompt) + the per-swap-in input, wrapped in its label
    # (pinned below); repeats inherit the visible label.
    counts["folderlib"] = len(re.findall(
        r'flField\(box', js.get("folderlib.js", ""))) - 1 + 1
    if "label.append(input)" not in js.get("folderlib.js", ""):
        problems.append(
            "folderlib.js swap-in input lost its wrapping visible "
            "label (label.append(input))")
    counts["partner-runs"] = len(re.findall(
        r'= field\(', js.get("partner-runs.js", "")))
    # workflow: field() calls + the owner-approval checkbox
    counts["workflow"] = len(re.findall(
        r'= field\(', js.get("workflow-files.js", ""))) + 1
    counts["key-shield"] = len(re.findall(
        r'= field\(', js.get("key-shield.js", "")))
    # seven-layers: field() calls + the chats textarea
    counts["seven-layers"] = len(re.findall(
        r'= field\(', js.get("seven-layers.js", ""))) + 1
    # stack-desk: field()/check() calls; drift-gates: opinion inputs
    counts["stack-desk"] = len(re.findall(
        r'= (?:field|check)\(', js.get("stack-desk.js", "")))
    counts["drift-gates"] = 1
    # decisions: field() calls (room/answer/title/kind/expect/gate/proof)
    counts["decisions"] = len(re.findall(r"\bfield\(", js.get("decisions.js", ""))) - 1
    # control-room: labelled sites (field/select helpers + per-file
    # include checkbox). Per-session/per-file controls repeat at
    # runtime from these sites; every site must create its visible
    # label (checked below), so repeats inherit the label.
    counts["control-room"] = len(re.findall(
        r"= (?:field|select)\(", js.get("control-room.js", ""))) + 1
    # fleet-board: field() calls (thread/project/kind/mode/target/
    # access/needs-data) + the registry textarea (own visible label).
    counts["fleet-board"] = len(re.findall(
        r'field\("', js.get("fleet-board.js", ""))) + 1
    if "lab.htmlFor = toggle.id" not in js.get("control-room.js", ""):
        problems.append(
            "control-room.js per-file include checkbox lost its "
            "visible label (lab.htmlFor = toggle.id)")
    for name in sorted(set(js) - HELPERS):
        text = js[name]
        direct = len(re.findall(
            r'(?:createElement|el)\("(?:input|textarea|select)"', text))
        counts[name] = direct
        # Only a hidden file picker is exempt (its drop zone is the
        # visible label); hiding any other control still needs a label.
        hidden = 1 if re.search(
            r'type\s*=\s*"file"[\s\S]{0,200}?\.hidden\s*=\s*true',
            text) else 0
        labels = re.findall(r'htmlFor\s*=\s*"([^"]+)"', text)
        labels += re.findall(r'\blab\("([^"]+)"\s*,', text)
        ids = set(re.findall(r'\.id\s*=\s*"([^"]+)"', text))
        for target in labels:
            if target not in ids:
                problems.append(
                    f"{name} label htmlFor={target!r} matches no control id")
        if len(labels) < direct - hidden:
            problems.append(
                f"{name} builds {direct} controls but only "
                f"{len(labels)} visible labels (+{hidden} hidden exempt); "
                "placeholder/aria-only is a violation")
    # Direct control creation outside the labelled helpers / DIRECT
    # files would escape the count above; pin the known sites.
    for name, known in (("app.js", 0), ("ack-forms.js", 1), ("partner-runs.js", 1),
                        ("workflow-files.js", 3), ("listing-pack.js", 0),
                        ("key-shield.js", 1),
                        ("seven-layers.js", 2),
                        ("stack-desk.js", 2),
                        ("drift-gates.js", 1), ("decisions.js", 0),
                        # control-room: field + select helpers +
                        # per-file include checkbox (visible label
                        # verified above, outside the summary)
                        ("control-room.js", 3),
                        # fleet-board: text + select helpers +
                        # registry textarea + needs-data checkbox,
                        # each labelled via field()/registry label
                        ("fleet-board.js", 4),
                        # folderlib: per-swap-in input only; the
                        # rest go through flField (createElement(kind))
                        ("folderlib.js", 1)):
        direct = len(re.findall(
            r'(?:createElement|el)\((?:"(?:input|textarea|select)"'
            r'|multiline \? "textarea" : "input")', js.get(name, "")))
        if direct != known:
            problems.append(
                f"{name} has {direct} direct control creations, expected "
                f"{known} labelled-helper sites; audit the new control")
    # A DOB field must ship its age-echo element beside it.
    html = _read(static, "index.html")
    for dob_id in re.findall(r'<input[^>]*data-dob[^>]*id="([^"]+)"', html):
        if f'data-dob-age-for="{dob_id}"' not in html:
            problems.append(
                f"index.html DOB #{dob_id} has no age echo "
                f'(data-dob-age-for="{dob_id}")')
    # Labelled helpers must keep creating a visible label.
    for name, needle in (
            ("listing-pack.js", "lab.htmlFor=id"),
            ("partner-runs.js", "lab.htmlFor = id"),
            ("workflow-files.js", "lab.htmlFor = id"),
            ("ack-forms.js", "lab.htmlFor = id"),
            ("seven-layers.js", "wrap.htmlFor = id"),
            ("stack-desk.js", "wrap.htmlFor = id"),
            ("drift-gates.js", "opinionLabel.htmlFor = input.id"),
            ("decisions.js", "lab.htmlFor = id"),
            ("control-room.js", "lab.htmlFor = input.id"),
            ("fleet-board.js", "label.htmlFor = input.id"),
            ("folderlib.js", "lab.htmlFor = id")):
        if needle not in js.get(name, ""):
            problems.append(f"{name} labelled-field helper lost {needle!r}")
    for name, text in js.items():
        if re.search(r"\balert\s*\(", text):
            problems.append(
                f"{name} uses alert(); form errors belong inline "
                "under the box (.field-error)")
        if re.search(r'type\s*[:=]\s*"radio"', text) \
                and "segmented" not in text:
            problems.append(f"{name} creates radios outside .segmented")
        if re.search(r'(dob|birth)[^"\n]{0,60}type\s*[:=]\s*"date"'
                     r'|type\s*[:=]\s*"date"[^"\n]{0,60}(dob|birth)',
                     text, re.I):
            problems.append(f"{name} uses a calendar picker for date of birth")
        if re.search(r'el\("button",\s*"Save', text) \
                and "save-pinned" not in text:
            problems.append(f"{name} Save button is not .save-pinned")

    # ---- shared CSS ----------------------------------------------------
    css = _read(static, "styles.css")
    css_rules = (
        (r'input,select,textarea\{[^}]*font-size:\s*max\(16px',
         "input text must be >=16px (font-size:max(16px,...))"),
        (r'\.segmented\{', "missing .segmented toggle styles"),
        (r'\.segmented label\{[^}]*min-height:\s*3rem',
         "segmented options need a >=48px thumb target"),
        (r'input\[type="checkbox"\][^{]*\{[^}]*width:\s*1\.5rem',
         "checkboxes must not be tiny (1.5rem box, 48px label row)"),
        (r'\.field-error\{', "missing .field-error inline error style"),
        (r'\[aria-invalid="true"\]\{',
         "missing [aria-invalid] error border"),
        (r'@media \(max-width:640px\)\{[^}]*\.form-actions\{[^}]*'
         r'position:\s*sticky;[^}]*bottom:',
         "Save bar (.form-actions) must pin to thumb bottom on mobile"),
    )
    for pattern, message in css_rules:
        if not re.search(pattern, css, re.S):
            problems.append(f"styles.css: {message}")
    if re.search(r'label\{[^}]*display:\s*none', css):
        problems.append("styles.css hides labels (display:none)")

    # ---- shared JS helpers ---------------------------------------------
    for needle, message in (
            ("function fieldError(", "inline error helper missing"),
            ("aria-invalid", "fieldError must set aria-invalid"),
            ("function formatDob(", "DOB number-pad mask missing"),
            ("function dobAge(", "DOB age echo missing"),
            ("data-dob", "DOB wiring ([data-dob]) missing")):
        if needle not in app:
            problems.append(f"app.js: {message} ({needle})")

    counts["total-max"] = sum(counts.values())
    return counts, problems


def _check_dob(control, where, problems):
    ident = " ".join(str(control.get(k, "")) for k in
                     ("id", "name", "data-dob", "aria-label")).lower()
    is_dob = "data-dob" in control or re.search(r'\bdob\b|birth', ident)
    if not is_dob:
        return
    if control.get("type") == "date":
        problems.append(f"{where} date of birth uses a calendar picker; "
                        "use the number-pad mask instead")
    if control.get("inputmode") != "numeric":
        problems.append(f"{where} date of birth needs inputmode=numeric")
    if control.get("autocomplete") != "bday":
        problems.append(f"{where} date of birth needs autocomplete=bday")


def main():
    counts, problems = audit()
    print("controls:", " ".join(f"{k}={v}" for k, v in counts.items()))
    for problem in problems:
        print("FAIL", problem)
    print("form check:", "OK" if not problems
          else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
