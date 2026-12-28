import base64, io, pathlib, struct, unittest, wave
from kevoroom.toolbox import catalog, run

class ToolboxTest(unittest.TestCase):
    def test_census_92_honest_counts(self):
        c = catalog()
        self.assertEqual(c["total"], 92)
        self.assertEqual(sum(c["counts"].values()), 92)
        self.assertEqual(c["counts"], {"functioning": 85, "manual": 7, "not_built": 0})
        for t in c["tools"]:
            self.assertIn(t["status"], ("functioning", "manual", "not_built"))
            self.assertTrue(t["note"])

    def test_not_built_and_manual_refuse_honestly(self):
        with self.assertRaises(ValueError) as e:
            run("palette_collection", {})
        self.assertIn("manual", str(e.exception))
        self.assertIn("<svg", run("qr_generator",
            {"input": "x"})["result"]["svg"])
        with self.assertRaises(ValueError):
            run("nope_tool", {})

    def test_colour_and_contrast(self):
        self.assertEqual(run("contrast_checker",
            {"fg": "#000", "bg": "#fff"})["result"]["ratio"], 21.0)
        self.assertEqual(run("colour_converter",
            {"input": "#336699"})["result"]["rgb"], [51, 102, 153])
        self.assertTrue(run("palette_generator",
            {"input": "#336699"})["result"]["shades"])

    def test_calculators_safe_eval(self):
        self.assertEqual(run("scientific_calculator",
            {"input": "2+3*4"})["result"]["result"], 14)
        with self.assertRaises(ValueError):
            run("scientific_calculator", {"input": "__import__('os')"})
        self.assertEqual(run("algebra_calculator",
            {"a": 2, "b": 4, "c": 10})["result"]["x"], 3.0)
        self.assertAlmostEqual(run("unit_converter",
            {"value": 1, "from": "mi", "to": "km"})["result"]["result"],
            1.609344)

    def test_dev_tools(self):
        self.assertIn("next_run_utc", run("cron_builder",
            {"input": "0 9 * * 1"})["result"])
        jwt = run("jwt_decoder", {"input":
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.sig"})["result"]
        self.assertFalse(jwt["signature_verified"])
        with self.assertRaises(ValueError):  # nested quantifier refused
            run("regex_tester", {"pattern": "(a+)+$", "input": "aaaa"})

    def test_text_subtitle_barcode(self):
        self.assertEqual(run("word_counter",
            {"input": "one two three."})["result"]["words"], 3)
        out = run("subtitle_converter", {"input":
            "1\n00:00:01,000 --> 00:00:02,000\nHi",
            "to": "vtt", "shift_ms": 500})["result"]["result"]
        self.assertIn("00:00:01.500", out)
        self.assertIn("<svg", run("barcode_generator",
            {"input": "ABC123"})["result"]["svg"])
        self.assertEqual(run("morse_code",
            {"input": "SOS"})["result"]["result"], "... --- ...")

    def test_metadata_stripper_png(self):
        def chunk(kind, data):
            import binascii
            return (struct.pack(">I", len(data)) + kind + data +
                    struct.pack(">I", binascii.crc32(kind + data) & 0xffffffff))
        png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", b"\x00" * 13) +
               chunk(b"tEXt", b"Comment\x00secret-place") +
               chunk(b"IEND", b""))
        out = run("metadata_stripper",
                  {"input": base64.b64encode(png).decode()})["result"]
        stripped = base64.b64decode(out["data_b64"])
        self.assertNotIn(b"secret-place", stripped)
        self.assertLess(out["bytes_after"], out["bytes_before"])

    def test_waveform_wav(self):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
            w.writeframes(b"".join(struct.pack("<h", i * 100)
                                    for i in range(100)))
        out = run("waveform_generator",
                  {"input": base64.b64encode(buf.getvalue()).decode(),
                   "buckets": 10})["result"]
        self.assertEqual(len(out["peaks"]), 10)

    def test_codex_p2_regressions(self):
        neg = run("time_calculator", {"hours": -1})["result"]
        self.assertEqual(neg["total_seconds"], -3600)
        self.assertLess(neg["days"], 0)
        self.assertEqual(neg["hms"], "-1:00:00.00")
        vtt = run("subtitle_converter", {
            "input": "WEBVTT\n\n00:01.000 --> 00:02.000\nHi",
            "to": "vtt", "shift_ms": 500})["result"]["result"]
        self.assertIn("00:00:01.500 --> 00:00:02.500", vtt)
        self.assertEqual(run("subtitle_studio", {
            "input": "00:01.000 --> 00:02.000\nHi"})["result"]["cues"], 1)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(8000)
            w.writeframes(b"".join(struct.pack("<hh", 0, 30000)
                                    for _ in range(100)))
        peaks = run("waveform_generator", {
            "input": base64.b64encode(buf.getvalue()).decode(),
            "buckets": 10})["result"]["peaks"]
        self.assertTrue(all(p > 0.9 for p in peaks), peaks)
        # Cron either-day: both restricted -> Monday OR the 1st.
        nxt = run("cron_builder", {"input": "0 9 1 * 1"})["result"]["next_run_utc"]
        from datetime import datetime
        t = datetime.fromisoformat(nxt)
        self.assertTrue(t.day == 1 or t.weekday() == 0, nxt)

    def test_ui_envelope_and_signin_wiring(self):
        static = pathlib.Path(__file__).parent.parent / "kevoroom" / "static"
        toolbox = (static / "toolbox.js").read_text()
        app = (static / "app.js").read_text()
        self.assertIn("JSON.stringify({args: args || {}})", toolbox)
        self.assertIn('dispatchEvent(new Event("kevoroom-signed-in"))', app)
        self.assertIn('dispatchEvent(new Event("kevoroom-signed-out"))', app)
        self.assertIn('"kevoroom-signed-out"', toolbox)

    def test_password_and_bounds(self):
        pw = run("password_generator", {"length": 24})["result"]
        self.assertEqual(len(pw["password"]), 24)
        with self.assertRaises(ValueError):
            run("word_counter", {"input": "x" * 200001})

if __name__ == "__main__":
    unittest.main()
