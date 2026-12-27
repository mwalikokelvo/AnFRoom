import pathlib
import unittest

from kevoroom.outreach_desk import Desk, Draft, Prospect, cohort, dry_run_demo, pre_send_gate


def p(addr="a@x.example.test", verified=True, signals=None):
    return Prospect("Ana Ruiz", "Ruiz Plumbing", addr, signals or {}, verified)


def good(prospect=None):
    return Draft(prospect or p(), "Bookings",
                 "Hi Ana, phone-only booking on your site. Worth a look? Reply opt out to stop.",
                 why="phone-only booking (their site, read today)")


class Cohort(unittest.TestCase):
    def test_must_disqualify_confidence(self):
        a = p(signals={"phone_only": (1, "site", 0.9)})
        b = p("b@x.example.test", signals={"phone_only": (1, "site", 0.9), "online": (1, "s", 0.9)})
        c = p("c@x.example.test", signals={"phone_only": (1, "site", 0.3)})
        self.assertEqual(cohort([a, b, c], must=("phone_only",), disqualify=("online",)), [a])


class Gate(unittest.TestCase):
    def test_good_passes(self):
        self.assertEqual(pre_send_gate(good()), [])

    def test_holds(self):
        d = good(p(verified=False)); d.body = "Hi {{name}}, guaranteed! https://evil.example/x"
        holds = pre_send_gate(d)
        for h in ("unfilled placeholder", "banned phrase", "address not verified", "no opt-out line"):
            self.assertIn(h, holds)
        self.assertTrue(any(h.startswith("foreign link") for h in holds))

    def test_no_why_held(self):
        d = good(); d.why = ""
        self.assertIn("no why-picked source", pre_send_gate(d))


class DeskTests(unittest.TestCase):
    def test_one_at_a_time_and_counts(self):
        desk = Desk(); desk.add(good()); desk.add(good(p("b@x.example.test")))
        self.assertEqual(desk.counts()["waiting"], 2)
        desk.decide(True, hour=10)
        self.assertEqual(desk.counts(), {"waiting": 1, "approved": 1, "rejected": 0, "held": 0})
        desk.decide(False)
        self.assertIsNone(desk.current())

    def test_cap_window_pause(self):
        desk = Desk(daily_cap=1)
        desk.add(good()); desk.add(good(p("b@x.example.test")))
        self.assertEqual(desk.decide(True, hour=3).holds, ["outside send window"])
        desk.decide(True, hour=10)
        self.assertEqual(desk.decide(True, hour=10).holds, ["daily cap reached"])
        desk2 = Desk(); desk2.add(good()); desk2.pause()
        self.assertEqual(desk2.decide(True, hour=10).holds, ["paused (kill switch)"])

    def test_opt_out_suppresses_queued_and_future(self):
        desk = Desk(); desk.add(good())
        desk.opt_out("A@x.example.test")
        self.assertEqual(desk.counts()["held"], 1)
        self.assertEqual(desk.add(good()).status, "held")

    def test_demo_dry_run_zero_send_path(self):
        desk = dry_run_demo()
        # cohort picks 2 of 3; unverified one held, verified one waiting
        self.assertEqual(desk.counts(), {"waiting": 1, "approved": 0, "rejected": 0, "held": 1})
        import kevoroom.outreach_desk as m
        src = pathlib.Path(m.__file__).read_text()
        for banned in ("smtplib", "requests", "urllib", "socket"):
            self.assertNotIn(banned, src)


if __name__ == "__main__":
    unittest.main()


class LeadFinding(unittest.TestCase):
    def test_overpass_query_capped_and_sanitized(self):
        from kevoroom.outreach_desk import overpass_query
        q = overpass_query("plumber", "Austin", cap=999)
        self.assertIn("out center 50;", q)          # MAX_LEADS clamp
        self.assertIn('area["name"="Austin"]', q)
        q2 = overpass_query('plum";drop', 'Aus"tin', cap=5)
        self.assertNotIn('";drop', q2)
        with self.assertRaises(ValueError):
            overpass_query("", "Austin")

    def test_parse_osm_public_only_dedupe_cap_no_invented_address(self):
        from kevoroom.outreach_desk import parse_osm_leads
        els = [{"tags": {"name": f"Shop {i}", "phone": "555"}}
               for i in range(60)]
        leads = parse_osm_leads(els, cap=10)
        self.assertEqual(len(leads), 10)
        self.assertEqual(leads[0].address, "")       # never invented
        self.assertFalse(leads[0].verified)          # gate will hold it
        self.assertIn("no_website", leads[0].signals)
        dup = parse_osm_leads([{"tags": {"name": "A"}},
                               {"tags": {"name": "a"}},
                               {"tags": {}}])
        self.assertEqual(len(dup), 1)

    def test_public_source_guard(self):
        from kevoroom.outreach_desk import public_source_guard
        self.assertEqual(public_source_guard("https://example.com/about"), [])
        self.assertTrue(public_source_guard("https://linkedin.com/in/x"))
        self.assertTrue(public_source_guard("ftp://example.com"))
        self.assertTrue(public_source_guard("https://user:pw@example.com"))

    def test_rank_and_grounded_draft_refuses_blind(self):
        from kevoroom.outreach_desk import draft_for, lead_score, rank_leads
        strong = p(signals={"no_website": (True, "OSM listing", 0.8),
                            "phone_only_booking": (True, "OSM", 0.7)})
        weak = p("w@x.example.test",
                 signals={"hiring": (True, "their site", 0.9)})
        self.assertEqual(rank_leads([weak, strong])[0], strong)
        self.assertGreater(lead_score(strong), lead_score(weak))
        d = draft_for(strong, "Online booking?", "Always&Forever",
                      "PO Box 1")
        self.assertIn("no website", d.body)
        self.assertIn("opt out", d.body.lower())
        self.assertEqual(pre_send_gate(d), [])
        with self.assertRaises(ValueError):
            draft_for(p(signals={}), "Offer", "Sender")
        with self.assertRaises(ValueError):   # low confidence = blind
            draft_for(p(signals={"no_website": (True, "OSM", 0.3)}),
                      "Offer", "Sender")


class RepliesAndSafety(unittest.TestCase):
    def test_reply_triage_and_opt_out_suppresses(self):
        from kevoroom.outreach_desk import classify_reply, handle_reply
        self.assertEqual(classify_reply("STOP"), "opt_out")
        self.assertEqual(classify_reply("BAJA por favor"), "opt_out")
        self.assertEqual(classify_reply("I will call my lawyer"),
                         "needs_human")
        self.assertEqual(classify_reply("Out of office until Monday"),
                         "auto_reply")
        self.assertEqual(classify_reply("Not interested, thanks"),
                         "not_interested")
        self.assertEqual(classify_reply("Interested, tell me more"),
                         "interested")
        self.assertEqual(classify_reply("hmm"), "needs_human")
        desk = Desk(); desk.add(good())
        self.assertEqual(handle_reply(desk, "a@x.example.test", "unsubscribe"),
                         "opt_out")
        self.assertEqual(desk.counts()["held"], 1)

    def test_warmup_ramp_and_bounce_kill_switch(self):
        from kevoroom.outreach_desk import record_bounces, warmup_allowance
        self.assertEqual([warmup_allowance(d) for d in (0, 1, 2, 9)],
                         [10, 15, 20, 20])
        desk = Desk()
        self.assertFalse(record_bounces(desk, sent=100, bounced=2))
        self.assertFalse(desk.paused)
        self.assertTrue(record_bounces(desk, sent=100, bounced=4))
        self.assertTrue(desk.paused)

    def test_suppression_export_import_round_trip(self):
        from kevoroom.outreach_desk import (export_suppression,
                                            import_suppression)
        desk = Desk(); desk.opt_out("A@x.example.test")
        desk2 = import_suppression(Desk(), export_suppression(desk))
        self.assertEqual(desk2.add(good()).status, "held")

    def test_batch_pack_and_pipeline_demo(self):
        from kevoroom.outreach_desk import batch_pack, pipeline_demo
        desk, pack = pipeline_demo()
        self.assertEqual(pack["counts"]["waiting"], 1)
        self.assertIn("NO SEND PATH", pack["markdown"])
        self.assertIn("Why picked:", pack["markdown"])
        self.assertIn("Ruiz Plumbing", pack["markdown"])
        desk.add(good(p("held@x.example.test", verified=False)))
        pack2 = batch_pack(desk)
        self.assertEqual(pack2["counts"]["held"], 1)
        self.assertIn("HELD", pack2["markdown"])   # whole batch shown
