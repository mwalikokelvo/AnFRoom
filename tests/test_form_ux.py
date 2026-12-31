import importlib.util
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "form_check", ROOT / "tools" / "form_check.py")
form_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(form_check)


class FormUxTests(unittest.TestCase):
    def test_every_control_counted_and_labelled(self):
        counts, problems = form_check.audit(ROOT)
        self.assertEqual(problems, [])
        self.assertGreaterEqual(counts["static"], 75)
        self.assertGreaterEqual(counts["total-max"], 196)

    def test_checker_catches_each_rule_break(self):
        with tempfile.TemporaryDirectory() as tmp:
            static = pathlib.Path(tmp) / "kevoroom" / "static"
            static.mkdir(parents=True)
            (static / "index.html").write_text(
                '<input id="a" placeholder="Name only">'
                '<label for="dob">Date of birth</label>'
                '<input id="dob" type="date">'
                '<label><input type="radio" name="x">Tiny</label>'
                '<button type="button">Save it</button>',
                encoding="utf-8")
            (static / "styles.css").write_text(
                "input{font-size:14px}", encoding="utf-8")
            (static / "app.js").write_text("alert(\"bad\")", encoding="utf-8")
            _, problems = form_check.audit(tmp)
            joined = "\n".join(problems)
            for needle in ("no visible persistent label",
                           "calendar picker", "inputmode=numeric",
                           ".segmented", "thumb-pinned", ">=16px",
                           "inline error helper", "DOB number-pad mask", "alert()"):
                self.assertIn(needle, joined)

    def test_dob_mask_age_echo_and_field_error(self):
        app = (ROOT / "kevoroom" / "static" / "app.js").read_text(
            encoding="utf-8")
        start = app.index("function fieldError(")
        end = app.index("document.querySelectorAll(\"[data-dob]\")")
        source = app[start:end]
        if not shutil.which("node"):
            self.skipTest("Node unavailable; source guards checked")
        script = "const source=" + json.dumps(source) + ";\n" + r"""
const a = require('node:assert/strict');
let err = null;
const input = {id: 'token', attrs: {}, focused: false,
  after(n) { err = n; }, addEventListener() {},
  setAttribute(k, v) { this.attrs[k] = v; },
  getAttribute(k) { return this.attrs[k] || null; },
  removeAttribute(k) { delete this.attrs[k]; },
  focus() { this.focused = true; }};
const document = {createElement: () => ({setAttribute() {}, remove() { err = null; }}),
  getElementById: () => err};
const el = (tag, text, cls) => ({tag, textContent: text, className: cls,
  setAttribute() {}, remove() { err = null; }});
eval(source);
a.equal(formatDob('01021990'), '01/02/1990');
a.equal(formatDob('01-02-1990x'), '01/02/1990');
a.equal(formatDob('010'), '01/0');
a.equal(dobAge('01/02/1990', new Date(2026, 0, 2)), 36);
a.equal(dobAge('01/03/1990', new Date(2026, 0, 2)), 35);
a.equal(dobAge('02/30/1990', new Date(2026, 0, 2)), null);
a.equal(dobAge('01/02/2990', new Date(2026, 0, 2)), null);
fieldError(input, 'Paste your owner token first.');
a.equal(err.className, 'field-error');
a.equal(err.textContent, 'Paste your owner token first.');
a.equal(input.attrs['aria-invalid'], 'true');
a.equal(input.attrs['aria-describedby'], 'token-error');
a.equal(input.focused, true);
clearFieldError(input);
a.equal(err, null);
a.equal(input.attrs['aria-invalid'], undefined);
"""
        result = subprocess.run(["node", "-e", script],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
