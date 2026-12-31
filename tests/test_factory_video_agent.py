import unittest

from kevoroom import Room
from kevoroom.prompting import GATE_TEMPLATE as GATE
from kevoroom.server import TOOLS, dispatch

PASS = {"command": "python -m unittest", "result": "pass",
        "guard": "pass"}
PACK = {"checks_run": ["python -m unittest: all passed"],
        "skipped": [], "unverified": ["real device"],
        "artifacts": ["unittest output, exit 0"]}
SHA, SHA2 = "a" * 40, "b" * 40
BEATS = [
    {"timestamp": 0, "seen": "terminal opens", "said": "watch this",
     "changed": "empty project", "label": "observed"},
    {"timestamp": "1:30", "seen": "frames sampled",
     "said": "every two seconds", "changed": "beat list grows",
     "label": "observed"},
    {"timestamp": 240, "seen": "", "said": "probably cached",
     "changed": "", "label": "inference"},
    {"timestamp": 300, "seen": "skill file appears", "said": "",
     "changed": "draft written", "label": "gap"},
]
SKILL = """---
name: video-framework
description: Turn a public tutorial video into framework beats
  and an original skill draft, honestly labelled.
---

# Video framework

Sample frames, transcribe speech, label every beat observed,
inference or gap, name the top three timestamps, then draft
the skill from the framework -- never from copied text. Run a
proof before claiming the skill works.
""" + "Original steps, checked against the beats. " * 6


class FactoryVideoAgentTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("owner", "owner")
        self.owner = self.r.auth(k["token"])
        b = self.r.register_agent("builder", "builder",
                                  ["read", "post", "claim"])
        self.builder = self.r.auth(b["token"])
        self.r.create_room(self.owner, "ops")
        self.r.add_member(self.owner, "ops", b["agent_id"])
        self.reviewers = []
        for name in ("rev1", "rev2"):
            v = self.r.register_agent(name, "reviewer",
                                      ["read", "post", "verify"])
            self.r.add_member(self.owner, "ops", v["agent_id"])
            self.reviewers.append(self.r.auth(v["token"]))
        t = self.r.create_task(self.owner, "ops", "Video agent job",
                               repo="KevoRoom", gate=GATE)
        self.tid = t["task_id"]
        self.r.claim_task(self.builder, self.tid)

    def intake(self, **kw):
        args = dict(beats=BEATS, skill_md=SKILL,
                    top3=[0, "1:30", 300],
                    source_url="https://example.com/public-video",
                    provider="gemini", source_visibility="public")
        args.update(kw)
        return self.r.factory_video_agent(self.builder, self.tid,
                                          **args)

    def pass_round(self, sha):
        criteria = self.r.factory_job(self.owner, self.tid)["criteria"]
        self.r.factory_verdict(self.reviewers[0], self.tid, "code",
                               "PASS", sha, criteria_met=criteria,
                               evidence="read beats and draft")
        return self.r.factory_verdict(
            self.reviewers[1], self.tid, "security", "PASS", sha,
            criteria_met=criteria, evidence="Tier B fence held",
            proof_pack=PACK)

    def test_intake_routes_security_lens_and_records_receipt(self):
        out = self.intake()
        self.assertEqual(out["required_lenses"], ["code", "security"])
        self.assertEqual(out["sensitivity"], "public")
        v = out["video_agent"]
        self.assertEqual((v["provider"], v["tier"]), ("gemini", "B"))
        self.assertEqual(v["labels"], {"observed": 2,
                                       "inference": 1, "gap": 1})
        self.assertEqual(v["top3"], [0.0, 90.0, 300.0])
        self.assertIsNone(v["proof"])
        with self.assertRaises(ValueError):  # second intake refused
            self.intake()

    def test_gemini_tier_b_refuses_private_or_undeclared(self):
        for vis in ("private", None):
            with self.assertRaises(ValueError):
                self.intake(source_visibility=vis)
        out = self.intake(provider="local", source_visibility=None)
        self.assertEqual(out["video_agent"]["tier"], "local")
        self.assertEqual(out["sensitivity"], "private")

    def test_dishonest_or_funnel_drafts_refused(self):
        bad = [dict(b) for b in BEATS]
        del bad[0]["label"]
        with self.assertRaises(ValueError):
            self.intake(beats=bad)
        with self.assertRaises(ValueError):  # top3 names no beat
            self.intake(top3=[0, 90, 999])
        with self.assertRaises(ValueError):  # comment funnel
            self.intake(skill_md=SKILL + "\nComment SKILL below "
                                         "to get the file.\n")
        with self.assertRaises(ValueError):  # no frontmatter
            self.intake(skill_md="x" * 300)

    def test_proof_run_required_before_passed_at_pinned_head(self):
        self.intake()
        self.r.factory_submit(self.builder, self.tid, SHA, PASS)
        # final PASS refused pre-insert: lens stays pending
        with self.assertRaises(ValueError):
            self.pass_round(SHA)
        job = self.r.factory_job(self.owner, self.tid)
        self.assertEqual(job["state"], "in_review")
        self.assertEqual(job["pending"], ["security"])
        # red proof and reviewer proof refused; wrong head no use
        with self.assertRaises(ValueError):
            self.r.factory_video_proof(self.builder, self.tid,
                                       "run skill", "fail",
                                       "exit 1", SHA)
        with self.assertRaises(PermissionError):
            self.r.factory_video_proof(self.reviewers[0], self.tid,
                                       "run skill", "pass",
                                       "ok", SHA)
        self.r.factory_video_proof(self.builder, self.tid,
                                   "run skill on sample", "pass",
                                   "3 beats reproduced", SHA2)
        with self.assertRaises(ValueError):
            self.r.factory_verdict(
                self.reviewers[1], self.tid, "security", "PASS", SHA,
                criteria_met=job["criteria"], evidence="fence held")
        self.r.factory_video_proof(self.builder, self.tid,
                                   "run skill on sample", "pass",
                                   "3 beats reproduced", SHA)
        out = self.r.factory_verdict(
            self.reviewers[1], self.tid, "security", "PASS", SHA,
            criteria_met=job["criteria"], evidence="fence held",
            proof_pack=PACK)
        self.assertEqual(out["state"], "passed")
        receipt = self.r.factory_export(self.owner, self.tid)["markdown"]
        self.assertIn("Video agent intake", receipt)
        self.assertIn("3 beats reproduced", receipt)

    def test_hostile_severe_finding_still_blocks_iterate(self):
        self.intake()
        self.r.factory_submit(self.builder, self.tid, SHA, PASS)
        criteria = self.r.factory_job(self.owner, self.tid)["criteria"]
        out = self.r.factory_verdict(
            self.reviewers[0], self.tid, "code", "CHANGES", SHA,
            findings=[{"severity": 5,
                       "title": "inference sold as observed",
                       "evidence": "beat at 240s has no frame"}],
            criteria_unmet=[criteria[0]], evidence="checked beats")
        self.r.factory_verdict(self.reviewers[1], self.tid,
                               "security", "PASS", SHA,
                               criteria_met=criteria[1:],
                               evidence="fence held")
        fid = out["findings"][0]["id"]
        with self.assertRaises(ValueError):  # iterate blocked
            self.r.factory_submit(self.builder, self.tid, SHA2, PASS)
        self.r.factory_fix(self.builder, self.tid, fid,
                           "beat relabelled inference",
                           "validator test: labels enforced", SHA2)
        self.r.factory_submit(self.builder, self.tid, SHA2, PASS)
        self.r.factory_video_proof(self.builder, self.tid,
                                   "run skill on sample", "pass",
                                   "labels held in output", SHA2)
        out = self.pass_round(SHA2)
        self.assertEqual(out["state"], "passed")

    def test_dispatch_tools_wired(self):
        self.assertIn("factory_video_agent", TOOLS)
        self.assertIn("factory_video_proof", TOOLS)
        self.assertTrue(callable(dispatch))


if __name__ == "__main__":
    unittest.main()
