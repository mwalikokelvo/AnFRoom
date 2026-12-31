import pathlib, re, unittest
STATIC = pathlib.Path(__file__).resolve().parents[1] / "kevoroom" / "static"
ROOT = STATIC.parents[1]

def read(name):
    return (STATIC / name).read_text(encoding="utf-8")

class NavVarietiesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read("index.html"); cls.css = read("styles.css")
        cls.app = read("app.js"); cls.navcss = read("nav.css")
        cls.navjs = read("nav.js")

    def test_eight_styles_plus_home_bar_persisted_lazy(self):
        for v in ("bar", "overlay", "push", "reveal", "icon",
                  "expanding", "accordion", "two-level", "floating"):
            self.assertIn(f'{v}:', self.app.replace('"two-level"', 'two-level'))
            if v != "bar":
                self.assertIn(f'data-nav="{v}"', self.navcss)
        self.assertIn('id="nav-style"', self.html)
        self.assertIn("kevoroom-nav-style", self.app)
        self.assertIn("kevoroom-dark", self.app)
        # Opt-in assets lazy; failed load keeps Bar/light honestly.
        self.assertIn('href: "/nav.css"', self.app)
        self.assertIn('src: "/nav.js"', self.app)
        self.assertIn("Navigation style could not load", self.app)
        self.assertIn("Dark theme could not load", self.app)
        self.assertNotIn("/nav.css", self.html)
        self.assertNotIn("transition:", self.navcss)
        self.assertNotIn("animation:", self.navcss)

    def test_icon_rail_tooltips_badges_labels_kept(self):
        self.assertIn('data-badge="work"', self.html)
        self.assertIn('id="work-badge"', self.html)
        self.assertIn('aria-hidden="true"', self.html)
        for g in ("overview", "partners", "code", "more"):
            self.assertNotIn(f'data-badge="{g}"', self.html)
        # Labels never deleted: shell wraps text in .rail-text and
        # sets short letter, tooltip and accessible name from it.
        self.assertIn('"rail-text"', self.app)
        self.assertIn("b.dataset.short", self.app)
        self.assertIn("b.title = text", self.app)
        self.assertIn('b.setAttribute("aria-label", text)', self.app)
        self.assertIn("needs > 99", self.app)
        self.assertIn('needs === 1 ? " needs"', self.app)
        self.assertIn("resetWorkBadge", self.app)
        self.assertIn("globalThis.resetWorkBadge?.()", self.app)
        # Badge cannot overflow the narrow icon/floating/expanding rail.
        self.assertIn('[data-nav="expanding"]) .rail-badge{position:absolute',
                      self.navcss)

    def test_side_rails_reserve_space_and_clear_pill(self):
        css = self.navcss
        self.assertIn("top:9.75rem", css)
        self.assertIn("calc(100dvh - 28.5rem)", css)
        self.assertIn('body:is([data-nav="push"],[data-nav="accordion"],'
                      '[data-nav="reveal"]) :is(main,.topbar)'
                      '{margin-left:15rem}', css)
        self.assertIn('body[data-nav="two-level"] :is(main,.topbar)'
                      '{margin-left:17.5rem}', css)
        self.assertIn('[data-nav="floating"]) :is(main,.topbar)'
                      '{margin-left:5.75rem}', css)
        # Reveal scales in place; no translate overflow off-canvas.
        self.assertNotIn("translateX", css)
        self.assertIn("bottom:calc(15.5rem + env(safe-area-inset-bottom))",
                      css)
        self.assertIn("z-index:45", css)

    def test_drawer_closes_on_select_escape_and_refocuses(self):
        js = self.navjs
        self.assertIn("function closeNav", js)
        self.assertIn('e.key === "Escape"', js)
        self.assertIn('rail.querySelectorAll("button")', js)
        self.assertIn("tog.focus()", js)
        self.assertIn('tog.setAttribute("aria-expanded", "false")', js)
        self.assertIn('body[data-nav="overlay"]:not(.nav-open) .rail'
                      '{display:none}', self.navcss)
        self.assertIn('@media(max-width:820px)', self.navcss)

    def test_sublinks_real_adjacent_and_group_parity(self):
        self.assertIn('id="rail-sub"', self.html)
        self.assertIn("function fillRailSub", self.navjs)
        self.assertIn("active.after(box)", self.navjs)
        self.assertIn("MutationObserver", self.navjs)
        self.assertIn('body:is([data-nav="accordion"],'
                      '[data-nav="two-level"]) .rail-sub{display:flex}',
                      self.navcss)
        # Two-level marker is a chevron, not the duplicated label.
        self.assertNotIn("content:attr(title)", self.navcss)
        app_groups = re.search(r"const groups=\{(.*?)\};", self.app, re.S)
        nav_groups = re.search(r"const groups=\{(.*?)\};", self.navjs, re.S)
        self.assertEqual(re.findall(r'"([a-z0-9-]+-h)"', app_groups.group(1)),
                         re.findall(r'"([a-z0-9-]+-h)"', nav_groups.group(1)))

    def test_dark_complete_and_contrast_wins(self):
        css = self.navcss
        for text in ("body.dark{color-scheme:dark",
                     "body.dark section:not(.hero)",
                     "body.dark:not(.contrast) :is(button.secondary",
                     ".view-chip){color:#a8ead3}",
                     "body.dark:not(.contrast) :is(.eyebrow,#status",
                     "::placeholder{color:#9fc4b8}",
                     ".state-blocked{color:#fda4af}",
                     ".work-graph{background:#0a1f18}",
                     "body.dark .nav-picker option{color:#eafff7}",
                     "body.contrast.dark{--paper:#000;--ink:#fff",
                     "body.contrast.dark :is(input,select,textarea)"
                     "{background:#000;color:#fff",
                     "body.contrast.dark .nav-picker select"
                     "{background:#000;color:#ffff00}",
                     "body.contrast .rail button,body.contrast.dark "
                     ".rail button{color:#fff}",
                     "body.contrast section,body.contrast.dark section"
                     "{background:#000;color:#fff}"):
            self.assertIn(text, css)
        # System-dark side rail is dark frost, not light-on-light.
        self.assertIn("@media(prefers-color-scheme:dark)", css)
        self.assertIn("body:not(.contrast):not(.dark)[data-nav]"
                      ':not([data-nav="bar"]) #rail'
                      "{background:rgba(6,32,26,.94)}", css)
        self.assertIn("@media(prefers-reduced-transparency:reduce)", css)
        self.assertIn("@media(forced-colors:active)", css)

    def test_bar_sticky_anchor_and_aria_expanded(self):
        # Bar rail clears the wrapped topbar; mobile topbar is
        # static and the rail sticks to the top.
        self.assertIn(".rail{top:10rem}", self.css)
        self.assertIn("@media(max-width:820px){.topbar{position:static}"
                      ".rail{top:.5rem}", self.css)
        # Anchor targets are headings: scroll margin on headings.
        self.assertIn("h1[id],h2[id]{scroll-margin-top:10.5rem}",
                      self.css)
        self.assertIn("h1[id],h2[id]{scroll-margin-top:5rem}", self.css)
        # Accordion/two-level expansion is announced, sublist grouped.
        self.assertIn('role="group"', self.html)
        self.assertIn('b.setAttribute("aria-expanded"', self.navjs)
        self.assertIn('b.setAttribute("aria-controls", "rail-sub")',
                      self.navjs)
        self.assertIn('attributeFilter: ["data-nav"]', self.navjs)
        # Sublink click lands focus on the heading, not body.
        self.assertIn("e.preventDefault()", self.navjs)
        self.assertIn("h.tabIndex = -1", self.navjs)
        self.assertIn("h.scrollIntoView", self.navjs)
        # Outside click dismisses the drawer.
        self.assertIn('document.addEventListener("click"', self.navjs)
        self.assertIn("rail.contains(e.target)", self.navjs)

    def test_storage_guarded_and_ack_forms_externalized(self):
        self.assertIn('try { on = localStorage.getItem(key) === "1"; }',
                      self.app)
        ack = read("ack-forms.js")
        self.assertIn("const ACK_FORMS", ack)
        self.assertIn('ackAdd("ack-brief-add"', ack)
        self.assertNotIn("const ACK_FORMS", self.app)
        self.assertIn('lazy("ack-forms.js","ack-forms","ACK forms")',
                      self.app)
        server = (ROOT / "kevoroom" / "server.py").read_text()
        for route in ('"/nav.css"', '"/nav.js"', '"/ack-forms.js"'):
            self.assertIn(route, server)

if __name__ == "__main__":
    unittest.main()
