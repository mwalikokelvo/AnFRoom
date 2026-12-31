import pathlib, unittest
STATIC = pathlib.Path(__file__).resolve().parents[1] / "kevoroom" / "static"
class NavVarietiesTests(unittest.TestCase):
    def test_eight_styles_plus_home_bar_persisted(self):
        html=(STATIC/"index.html").read_text(); css=(STATIC/"styles.css").read_text(); app=(STATIC/"app.js").read_text()
        for v in ("bar","overlay","push","reveal","icon","expanding","accordion","two-level","floating"):
            self.assertIn(f'value="{v}"', html); self.assertIn(f'"{v}"', app)
            if v!="bar": self.assertIn(f'body[data-nav="{v}"]', css)
        self.assertIn("kevoroom-nav-style", app)
        self.assertIn('toggle("dark", "dark", "kevoroom-dark")', app)
        self.assertIn("body.dark", css)
    def test_icon_rail_tooltips_badges_labels_kept(self):
        html=(STATIC/"index.html").read_text(); app=(STATIC/"app.js").read_text()
        self.assertIn('data-badge="work"', html); self.assertIn("title=", html)
        for g in ("overview","partners","code","more"):
            self.assertNotIn(f'data-badge="{g}"', html)
        self.assertIn("rail-text", html)  # labels never deleted, only hidden in icon modes
        self.assertIn('[data-badge="work"]', app)
        self.assertIn("needs>99", app)
        self.assertIn('closest("button").setAttribute("aria-label"', app)
        css=(STATIC/"styles.css").read_text()
        self.assertNotIn("transition:", css.split("Nav varieties")[1])
        self.assertIn("body.contrast .rail button", css)
        self.assertIn("nav-open", app); self.assertIn("rail-sub", html)
if __name__=="__main__": unittest.main()
