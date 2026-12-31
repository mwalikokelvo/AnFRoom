"""Free Shelf gates: banned hosts, https, dupes, licence honesty.

Correction -> check: a piracy index or a dishonest licence label
entering the catalogue must fail here, not in review prose.
"""
import copy
import pathlib
import unittest

from kevoroom import free_shelf

ROOT = pathlib.Path(__file__).resolve().parent.parent


def poison(**over):
    entry = dict(free_shelf.ENTRIES[0])
    entry.update(over)
    return [entry]


class FreeShelfCatalogue(unittest.TestCase):
    def test_catalogue_validates_clean(self):
        self.assertEqual(free_shelf.validate_catalogue(), [])

    def test_seed_size_and_categories(self):
        self.assertTrue(90 <= len(free_shelf.ENTRIES) <= 130)
        counts = free_shelf.catalog()["counts"]
        self.assertEqual(set(counts), set(free_shelf.CATEGORIES))
        for cat, n in counts.items():
            self.assertGreaterEqual(n, 8, cat)

    def test_checked_date_pinned(self):
        self.assertTrue(all(e["checked"] == "2026-12-30"
                            for e in free_shelf.ENTRIES))

    def test_https_only_and_no_dupes(self):
        urls = [e["url"] for e in free_shelf.ENTRIES]
        ids = [e["id"] for e in free_shelf.ENTRIES]
        self.assertEqual(len(urls), len(set(urls)))
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(u.startswith("https://") for u in urls))

    def test_banned_list_covers_fmhy(self):
        self.assertGreaterEqual(len(free_shelf.BANNED_DOMAINS), 25)
        self.assertIn("fmhy.net", free_shelf.BANNED_DOMAINS)
        self.assertTrue(free_shelf.is_banned("https://fmhy.net/"))
        self.assertTrue(free_shelf.is_banned("https://www.fmhy.net/x"))

    def test_banned_poison_entries_fail(self):
        for url in ("https://fmhy.net/", "https://sub.fmhy.net/page",
                    "https://thepiratebay.org/", "https://nyaa.si/"):
            problems = free_shelf.validate_catalogue(poison(url=url))
            self.assertTrue(any("banned" in p for p in problems), url)

    def test_http_and_community_poison_fail(self):
        problems = free_shelf.validate_catalogue(
            poison(url="http://example.com/"))
        self.assertTrue(any("https" in p for p in problems))
        problems = free_shelf.validate_catalogue(
            poison(url="https://discord.com/invite/x"))
        self.assertTrue(any("community" in p for p in problems))
        problems = free_shelf.validate_catalogue(
            poison(url="https://www.reddit.com/r/selfhosted"))
        self.assertTrue(any("community" in p for p in problems))

    def test_duplicate_id_and_url_fail(self):
        entries = [dict(free_shelf.ENTRIES[0]),
                   dict(free_shelf.ENTRIES[0])]
        problems = free_shelf.validate_catalogue(entries)
        self.assertTrue(any("duplicate id" in p for p in problems))
        self.assertTrue(any("duplicate url" in p for p in problems))

    def test_licence_cost_gates(self):
        # Verify-on-site must pair with check, both directions.
        for licence, cost in (("verify-on-site", "free"),
                              ("open-source", "check"),
                              ("free-tier", "free"),
                              ("freemium", "free-tier")):
            problems = free_shelf.validate_catalogue(
                poison(licence=licence, cost=cost))
            self.assertTrue(problems, (licence, cost))
        # Honest pairings pass.
        for licence, cost in (("verify-on-site", "check"),
                              ("open-source", "free"),
                              ("free-tier", "free-tier"),
                              ("freemium", "freemium")):
            self.assertEqual(free_shelf.validate_catalogue(
                poison(licence=licence, cost=cost)), [])

    def test_no_fake_download(self):
        self.assertTrue(all(not e["download_allowed"]
                            for e in free_shelf.ENTRIES))
        problems = free_shelf.validate_catalogue(
            poison(download_allowed=True))
        self.assertTrue(any("download" in p for p in problems))

    def test_search_and_filter_actually_work(self):
        hits = free_shelf.catalog(query="wireguard")["entries"]
        self.assertTrue(any(e["id"] == "wireguard" for e in hits))
        privacy = free_shelf.catalog(category="privacy")["entries"]
        self.assertTrue(privacy)
        self.assertTrue(all(e["category"] == "privacy" for e in privacy))
        self.assertEqual(free_shelf.catalog(query="zzz-no-match")
                         ["entries"], [])
        with self.assertRaises(ValueError):
            free_shelf.catalog(category="movies")

    def test_panel_wired_beside_app_shelf(self):
        index = (ROOT / "kevoroom/static/index.html").read_text(encoding="utf-8")
        self.assertIn('id="free-shelf-app"', index)
        self.assertLess(index.index('id="app-shelf-app"'),
                        index.index('id="free-shelf-app"'))
        panel = (ROOT / "kevoroom/static/free-shelf.js").read_text(encoding="utf-8")
        self.assertIn("free_shelf_catalog", panel)
        self.assertIn("Open official site", panel)
        self.assertIn("noopener", panel)
        self.assertNotIn(".download", panel)
        self.assertNotIn('"Download', panel)
        server = (ROOT / "kevoroom/server.py").read_text(encoding="utf-8")
        self.assertIn('"/free-shelf.js"', server)
        self.assertIn('"free_shelf_catalog"', server)
        app = (ROOT / "kevoroom/static/app.js").read_text(encoding="utf-8")
        self.assertIn('"free-shelf-h"', app)
        self.assertIn('lazy("free-shelf.js"', app)


if __name__ == "__main__":
    unittest.main()
