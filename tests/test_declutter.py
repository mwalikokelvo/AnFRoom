"""Declutter folds: primary panels expanded, secondary panels in
labelled native details. Text assertions only; nothing deleted, ids
and DOM order preserved by construction (wrappers inserted inline).
A fold wrapping a section the shell group-hides must stay hidden
(.fold:has(>section[hidden])), or empty summary bars would show in
every group. Summary tap target is 48px."""
import pathlib
import re
import unittest
from html.parser import HTMLParser

STATIC = pathlib.Path(__file__).resolve().parents[1] / "anfroom" / "static"

PRIMARY = ["hero-h", "summary", "live-board-h", "live-board-app",
           "views-h", "interfaces", "signin-h",
           "token", "needs-h", "flight-h", "blocked-h", "done-h",
           "activity-h", "decisions-h", "work-h", "board-h",
           "presence-h", "gate-h", "gate", "stop-h", "stop",
           "update-h", "update-check-now"]
FOLDED = ["as-h", "workflow-h", "intake-h", "portable-h", "routines-h",
          "tw-h", "tip-h", "la-h", "ack-tracker-h", "ack-briefs",
          "ack-routines", "ack-lessons", "ack-completions",
          "ack-scholar", "ack-intake", "ack-builder", "ack-hr",
          "ack-room", "ack-prefect", "ack-forms", "notifications-h",
          "retention-h", "replay-h", "control-room-h",
          "partner-runs-h", "lanes-h", "repo-register", "gate-create",
          "assists", "seats-h", "integrations-h", 
          "offline-h", "key-backup", "harness-h", "teachback-h",
          "automation-h", "bots-h", "bot-create", "catalogue-h",
          "listing-h", "folderlib-h", "moderation-h", "optimizer-h",
          "doctor-h", "desk-h", "bridge-h", "fleet-h", "reel-h",
          "toolbox-h", "app-shelf-h", "free-shelf-h",
          "security-desk-h", "agent-guard-h", "key-shield-h",
          "self-improve-h", "drift-gates-h", "seven-layers-h",
          "stack-desk-h", "paved-paths-h", "fresh-probe-h",
          "factory-dispatch-h"]


class _FoldMap(HTMLParser):
    VOID = {"meta", "link", "input", "br", "hr", "img", "source"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.in_details = {}
        self.required_in_details = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        inside = any(t == "details" for t in self.stack)
        if "id" in a:
            self.in_details[a["id"]] = inside
        if "required" in a and inside:
            self.required_in_details.append(a.get("id", tag))
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i] == tag:
                del self.stack[i:]
                break


class DeclutterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (STATIC / "index.html").read_text(encoding="utf-8")
        cls.css = (STATIC / "styles.css").read_text(encoding="utf-8")
        cls.map = _FoldMap()
        cls.map.feed(cls.html)

    def test_primary_expanded(self):
        for i in PRIMARY:
            self.assertIn(i, self.map.in_details, i)
            self.assertFalse(self.map.in_details[i], i)

    def test_secondary_folded(self):
        for i in FOLDED:
            self.assertIn(i, self.map.in_details, i)
            self.assertTrue(self.map.in_details[i], i)

    def test_every_fold_labelled_and_closed(self):
        folds = self.html.count('<details class="fold">')
        labels = re.findall(r"<summary>([^<]+)</summary>", self.html)
        # 62 after Digest duplicate panel removed (Jan 1 declutter;
        # summary lives in hero, digest API unchanged).
        self.assertGreaterEqual(folds, 62)
        self.assertGreaterEqual(len(labels), folds)  # + Display menu
        self.assertTrue(all(label.strip() for label in labels))
        self.assertNotIn('<details class="fold" open', self.html)

    def test_no_required_field_hidden_in_fold(self):
        self.assertEqual(self.map.required_in_details, [])

    def test_ids_unique_and_markup_balanced(self):
        ids = re.findall(r'id="([^"]+)"', self.html)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(self.map.stack, [])

    def test_summary_48px_and_hidden_section_fold_hidden(self):
        self.assertIn(".fold>summary{min-height:48px", self.css)
        self.assertIn(".fold:has(>section[hidden]){display:none}",
                      self.css)
        self.assertIn("summary:focus-visible", self.css)


if __name__ == "__main__":
    unittest.main()


class DeclutterJan1Tests(unittest.TestCase):
    def test_signed_out_first_screen_and_display_menu(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        css = (STATIC / "styles.css").read_text(encoding="utf-8")
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn('<body class="signed-out">', html)
        self.assertIn('class="display-menu"', html)
        for sel in (".views-panel", ".activity-panel", ".panel-grid",
                    "live-board-h"):
            self.assertIn("body.signed-out", css)
            self.assertIn(sel, css)
        self.assertIn('classList?.toggle("signed-out"', app)
        # Duplicate Digest panel gone; hero summary + API remain.
        self.assertNotIn('id="digest-h"', html)
        self.assertIn('id="summary"', html)

    def test_bridge_dispatch_wired(self):
        server = (STATIC.parent / "server.py").read_text(encoding="utf-8")
        for method in ("bridge_preview", "bridge_checklist",
                       "bridge_export"):
            self.assertIn('"%s"' % method, server)
