"""Speed budget + regression guards (SPEED.md). Runs inside the
existing suite: no extra CI job, no network beyond loopback."""
import gzip, http.client, json, socket, threading, time, unittest
import urllib.request
from http.server import ThreadingHTTPServer
from anfroom import Room
from anfroom.prompting import GATE_TEMPLATE as GATE
from anfroom.hardening import RateLimiter, WebPolicy
from anfroom.server import STATIC, _static, make_handler

# Shell text the phone PWA pays on a cold load. Measured Dec 17:
# 132,043 raw / ~35,600 gzipped (142,308 / 38,387 after the bot
# UI landed). Dec 25: brief-ACK tracker + fleet-health gates
# (9 proof tables/forms, forms generated from JS specs after a
# compaction pass) measured 181,928 raw / 48,831 gzipped; raw
# budget raised to 190,000 with the gzip budget -- the actual
# cold-load cost -- unchanged. Budget leaves room to build, not
# room to quietly double. Dec 26 full revisit landed replay,
# room-doctor, retention, reel and ack panels: measured 197,257
# raw / 53,115 gzipped; raw budget raised to 205,000, gzip
# budget -- the actual cold-load cost -- still unchanged.
# Dec 28 one-tap in-app download dialog + app-shelf/self-improve/
# agent-guard/key-shield panels: main raised these budgets to
# 230,000/61,000 (measured 223,009/59,979). The #152 refresh
# restores 205,000/55,300 instead of keeping the raise: the update
# dialog moved verbatim to lazy update.js (loaded only when an
# update is available) and More-group automation/public-stop
# handlers to lazy more.js. No feature trimmed; measured after:
# 202,360 raw / 54,996 gzipped.
SHELL = ("index.html", "app.js", "styles.css", "motion.js", "motion.css")
# Landing-8 refresh (Dec 28): main then raised shell again to
# 230,000/62,000 (stack-desk section; shell measured 61,587
# gzipped) and deferred to 60,500/20,800, with seven-layers/
# drift-gates/paved-paths/factory-dispatch/fresh-probe deferred
# but unaccounted and stack-desk.js not even served (404, yet
# SW-precached). Refresh restores the original 205,000/55,000
# shell cap -- the branch's interim 55,300 left only 4 bytes of
# margin against 55,000 -- by externalizing, never trimming or
# raising: all six new panels lazy on first More open (paved/
# fresh/factory join More like main's seven/stack/drift instead
# of sitting unmapped on overview), and the Code-group Lanes +
# Gate code moved verbatim from app.js to lazy code.js, loaded
# on first Code open, dashboard reaching its renderers via
# globalThis. Measured after: 197,786 raw / 54,375 gzipped
# (margin 7,214/625). SW bumped to v13, past main's v12; lazy
# panels are not SW-precached.
RAW_BUDGET, GZIP_BUDGET = 205_000, 55_000
# Deferred scripts still cost cold-load bytes (and ride the SW
# cache), so they are accounted explicitly instead of hiding
# outside the shell budget. All deferred scripts measured Dec 27
# (functioning-honesty round): intake + workflow-files +
# listing-pack + portable + partner-runs + twins (Dec 27 open-twins)
# gzipped. The shell budget above was NOT raised for them.
# Dec 27 partner-runs round: deferred measured 47,700 raw /
# 16,194 gzipped (main headroom was 36 gzipped bytes); raw cap
# unchanged, gzip cap raised to 16,400.
DEFERRED = ("intake.js", "workflow-files.js",
            "portable.js", "partner-runs.js", "twins.js",
            "mobile-nav.js")  # bottom-tab scroll-hide; shell
# 200,348/54,676 and deferred 43,352/14,732 measured on the
# combined tree (with proof-pack QC + bootstrap fixes), caps unchanged
# Main raised deferred to 56,500/19,400 for key-shield.js; the
# refresh makes key-shield (and agent-guard/self-improve/app-shelf,
# deferred but unaccounted on main) lazy-on-More-open instead, so
# the 48,000/16,400 cap stands. Measured 47,996/16,272. #169 owner
# fence: listing-pack (+73 raw) would bust the 4-byte deferred raw
# margin, so it moves deferred -> lazy-on-first-More-open (its
# section is in More); deferred cap unchanged, measured after
# 41,708/13,931, listing-pack 6,533/2,419 under its lazy cap.
DEFERRED_RAW_BUDGET, DEFERRED_GZIP_BUDGET = 48_000, 16_400
# Lazy-on-first-open / opt-in scripts: not cold load, not precached,
# still accounted with their own caps instead of hiding outside
# budgets. Combined tuple cap is the exact sum; per-file caps are
# asserted separately so no file can eat another's headroom.
# account-sync: signed-in device or section open (29,152/8,388).
# toolbox 9,360/3,155. more: More-group panels moved out of the
# shell Dec 28 (15,367/4,546 after automation/public-stop joined).
# analytics/tips/security-desk/agent-guard/self-improve/app-shelf/
# key-shield: lazy on group open (2,725/929, 1,927/798, 2,955/1,271,
# 6,829/2,345, 4,380/1,668, 6,248/2,225, 8,154/2,892).
# update: dialog loaded only when an update is available
# (13,348/4,369, cap 13,700/4,500); one-tap in-app download,
# never rerouted. Receipt figures are asserted against the
# measured bytes below so they cannot go stale/false again.
# code: Code-group Lanes + Gate verbatim from app.js (11,207/3,431),
# lazy on first Code open. seven-layers/stack-desk/drift-gates/
# paved-paths/fresh-probe/factory-dispatch: main's Dec 28 panels,
# lazy on first More open (5,847/2,172, 4,227/1,622, 6,196/2,213,
# 17,650/5,649, 19,125/6,329, 16,417/5,949).
LAZY = ("account-sync.js", "toolbox.js", "more.js", "code.js",
        "analytics.js", "tips.js", "security-desk.js",
        "agent-guard.js", "self-improve.js", "app-shelf.js",
        "key-shield.js", "update.js", "update.css", "seven-layers.js",
        "stack-desk.js", "drift-gates.js", "paved-paths.js",
        "fresh-probe.js", "factory-dispatch.js", "signal.js",
        "listing-pack.js", "decisions.js", "control-room.js",
        "bridge.js", "retention.js", "fleet-board.js",
        "nav.css", "nav.js", "ack-forms.js",
        "folderlib.js", "moderation.js", "bootstrap.js",
        "live-board.js", "live-board.css")
LAZY_CAPS = {"account-sync.js": (31_000, 9_000),
             "toolbox.js": (9_500, 3_300),
             "more.js": (16_000, 4_900),
             "analytics.js": (3_000, 1_100),
             "tips.js": (2_200, 950),
             "security-desk.js": (3_300, 1_500),
             "agent-guard.js": (7_300, 2_700),
             "self-improve.js": (4_800, 2_000),
             "app-shelf.js": (6_700, 2_600),
             "key-shield.js": (8_600, 3_200),
             "update.js": (13_700, 4_500),
             # update.css: popup-only styles, lazy with update.js so
             # the shell cap stands (measured ~700/320)
             "update.css": (900, 420),
             "code.js": (11_800, 3_700),
             "seven-layers.js": (6_200, 2_400),
             "stack-desk.js": (4_600, 1_850),
             "drift-gates.js": (6_600, 2_450),
             "paved-paths.js": (18_500, 6_100),
             "fresh-probe.js": (20_000, 6_800),
             "factory-dispatch.js": (17_300, 6_400),
             "signal.js": (5_000, 2_000),
             "listing-pack.js": (7_000, 2_600),
             "decisions.js": (12_000, 4_000),
             # control-room: lazy on first Work open (13,087/3,941 measured; ~25B headroom)
             "control-room.js": (13_112, 3_966),
             "bridge.js": (3_800, 1_500),
             # retention: handler externalized Dec 30 merge of
             # control-room + bridge union (shell was 55,052 gz,
             # 52 over cap); lazy on first Work open (1,104/586)
             "retention.js": (1_400, 700),
             # fleet-board: lazy on first More open, panel copy
             # externalized from index.html so the shell cap stands
             # (8,026/2,967 measured; shell 200,788/54,950)
             "fleet-board.js": (9_100, 3_450),
             # nav varieties + Dark: css/js lazy on first non-Bar
             # pick or Dark on (6,446/1,925 and 3,961/1,583);
             # ack-forms verbatim from app.js, lazy on first Work
             # open, so shell cap stands (9,336/2,707; shell after
             # 196,959/54,379, caps not raised)
             "nav.css": (6_800, 2_050),
             "nav.js": (4_150, 1_700),
             "ack-forms.js": (9_800, 2_900),
             # folderlib (#182 refresh): folder agents + tool
             # allowlists + prompt library, lazy on first More
             # open instead of the branch's deferred+precache
             # (deferred cap stands); measured 9,163/3,183
             "folderlib.js": (9_600, 3_400),
             # moderation: queue renderer externalized verbatim
             # from app.js Dec 31 (folderlib+fleet union shell was
             # 55,026 gz, 26 over cap); lazy on first More open,
             # measured 3,270/1,034, shell after 198,397/54,442
             "moderation.js": (3_600, 1_200),
             # bootstrap: first-run only, lazy when /health says
             # required; createElement/textContent form measured
             # 1,761/883, shell after 199,603/54,500 (cap stands)
             "bootstrap.js": (1_900, 980),
             # live-board: loaded on first signed-in dashboard only
             # (never signed-out cold load); measured 14,669/5,136
             # + css 1,813/807, shell 54,685 gz (cap stands)
             "live-board.js": (15_200, 5_400),
             "live-board.css": (2_000, 900)}
LAZY_RAW_BUDGET = sum(c[0] for c in LAZY_CAPS.values())
LAZY_GZIP_BUDGET = sum(c[1] for c in LAZY_CAPS.values())


class SpeedTest(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("owner", "owner")
        self.owner = self.r.auth(k["token"]); self.token = k["token"]
        c = self.r.register_agent("codex", "builder", ["read", "post", "claim"])
        self.codex = self.r.auth(c["token"])
        o = self.r.register_agent("outsider", "builder", ["read"])
        self.outsider = self.r.auth(o["token"])
        self.r.create_room(self.owner, "ops")
        self.r.add_member(self.owner, "ops", c["agent_id"])

    def test_hot_paths_are_indexed_not_scans(self):
        names = {x[0] for x in self.r.db.execute(
            "SELECT name FROM sqlite_master WHERE type='index'")}
        for idx in ("idx_messages_room_created", "idx_tasks_room_created",
                    "idx_tasks_status_updated", "idx_tasks_owner_status",
                    "idx_members_agent", "idx_decisions_outcome_created",
                    "idx_decisions_approver"):
            self.assertIn(idx, names)
        plan = " ".join(x[3] for x in self.r.db.execute(
            "EXPLAIN QUERY PLAN SELECT * FROM messages WHERE room_id=? "
            "ORDER BY created DESC LIMIT 50", ("x",)))
        self.assertIn("idx_messages_room_created", plan)
        self.assertNotIn("SCAN messages", plan)

    def test_presence_claim_visibility_unchanged(self):
        t = self.r.create_task(self.owner, "ops", "Build thing", gate=GATE)
        self.r.claim_task(self.codex, t["task_id"])
        claim = lambda actor: next(p["current_claim"] for p in
                                   self.r.presence(actor)
                                   if p["name"] == "codex")
        self.assertEqual(claim(self.owner), "Build thing")
        self.assertEqual(claim(self.codex), "Build thing")  # self
        self.assertIsNone(claim(self.outsider))  # not a member
        # A non-owner member of the room sees it too (the batched
        # membership set, not the old per-agent _is_member query).
        m = self.r.register_agent("teammate", "builder", ["read"])
        self.r.add_member(self.owner, "ops", m["agent_id"])
        self.assertEqual(claim(self.r.auth(m["token"])), "Build thing")
        # #105 future-heartbeat guard survives the rewrite, both places:
        # the main loop and the paused self-only branch.
        future = int(time.time()) + 86400
        self.r.db.execute("UPDATE agents SET last_heartbeat=?", (future,))
        self.r.db.commit()
        self.assertFalse(any(p["online"] for p in self.r.presence(self.owner)))
        self.r.set_pause(self.owner, "agent", self.outsider["id"], True)
        paused = self.r.presence(self.outsider)
        self.assertEqual(len(paused), 1); self.assertFalse(paused[0]["online"])

    def test_task_pagination_is_opt_in(self):
        for i in range(5):
            self.r.create_task(self.owner, "ops", f"task {i}", gate=GATE)
        self.assertEqual(len(self.r.list_tasks(self.owner, "ops")), 5)
        page = self.r.list_tasks(self.owner, "ops", limit=2, offset=2)
        self.assertEqual([t["title"] for t in page], ["task 2", "task 3"])
        self.assertEqual(len(self.r.list_tasks(self.owner, limit=99999)), 5)

    def test_shell_budget(self):
        raw = sum((STATIC / n).stat().st_size for n in SHELL)
        gz = sum(len(_static(n)[1]) for n in SHELL)
        self.assertLessEqual(raw, RAW_BUDGET, f"shell {raw} raw bytes")
        self.assertLessEqual(gz, GZIP_BUDGET, f"shell {gz} gzipped bytes")

    def test_deferred_intake_is_accounted_not_hidden(self):
        raw = sum((STATIC / n).stat().st_size for n in DEFERRED)
        gz = sum(len(_static(n)[1]) for n in DEFERRED)
        self.assertLessEqual(raw, DEFERRED_RAW_BUDGET,
                             f"deferred {raw} raw bytes")
        self.assertLessEqual(gz, DEFERRED_GZIP_BUDGET,
                             f"deferred {gz} gzipped bytes")
        # Named total cold-load cost: shell + deferred, both capped.
        shell_raw = sum((STATIC / n).stat().st_size for n in SHELL)
        self.assertLessEqual(shell_raw + raw,
                             RAW_BUDGET + DEFERRED_RAW_BUDGET)

    def test_lazy_account_sync_is_accounted_not_hidden(self):
        raw = (STATIC / "account-sync.js").stat().st_size
        gz = len(_static("account-sync.js")[1])
        cap_raw, cap_gz = LAZY_CAPS["account-sync.js"]
        self.assertLessEqual(raw, cap_raw, f"account-sync {raw} raw")
        self.assertLessEqual(gz, cap_gz, f"account-sync {gz} gzipped")
        index = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('<script src="/account-sync.js" defer>', index)
        sw = (STATIC / "sw.js").read_text(encoding="utf-8")
        self.assertNotIn("account-sync.js", sw)

    def test_lazy_toolbox_is_accounted_not_hidden(self):
        raw = (STATIC / "toolbox.js").stat().st_size
        gz = len(_static("toolbox.js")[1])
        cap_raw, cap_gz = LAZY_CAPS["toolbox.js"]
        self.assertLessEqual(raw, cap_raw, f"toolbox {raw} raw bytes")
        self.assertLessEqual(gz, cap_gz, f"toolbox {gz} gzipped bytes")
        index = (STATIC / "index.html").read_text()
        sw = (STATIC / "sw.js").read_text()
        app = (STATIC / "app.js").read_text()
        self.assertNotIn('src="/toolbox.js"', index)  # not cold load
        self.assertNotIn('"/toolbox.js"', sw)  # not precached
        self.assertIn('"toolbox-h"', app)  # mapped to a rail group
        self.assertIn('lazy("toolbox.js"', app)  # lazy loader present

    def test_lazy_combined_tuple_within_summed_caps(self):
        raw = sum((STATIC / n).stat().st_size for n in LAZY)
        gz = sum(len(_static(n)[1]) for n in LAZY)
        self.assertLessEqual(raw, LAZY_RAW_BUDGET, f"lazy {raw} raw")
        self.assertLessEqual(gz, LAZY_GZIP_BUDGET, f"lazy {gz} gzipped")

    def test_lazy_signal_is_accounted_not_hidden(self):
        raw = (STATIC / "signal.js").stat().st_size
        gz = len(_static("signal.js")[1])
        cap_raw, cap_gz = LAZY_CAPS["signal.js"]
        self.assertLessEqual(raw, cap_raw, f"signal {raw} raw")
        self.assertLessEqual(gz, cap_gz, f"signal {gz} gzipped")
        index = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('<script src="/signal.js" defer>', index)
        sw = (STATIC / "sw.js").read_text(encoding="utf-8")
        self.assertNotIn("signal.js", sw)

    def test_lazy_listing_pack_is_accounted_not_hidden(self):
        raw = (STATIC / "listing-pack.js").stat().st_size
        gz = len(_static("listing-pack.js")[1])
        cap_raw, cap_gz = LAZY_CAPS["listing-pack.js"]
        self.assertLessEqual(raw, cap_raw, f"listing-pack {raw} raw")
        self.assertLessEqual(gz, cap_gz, f"listing-pack {gz} gzipped")
        self.assertNotIn("listing-pack.js", DEFERRED)
        index = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('src="/listing-pack.js"', index)
        sw = (STATIC / "sw.js").read_text(encoding="utf-8")
        self.assertNotIn("listing-pack.js", sw)
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn('lazy("listing-pack.js","lp-form"', app)

    def test_lazy_decisions_is_accounted_not_hidden(self):
        raw = (STATIC / "decisions.js").stat().st_size
        gz = len(_static("decisions.js")[1])
        cap_raw, cap_gz = LAZY_CAPS["decisions.js"]
        self.assertLessEqual(raw, cap_raw, f"decisions {raw} raw")
        self.assertLessEqual(gz, cap_gz, f"decisions {gz} gzipped")
        self.assertNotIn("decisions.js", DEFERRED)
        index = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('src="/decisions.js"', index)
        sw = (STATIC / "sw.js").read_text(encoding="utf-8")
        self.assertNotIn("decisions.js", sw)
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn('lazy("decisions.js","decisions-app"', app)
        self.assertIn('"decisions-h"', app)

    def test_lazy_update_is_accounted_not_hidden(self):
        raw = (STATIC / "update.js").stat().st_size
        gz = len(_static("update.js")[1])
        cap_raw, cap_gz = LAZY_CAPS["update.js"]
        self.assertLessEqual(raw, cap_raw, f"update {raw} raw")
        self.assertLessEqual(gz, cap_gz, f"update {gz} gzipped")
        self.assertNotIn("update.js", DEFERRED)
        index = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('src="/update.js"', index)
        sw = (STATIC / "sw.js").read_text(encoding="utf-8")
        self.assertNotIn("update.js", sw)
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        # Loaded only when an update is actually available.
        self.assertIn("showUpdateLazy", app)
        self.assertIn('s.src = "/update.js"', app)
        # Proof-pack receipt must carry the measured figures and
        # the unraised caps, for update.js and its popup CSS.
        receipt = (STATIC.parents[1] / "proof-pack" /
                   "update-popup-receipt.txt").read_text(
                       encoding="utf-8")
        self.assertIn(f"update.js {raw:,}/{gz:,}", receipt)
        self.assertIn(f"(cap {cap_raw:,}/{cap_gz:,}", receipt)
        css_raw = (STATIC / "update.css").stat().st_size
        css_gz = len(_static("update.css")[1])
        css_cap = LAZY_CAPS["update.css"]
        self.assertIn(f"update.css {css_raw:,}/{css_gz:,}", receipt)
        self.assertIn(f"(cap {css_cap[0]:,}/{css_cap[1]:,}", receipt)

    def test_every_lazy_file_capped_not_precached_not_deferred(self):
        index = (STATIC / "index.html").read_text(encoding="utf-8")
        sw = (STATIC / "sw.js").read_text(encoding="utf-8")
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        for name in LAZY:
            raw = (STATIC / name).stat().st_size
            gz = len(_static(name)[1])
            cap_raw, cap_gz = LAZY_CAPS[name]
            self.assertLessEqual(raw, cap_raw, f"{name} {raw} raw")
            self.assertLessEqual(gz, cap_gz, f"{name} {gz} gzipped")
            self.assertNotIn(f'src="/{name}"', index, name)
            self.assertNotIn(f'"/{name}"', sw, name)
            loader = app + (STATIC / "update.js").read_text(
                encoding="utf-8")
            self.assertIn(name, loader, name)  # a loader names it

    def test_static_gzip_etag_and_api_stays_no_store(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.r))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            req = urllib.request.Request(base + "/app.js",
                                         headers={"Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = resp.read(); etag = resp.headers["ETag"]
                self.assertEqual(resp.headers["Content-Encoding"], "gzip")
                self.assertEqual(resp.headers["Cache-Control"], "no-cache")
                self.assertEqual(gzip.decompress(body),
                                 (STATIC / "app.js").read_bytes())
                self.assertLess(len(body), len(gzip.decompress(body)) // 2)
            req = urllib.request.Request(base + "/app.js",
                                         headers={"If-None-Match": etag})
            try:
                urllib.request.urlopen(req, timeout=5); self.fail("want 304")
            except urllib.error.HTTPError as e:
                self.assertEqual(e.code, 304); self.assertEqual(e.read(), b"")
            # API JSON: never cached, never compressed.
            req = urllib.request.Request(
                base + "/api/whoami", data=b'{"args":{}}', method="POST",
                headers={"Content-Type": "application/json",
                         "Accept-Encoding": "gzip",
                         "Authorization": "Bearer " + self.token})
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.headers["Cache-Control"], "no-store")
                self.assertIsNone(resp.headers.get("Content-Encoding"))
                self.assertEqual(json.loads(resp.read())["name"], "owner")
        finally:
            srv.shutdown(); srv.server_close()


    def _serve(self, limiter=None, policy=None):
        srv = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_handler(self.r, limiter=limiter,
                         policy=policy or WebPolicy({})))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close); self.addCleanup(srv.shutdown)
        return srv.server_address[1]

    def test_429_retry_after_and_static_304_share_headers(self):
        # #104 cache/ETag and #105 Retry-After go through one _headers
        # extra type; pin both on one keep-alive connection.
        port = self._serve(RateLimiter({"default": (1, 60)},
                                       clock=lambda: 1000.0))
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(conn.close)
        auth = {"Content-Type": "application/json",
                "Authorization": "Bearer " + self.token}
        conn.request("POST", "/api/whoami", '{"args":{}}', auth)
        resp = conn.getresponse(); self.assertEqual(resp.status, 200)
        resp.read()
        conn.request("POST", "/api/whoami", '{"args":{}}', auth)
        resp = conn.getresponse()
        self.assertEqual(resp.status, 429)
        self.assertEqual(resp.getheader("Retry-After"), "61")
        self.assertEqual(resp.getheader("Cache-Control"), "no-store")
        self.assertIsNone(resp.getheader("Connection"))  # body read
        resp.read()
        conn.request("GET", "/app.js")
        resp = conn.getresponse(); self.assertEqual(resp.status, 200)
        etag = resp.getheader("ETag"); resp.read()
        self.assertTrue(etag)
        conn.request("GET", "/app.js", headers={"If-None-Match": etag})
        resp = conn.getresponse()
        self.assertEqual(resp.status, 304)
        self.assertEqual(resp.getheader("ETag"), etag)
        self.assertEqual(resp.getheader("Cache-Control"), "no-cache")
        self.assertEqual(resp.read(), b"")

    def test_unread_body_rejects_close_the_connection(self):
        # Keep-alive must never parse an unread body as the next request.
        port = self._serve()
        bearer = "Authorization: Bearer " + self.token + "\r\n"
        cases = [
            (403, "POST /api/whoami HTTP/1.1\r\nHost: evil.example\r\n"
                  + bearer + "Content-Length: 2\r\n\r\n{}"),
            (400, "POST /api/whoami HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  + bearer + "Transfer-Encoding: chunked\r\n\r\n"
                  "2\r\n{}\r\n0\r\n\r\n"),
            (400, "POST /api/whoami HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  + bearer + "Content-Length: 1000001\r\n\r\n{}"),
            (400, "POST /api/whoami HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  + bearer + "Content-Length: abc\r\n\r\n{}"),
            (405, "PUT /api/whoami HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  "Content-Length: 2\r\n\r\n{}"),
            (200, "GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  "Content-Length: 2\r\n\r\n{}"),
            # Stdlib 501: send_error alone never closed the socket.
            (501, "TRACE /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  "Content-Length: 2\r\n\r\n{}"),
        ]
        for want, raw in cases:
            with socket.create_connection(("127.0.0.1", port), 5) as s:
                s.sendall(raw.encode())
                chunks = []
                while True:  # ends only when the server closes
                    chunk = s.recv(4096)
                    if not chunk:
                        break
                    chunks.append(chunk)
            head = b"".join(chunks).split(b"\r\n\r\n", 1)[0]
            self.assertIn(f" {want} ".encode(), head.split(b"\r\n")[0])
            self.assertIn(b"Connection: close", head)

    def test_keep_alive_refusal_inherits_no_cors_origin(self):
        # One socket, two requests: the refused second request must
        # not carry the first request's allowlisted CORS origin.
        port = self._serve(policy=WebPolicy(
            {"ANFROOM_ALLOWED_ORIGINS": "https://room.example"}))
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("GET", "/health",
                     headers={"Origin": "https://room.example"})
        resp = conn.getresponse(); resp.read()
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.getheader("Access-Control-Allow-Origin"),
                         "https://room.example")
        conn.request("GET", "/health",
                     headers={"Origin": "https://evil.example"})
        resp = conn.getresponse(); resp.read()
        self.assertEqual(resp.status, 403)
        self.assertIsNone(resp.getheader("Access-Control-Allow-Origin"))

    def test_inbox_says_when_capped(self):
        room_id = self.r.db.execute(
            "SELECT id FROM rooms WHERE name='ops'").fetchone()[0]
        self.r.db.executemany(
            "INSERT INTO tasks(id,room_id,title,repo,status,created,updated)"
            " VALUES(?,?,?,'','Queued',?,?)",
            [(f"t{i}", room_id, f"task {i}", i, i) for i in range(201)])
        self.r.db.commit()
        box = self.r.inbox(self.owner)
        self.assertEqual(len(box["queued_tasks"]), 200)
        self.assertEqual(box["queued_tasks"][0]["title"], "task 0")
        self.assertEqual(box["truncated"],
                         {"mentions": False, "decisions": False,
                          "queued_tasks": True, "notifications": False})


if __name__ == "__main__":
    unittest.main()
