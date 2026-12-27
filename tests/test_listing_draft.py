import os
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
                      fit["trustmrr"]["missing"])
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
        rev = methods["revenue multiple (provider-verified revenue)"]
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
        for marker in ('id="listing-h"', 'id="lp-build"', 'id="lp-copy"',
                       'id="lp-markdown"', "Nothing is"):
            self.assertIn(marker.replace("\\n", "\n"), page)
        self.assertIn('"listing-h"', js)  # in the More group list
        self.assertIn('api("listing_draft",{spec})', pack)
        self.assertIn("buildListingPack", pack)
        self.assertIn("gen!==generation", pack)  # Forget fences late results
        self.assertIn('"lp-markdown"', js)  # clearDashboard clears the pack
        snippet = pack[pack.index("buildListingPack"):]
        self.assertNotIn("innerHTML", snippet)


if __name__ == "__main__":
    unittest.main()
