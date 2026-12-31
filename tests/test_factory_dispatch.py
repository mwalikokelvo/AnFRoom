"""Factory Dispatch: skill plans + story Shorts, claims refused."""
import pathlib

import unittest

from kevoroom.factory_dispatch import (
    claim_check, skill_mastery_plan, story_shorts_pack, synthetic_proof)

ROOT = pathlib.Path(__file__).parent.parent


def _story(**over):
    spec = {
        "title": "The morning the bus left without me",
        "beats": ["The bus pulled away as I reached the corner",
                  "I walked the whole way and met an old friend",
                  "We now walk together every single morning"],
        "footage": [{"label": "my own phone clip of the street",
                     "source_type": "own"}],
        "original_value": "My own true story, told in my words, "
                          "over footage I filmed myself",
        "audio_plan": "my voiceover plus street ambience",
        "captions": True}
    spec.update(over)
    return spec


class FactoryDispatchTests(unittest.TestCase):
    def test_plan_is_30_days_and_minutes_add_up(self):
        for minutes in (10, 25, 45, 90, 240):
            plan = skill_mastery_plan({"skill": "piano", "level": "some",
                                       "minutes_per_day": minutes})
            assert len(plan["days"]) == 30
            assert plan["total_minutes"] == minutes * 30
            for day in plan["days"]:
                assert sum(day["split"].values()) == minutes
                assert day["drill"] and day["unconventional_prompt"]
            assert "Day 29" in plan["markdown"]
            assert len(plan["beginner_mistakes_checklist"]) >= 6
        plan = skill_mastery_plan({"skill": "Spanish conversation",
                                   "level": "beginner",
                                   "minutes_per_day": 45})
        assert "no top-1%" in plan["honest_label"]
        assert "Do not promise" in plan["copy_ready_prompt"]


    def test_plan_hostile_inputs_refused(self):
        for spec in (
                {"skill": "make $51,000 a month", "minutes_per_day": 45},
                {"skill": "piano", "goal": "guaranteed top 1%",
                 "minutes_per_day": 45},
                {"skill": "piano", "level": "guru", "minutes_per_day": 45},
                {"skill": "piano", "minutes_per_day": 5},
                {"skill": "piano", "minutes_per_day": True},
                {"skill": "piano", "minutes_per_day": 45,
                 "income": 51000},
                {"skill": "", "minutes_per_day": 45}):
            with self.assertRaises(ValueError):
                skill_mastery_plan(spec)


    def test_story_pack_timed_captions_sound_and_shots(self):
        pack = story_shorts_pack(_story())
        assert pack["checks"] == {
            "own_or_licensed_only": True, "original_value_named": True,
            "sound_always": True, "captions_word_cued": True,
            "no_income_claim": True}
        assert pack["shots"][0]["label"] == "hook"
        assert pack["est_seconds"] > 0
        starts = [c["start_s"] for c in pack["captions"]]
        assert starts == sorted(starts)
        assert all(c["end_s"] > c["start_s"] for c in pack["captions"])
        assert all(len(c["text"].split()) <= 4 for c in pack["captions"])
        assert "manual" in pack["manual"]
        assert "Shot list" in pack["markdown"]
        licensed = story_shorts_pack(_story(footage=[{
            "label": "stock street clip", "source_type": "licensed",
            "licence_note": "stock licence held, receipt on file"}]))
        assert licensed["footage"][0]["source_type"] == "licensed"


    def test_story_gate_refuses_unlicensed_pulled_and_silent(self):
        bad = [
            _story(footage=[{"label": "viral clip",
                             "source_type": "unlicensed"}]),
            _story(footage=[{"label": "clip pulled from the internet",
                             "source_type": "own"}]),
            _story(footage=[{"label": "https://example.com/clip.mp4",
                             "source_type": "own"}]),
            _story(footage=[{"label": "stock clip",
                             "source_type": "licensed"}]),
            _story(footage=[{"label": "old film",
                             "source_type": "public_domain",
                             "licence_note": "x"}]),
            _story(audio_plan="silent"),
            _story(audio_plan="none"),
            _story(captions=False),
            _story(original_value="footage"),
            _story(beats=["only one beat here"]),
            _story(upload=True),
        ]
        for spec in bad:
            with self.assertRaises(ValueError):
                story_shorts_pack(spec)


    def test_fake_income_claim_never_generated(self):
        with self.assertRaises(ValueError):
            story_shorts_pack(_story(
                beats=["I made $51,000 last month doing this",
                       "second beat of the story here",
                       "third beat of the story here"]))
        check = claim_check()
        assert "unverified anecdote" in check["claim_label"]
        assert "45%" in check["official_structure"]
        views = [r["views_needed_for_51000_usd"]
                 for r in check["views_math"]]
        assert views == sorted(views, reverse=True)
        assert views[0] > 1_000_000_000  # at $0.03 RPM: 1.7B views
        assert all("unofficial" in r["source"]
                   for r in check["views_math"])


    def test_synthetic_proof_and_wiring_tracker_free(self):
        proof = synthetic_proof()
        assert proof == {"plan_days": 30, "plan_total_minutes": 1350,
                         "story_shots": 4,
                         "caption_chunks": proof["caption_chunks"],
                         "unlicensed_refused": True}
        assert proof["caption_chunks"] >= 8
        js = (ROOT / "kevoroom" / "static" /
              "factory-dispatch.js").read_text(encoding="utf-8")
        for needle in ("fetch(", "XMLHttpRequest", "sendBeacon",
                       "WebSocket", "http://", "https://"):
            assert needle not in js, needle
        assert "min-height:48px" in js
        assert "textContent" in js and "innerHTML" not in js
        server = ROOT / "kevoroom" / "server.py"
        index = ROOT / "kevoroom" / "static" / "index.html"
        if server.exists() and index.exists():
            src = server.read_text(encoding="utf-8")
            for needle in ("factory_skill_plan", "factory_story_shorts",
                           "factory_claim_check", "/factory-dispatch.js"):
                assert needle in src, needle
            html = index.read_text(encoding="utf-8")
            assert "factory-dispatch-app" in html
            # Lazy on first More open (shell caps restored,
            # SPEED.md): loader in app.js, no defer tag in index.
            assert 'src="/factory-dispatch.js"' not in html
            app = (ROOT / "kevoroom" / "static" / "app.js").read_text(
                encoding="utf-8")
            assert 'lazy("factory-dispatch.js"' in app
