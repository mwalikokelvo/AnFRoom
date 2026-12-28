import os
import shutil
import subprocess
import tempfile
import unittest

from kevoroom.listing_draft import (
    MARKETPLACES, build_draft, render_preview_html, repo_metrics)

FULL = {
    "intent": "showcase", "name": "Drill Cards",
    "pitch": "Spanish drills that adapt to your mistakes.",
    "description": "A small drill app built for one learner, now tidy.",
    "works": ["Daily drill", "Offline mode"],
    "does_not_work": ["No sync yet"],
    "transfers": ["Source code", "Docs"],
    "stack": ["Python", "SQLite"],
    "handover": ["Runbook in repo", "One-command start"],
    "screenshots": ["hero-desktop.png", "hero-mobile.png"],
    "metrics": [{"label": "Users", "value": "12",
                 "source": "self_reported", "as_of": "2026-12-26"}],
    "demo_url": "https://example.invalid/demo",
}


class ListingPackTests(unittest.TestCase):
    def test_full_draft_ready_and_honest_labels(self):
        d = build_draft(FULL)
        self.assertTrue(d["readiness"]["ready"])
        self.assertIn("self reported", d["markdown"])
        self.assertIn("not posted, priced, or offered for sale",
                      d["markdown"])

    def test_missing_parts_named_not_hidden(self):
        d = build_draft({"name": "X", "pitch": "Y", "description": "Z"})
        self.assertFalse(d["readiness"]["ready"])
        self.assertIn("says_what_does_not", d["readiness"]["missing"])
        self.assertIn("has_screenshots", d["readiness"]["missing"])

    def test_price_public_and_post_fields_rejected(self):
        for field in ("price", "public", "for_sale", "publish"):
            with self.assertRaises(ValueError):
                build_draft({**FULL, field: 1})

    def test_verified_metric_must_name_provider(self):
        bad = {**FULL, "metrics": [{"label": "Revenue", "value": "$10",
                "source": "provider_verified", "as_of": "2026-12-26"}]}
        with self.assertRaises(ValueError):
            build_draft(bad)
        ok = {**FULL, "metrics": [{**bad["metrics"][0],
                                   "provider": "Stripe"}]}
        md = build_draft(ok)["markdown"]
        self.assertIn("provider-verified via Stripe", md)
        self.assertIn("user-attributed; no provider receipt checked here", md)

    def test_revenue_verified_checkbox_alone_rejected(self):
        with self.assertRaises(ValueError):
            build_draft({**FULL, "revenue_verified": True,
                         "monthly_revenue": 100})

    def test_verified_users_metric_does_not_verify_revenue(self):
        spec = {**FULL, "monthly_revenue": 300, "revenue_verified": True,
                "metrics": [{"label": "Users", "value": "12",
                             "source": "provider_verified",
                             "provider": "Stripe", "as_of": "2026-12-26"}]}
        with self.assertRaises(ValueError):
            build_draft(spec)

    def test_mismatched_verified_metric_does_not_verify_revenue(self):
        spec = {**FULL, "monthly_revenue": 1000, "revenue_verified": True,
                "metrics": [{"label": "MRR", "value": "$1",
                             "source": "provider_verified",
                             "provider": "Stripe", "as_of": "2026-12-26"}]}
        with self.assertRaises(ValueError):
            build_draft(spec)

    def test_secret_and_bad_intent_rejected(self):
        secretish = "key " + "sk" + "-" + "abcdefghij"
        with self.assertRaises(ValueError):
            build_draft({**FULL, "description": secretish})
        with self.assertRaises(ValueError):
            build_draft({**FULL, "intent": "sell_it_now"})

    def test_preview_escapes_html(self):
        d = build_draft({**FULL, "name": "<script>x</script>"})
        page = render_preview_html(d)
        self.assertNotIn("<script>x", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("Marketplace fit", page)

    def test_three_main_venues_plus_adjacent_labelled(self):
        names = [v["name"] for v in MARKETPLACES]
        self.assertEqual(names[:3],
                         ["SideProjectors", "TrustMRR", "Acquire.com"])
        self.assertIn("Microns", names)
        self.assertIn("Flippa", names)
        acquire = MARKETPLACES[2]
        self.assertIn("ours, not the video's", acquire["source"])

    def test_pre_revenue_fits_sideprojectors_not_trustmrr(self):
        d = build_draft(FULL)
        fit = {v["id"]: v for v in d["marketplaces"]}
        self.assertTrue(fit["sideprojectors"]["fits_now"])
        self.assertFalse(fit["trustmrr"]["fits_now"])
        self.assertIn("provider-verified revenue",
                      " ".join(fit["trustmrr"]["missing"]))
        self.assertIn("user-attributed, unchecked",
                      " ".join(fit["trustmrr"]["missing"]))
        self.assertFalse(fit["microns"]["fits_now"])
        for v in d["marketplaces"]:
            self.assertIn("nothing was posted", v["copy"])
            self.assertTrue(v["warnings"])

    def test_verified_revenue_fits_trustmrr_and_values_by_method(self):
        spec = {**FULL, "monthly_revenue": 300, "monthly_profit": 200,
                "revenue_months": 8, "age_months": 10,
                "revenue_verified": True,
                "metrics": [{"label": "MRR", "value": "$300",
                             "source": "provider_verified",
                             "provider": "Stripe",
                             "as_of": "2026-12-26"}]}
        d = build_draft(spec)
        fit = {v["id"]: v for v in d["marketplaces"]}
        self.assertTrue(fit["trustmrr"]["fits_now"])
        self.assertTrue(fit["acquire"]["fits_now"])
        methods = {m["method"]: m for m in d["valuation"]["methods"]}
        rev = methods["revenue multiple (user-attributed "
                      "provider-verified revenue; unchecked here)"]
        self.assertEqual(rev["range"], [7200, 14400])
        self.assertIn("not a price", " ".join(d["valuation"]["fences"]))

    def test_unverified_revenue_gets_no_multiple(self):
        d = build_draft({**FULL, "monthly_revenue": 300})
        notes = " ".join(m["method"] for m in d["valuation"]["methods"])
        self.assertIn("NOT usable yet", notes)

    def test_pre_revenue_and_rebuild_cost_methods(self):
        d = build_draft({**FULL, "build_hours": 100,
                         "hourly_rate_low": 30, "hourly_rate_high": 60})
        methods = {m["method"]: m for m in d["valuation"]["methods"]}
        self.assertEqual(methods["rebuild cost"]["range"], [3000, 6000])
        self.assertIn("pre-revenue: no revenue multiple", methods)

    def test_screenshot_shot_list_covers_desktop_and_mobile(self):
        shots = build_draft(FULL)["screenshot_shot_list"]
        text = " ".join(s["size"] + s["shows"] for s in shots)
        self.assertIn("1440x1000", text)
        self.assertIn("390x844", text)
        self.assertGreaterEqual(len(shots), 5)

    def test_repo_metrics_are_real_local_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "tests"))
            with open(os.path.join(tmp, "app.py"), "w") as fh:
                fh.write("x = 1\ny = 2\n")
            with open(os.path.join(tmp, "tests", "test_app.py"), "w") as fh:
                fh.write("def test_x():\n    pass\n")
            metrics = repo_metrics(tmp, "2026-12-26")
        by_label = {m["label"]: m for m in metrics}
        self.assertEqual(
            by_label["Files in repo (local count)"]["value"], "2")
        self.assertEqual(
            by_label["Test files (local count)"]["value"], "1")
        self.assertTrue(all(m["source"] == "local_count"
                            for m in metrics))
        with self.assertRaises(ValueError):
            repo_metrics(os.path.join(tmp, "nope"), "2026-12-26")

    def test_metric_date_must_be_real_iso_not_future(self):
        for bad_date in ("soon", "2026-02-30", "2999-01-01"):
            bad = {**FULL, "metrics": [{"label": "Users", "value": "1",
                    "source": "self_reported", "as_of": bad_date}]}
            with self.assertRaises(ValueError):
                build_draft(bad)
        with self.assertRaises(ValueError):
            repo_metrics(".", "not-a-date")

    def test_ui_click_path_wired_to_listing_draft(self):
        # Core journey, not an orphan module: More rail -> Project pack
        # section -> Build button -> api("listing_draft") -> result +
        # copyable Markdown. Static proof; device UNVERIFIED.
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "kevoroom/static/index.html")) as fh:
            page = fh.read()
        with open(os.path.join(here, "kevoroom/static/app.js")) as fh:
            js = fh.read()
        with open(os.path.join(here,
                               "kevoroom/static/listing-pack.js")) as fh:
            pack = fh.read()
        self.assertIn("/listing-pack.js", page)
        self.assertIn('id="listing-h"', page)
        self.assertIn('id="lp-form"', page)
        for marker in ('"lp-build"', '"lp-copy"', '"lp-markdown"',
                       "Nothing is posted, priced, or signed"):
            self.assertIn(marker, pack)
        self.assertIn('"listing-h"', js)  # in the More group list
        self.assertIn('api("listing_draft",{spec})', pack)
        self.assertIn("buildListingPack", pack)
        self.assertIn("gen!==generation", pack)  # Forget fences late results
        self.assertIn('[id^=lp-]', js)  # clearDashboard clears the pack
        snippet = pack[pack.index("buildListingPack"):]
        self.assertNotIn("innerHTML", snippet)

    def test_signed_or_non_usd_metric_never_verifies_revenue(self):
        for value in ("-1000", "\u20ac1000", "1000 GBP", "+1000",
                      "1000/month", "1k", "1000 EUR"):
            spec = {**FULL, "monthly_revenue": 1000,
                    "revenue_verified": True, "age_months": 10,
                    "metrics": [{"label": "MRR", "value": value,
                                 "source": "provider_verified",
                                 "provider": "Stripe",
                                 "as_of": "2026-12-26"}]}
            with self.assertRaises(ValueError, msg=value):
                build_draft(spec)

    def test_plain_usd_amounts_verify_as_user_attributed_only(self):
        for value in ("1000", "$1,000", "1000 USD", "USD 1000.00"):
            spec = {**FULL, "monthly_revenue": 1000,
                    "revenue_verified": True, "age_months": 10,
                    "metrics": [{"label": "MRR", "value": value,
                                 "source": "provider_verified",
                                 "provider": "Stripe",
                                 "as_of": "2026-12-26"}]}
            d = build_draft(spec)
            self.assertEqual(
                d["revenue_verified_attribution"],
                "user-attributed; no provider receipt checked here")
            method = d["valuation"]["methods"][0]
            self.assertIn("user-attributed", method["method"])
            self.assertIn("unchecked here", method["basis"])
            self.assertEqual(method["range"], [24000, 48000])
            fit = {v["id"]: v for v in d["marketplaces"]}
            self.assertTrue(fit["trustmrr"]["fits_now"])
            self.assertIn("unchecked here",
                          " ".join(fit["trustmrr"]["caveats"]))
            self.assertIn("Caveat: revenue is user-attributed",
                          d["markdown"])
            self.assertIn("Caveat: revenue is user-attributed",
                          render_preview_html(d))
            self.assertNotIn("(provider-verified revenue)",
                             d["markdown"])

    def test_forget_resets_listing_selects_to_defaults(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "kevoroom/static/app.js")) as fh:
            js = fh.read()
        clear = js[js.index("function clearDashboard"):]
        clear = clear[:clear.index("\n}", clear.index("lp-")) + 2] \
            if "\n}" in clear else clear
        self.assertIn('n.id === "lp-intent" ? "showcase"', js)
        self.assertIn('n.id === "lp-metric-source" ? "self_reported"', js)
        self.assertIn('[id^=lp-]', js)

    def test_deferred_form_builds_every_field(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(
                here, "kevoroom/static/listing-pack.js")) as fh:
            pack = fh.read()
        harness = """
const byId=new Map();
function mk(tag){return{tag,children:[],value:'',textContent:'',
 append(...kids){kids.forEach(k=>{this.children.push(k);
   if(k&&k.id)byId.set(k.id,k);
   (k&&k.children||[]).forEach(c=>{if(c.id)byId.set(c.id,c)});});},
 setAttribute(k,v){this[k]=v},addEventListener(){},replaceChildren(){}};}
const form=mk('div');form.id='lp-form';byId.set('lp-form',form);
global.document={getElementById:id=>byId.get(id)||null,
 createElement:mk,createTextNode:t=>({textContent:t,children:[]}),
 addEventListener:(ev,fn)=>{global.__ready=fn}};
global.$=id=>document.getElementById(id);
global.el=(tag,text,cls)=>{const n=mk(tag);if(text)n.textContent=text;
 if(cls)n.className=cls;return n};
let generation=0;
""" + pack + """
__ready();
const ids=['lp-intent','lp-name','lp-pitch','lp-desc','lp-works',
 'lp-notworks','lp-transfers','lp-stack','lp-handover','lp-shots',
 'lp-demo','lp-metric-label','lp-metric-value','lp-metric-source',
 'lp-metric-provider','lp-metric-asof','lp-revenue','lp-revmonths',
 'lp-age','lp-build','lp-copy','lp-result','lp-markdown'];
const missing=ids.filter(id=>!byId.has(id));
if(missing.length)throw new Error('missing '+missing);
if(byId.get('lp-intent').children[0].value!=='showcase')
 throw new Error('intent default');
if(byId.get('lp-metric-source').children[0].value!=='self_reported')
 throw new Error('source default');
if(!byId.get('lp-copy').disabled)throw new Error('copy enabled');
if(!byId.get('lp-markdown').readOnly)throw new Error('markdown editable');
console.log('form ok',ids.length);
"""
        result = subprocess.run(["node", "-e", harness],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("form ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
