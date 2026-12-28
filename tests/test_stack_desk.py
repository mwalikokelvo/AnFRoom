import unittest
from kevoroom import stack_desk as sd
from kevoroom import Room
from kevoroom.server import dispatch

class StackDeskTest(unittest.TestCase):
    def test_catalog_24_all_sourced(self):
        c = sd.catalog()
        self.assertEqual(c["count"], 24)
        cats = {}
        for e in c["entries"]:
            cats.setdefault(e["cat"], []).append(e["tier"])
            self.assertTrue(e["source"].startswith("https://"))
            self.assertEqual(e["checked_at"], "2026-12-28")
            self.assertIn(e["verdict"], ("adopt", "consider", "skip"))
        self.assertEqual(len(cats), 8)
        for tiers in cats.values():
            self.assertEqual(sorted(tiers), ["best", "better", "good"])

    def test_stale_flag(self):
        self.assertFalse(sd.catalog("2026-12-28")["stale"])
        self.assertTrue(sd.catalog("2027-06-01")["stale"])

    def test_pick_house_rules(self):
        p = sd.pick({"no_spend": True, "tracker_free": True, "no_pause": True})
        dep = {r["name"]: r for r in p["categories"]["deployment"]}
        self.assertTrue(dep["Cloudflare Pages/Workers"]["passes"])
        self.assertFalse(dep["AWS Amplify"]["passes"])  # pauses
        ana = {r["name"]: r for r in p["categories"]["analytics"]}
        self.assertFalse(ana["Google Analytics"]["passes"])  # tracker
        self.assertFalse(ana["PostHog"]["passes"])
        db = {r["name"]: r for r in p["categories"]["database"]}
        self.assertTrue(db["Neon"]["passes"])
        self.assertFalse(db["Supabase"]["passes"])  # pause
        self.assertFalse(db["AWS RDS"]["passes"])  # no permanent free

    def test_pick_local_first_only_better_auth(self):
        p = sd.pick({"local_first": True})
        passing = [r["name"] for rows in p["categories"].values()
                   for r in rows if r["passes"]]
        self.assertEqual(passing, ["Better Auth"])

    def test_cost_egress_math(self):
        c = sd.cost({"stored_gb": 10, "egress_gb_month": 1100})
        s = c["storage_monthly_usd"]
        self.assertEqual(s["s3"], round(10 * 0.023 + 1000 * 0.09, 2))
        self.assertEqual(s["r2"], 0.0)  # zero egress, inside free ops
        self.assertGreater(s["b2"], 0)

    def test_cost_caps_and_fees(self):
        c = sd.cost({"mau": 60000, "emails_month": 3000,
                     "emails_day_peak": 500, "sale_price": 5,
                     "sales_month": 20})
        self.assertFalse(c["logins"]["auth0_free_fits"])
        self.assertEqual(c["logins"]["clerk_overage_usd"], 220.0)  # $20 Pro base + overage
        self.assertFalse(c["email"]["resend_free_fits"])  # daily cap
        self.assertEqual(c["payments_monthly_fees_usd"]["paddle_usd"], 15.0)
        self.assertEqual(c["payments_monthly_fees_usd"]["dodo_usd"], 12.0)

    def test_cost_rejects_garbage(self):
        for bad in ({"stored_gb": -1}, {"mau": "x"}, {"egress_gb_month": float("inf")}):
            with self.assertRaises(ValueError):
                sd.cost(bad)

    def test_plan_taps_named(self):
        p = sd.plan()
        self.assertTrue(all(s["tap"] for s in p["consolidation"]))
        self.assertIn("nothing created", p["manual"].lower())

    def test_hostile_regressions(self):
        # stale fires in production paths, invalid date = stale
        self.assertIn("stale", sd.pick({}))
        self.assertTrue(sd.catalog("not-a-date")["stale"])
        # all-unchecked honoured; skip verdict never passes
        p = sd.pick({"no_spend": False, "tracker_free": False,
                     "local_first": False, "no_card": False,
                     "no_pause": False})
        pay = {r["name"]: r for r in p["categories"]["payments"]}
        self.assertFalse(pay["Stripe"]["passes"])
        self.assertTrue(pay["Paddle"]["passes"])
        # payments are spend: no-spend blocks all three
        p = sd.pick({"no_spend": True})
        self.assertFalse(any(r["passes"]
                             for r in p["categories"]["payments"]))
        # mailgun monthly cap + peak consistency
        self.assertFalse(sd.cost({"emails_month": 10**9,
                                  "emails_day_peak": 100})
                         ["email"]["mailgun_free_fits"])
        # R2 rate date-aware
        a = sd.cost({"stored_gb": 110, "egress_gb_month": 0},
                    today="2026-12-28")["storage_monthly_usd"]["r2"]
        b = sd.cost({"stored_gb": 110, "egress_gb_month": 0},
                    today="2027-02-01")["storage_monthly_usd"]["r2"]
        self.assertEqual((a, b), (1.5, 1.85))
        # strict types
        for bad in ({"stored_gb": True}, {"international": "false"}):
            with self.assertRaises(ValueError):
                sd.cost(bad)
        with self.assertRaises(ValueError):
            sd.pick("nope")

    def test_dispatch_owner_only(self):
        room = Room(":memory:")
        k = room.register_agent("owner", "owner")
        a = room.register_agent("agent1", "builder", ["read"])
        with self.assertRaises(PermissionError):
            dispatch(room, a["token"], "stack_plan", {})
        out = dispatch(room, k["token"], "stack_plan", {})
        self.assertIn("consolidation", out)

    def test_dispatch_wired(self):
        room = Room(":memory:")
        k = room.register_agent("owner", "owner")
        out = dispatch(room, k["token"], "stack_cost",
                       {"spec": {"stored_gb": 50, "egress_gb_month": 500}})
        self.assertIn("storage_monthly_usd", out)
        out = dispatch(room, k["token"], "stack_pick", {"spec": {}})
        self.assertEqual(len(out["categories"]), 8)

if __name__ == "__main__":
    unittest.main()
