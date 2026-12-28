"""Hostile tests for the 36 media/PDF/QR toolbox engines.

Fixtures are built with the stdlib only (no PIL in CI): a hand-made
PNG, BMP, PPM, WAV, AVI and PDF. Every tool must actually compute;
bad input must refuse, never fake a result.
"""
import base64, binascii, io, math, struct, unittest, wave, zlib

from kevoroom.toolbox import catalog, run

b64 = lambda raw: base64.b64encode(raw).decode()
unb64 = lambda s: base64.b64decode(s)


def png_rgba(w, h, pixel):
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        for x in range(w):
            rows += bytes(pixel(x, y))
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data +
                struct.pack(">I", binascii.crc32(kind + data) & 0xffffffff))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b""))


def bmp24(w, h, pixel):
    stride = ((24 * w + 31) // 32) * 4
    body = bytearray()
    for y in range(h - 1, -1, -1):
        row = bytearray()
        for x in range(w):
            r, g, b = pixel(x, y)[:3]
            row += bytes((b, g, r))
        body += row + b"\0" * (stride - len(row))
    head = bytearray(54)
    head[0:2] = b"BM"
    struct.pack_into("<IHHI", head, 2, 54 + len(body), 0, 0, 54)
    struct.pack_into("<IiiHHII", head, 14, 40, w, h, 1, 24, 0, len(body))
    return bytes(head) + bytes(body)


def wav_bytes(seconds=1.0, rate=8000, amp=10000, freq=440):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(
            struct.pack("<h", int(amp * math.sin(2 * math.pi * freq * i / rate)))
            for i in range(int(seconds * rate))))
    return buf.getvalue()


def avi_bytes(frames=6, w=4, h=3):
    """Uncompressed 24bpp video + PCM audio AVI."""
    def chunk(fourcc, data):
        return fourcc + struct.pack("<I", len(data)) + data + \
            (b"\0" if len(data) & 1 else b"")
    def lst(kind, data):
        return chunk(b"LIST", kind + data)
    avih = struct.pack("<IIIIIIIIII4I", 100000, 0, 0, 0, frames, 0, 2, 0,
                       w, h, 0, 0, 0, 0)
    vstrh = b"vids" + b"DIB " + struct.pack("<IHHIIIIIIIIhhhh",
             0, 0, 0, 0, 1, 10, 0, frames, frames * w * h * 3, 0xFFFFFFFF,
             0, 0, 0, w, h)
    vstrf = struct.pack("<IiiHH4sIiiII", 40, w, h, 1, 24, b"\0\0\0\0",
                        w * h * 3, 0, 0, 0, 0)
    astrh = b"auds" + b"\0\0\0\0" + struct.pack("<IHHIIIIIIIIhhhh",
             0, 0, 0, 0, 1, 8000, 0, 8000, 16000, 0xFFFFFFFF, 2,
             0, 0, 0, 0)
    astrf = struct.pack("<HHIIHH", 1, 1, 8000, 16000, 2, 16)
    hdrl = lst(b"hdrl", chunk(b"avih", avih) +
               lst(b"strl", chunk(b"strh", vstrh) + chunk(b"strf", vstrf)) +
               lst(b"strl", chunk(b"strh", astrh) + chunk(b"strf", astrf)))
    movi_data = b""
    stride = ((24 * w + 31) // 32) * 4
    for f in range(frames):
        frame = bytearray()
        for y in range(h):
            frame += bytes((f * 40, 0, 255 - f * 40)) * w + \
                b"\0" * (stride - w * 3)
        movi_data += chunk(b"00dc", bytes(frame))
        movi_data += chunk(b"01wb", struct.pack("<h", 1000) * 800)
    body = b"AVI " + hdrl + lst(b"movi", movi_data)
    return b"RIFF" + struct.pack("<I", len(body)) + body


RED_BLUE = png_rgba(40, 30, lambda x, y: (30, 30, 200, 255) if x < 20
                    else (200, 30, 30, 255))


class CensusTest(unittest.TestCase):
    def test_counts_85_7_0(self):
        c = catalog()
        self.assertEqual(c["total"], 92)
        self.assertEqual(c["counts"],
                         {"functioning": 85, "manual": 7, "not_built": 0})

    def test_manual_still_refuses(self):
        with self.assertRaises(ValueError) as e:
            run("palette_collection", {})
        self.assertIn("manual", str(e.exception))


class ImageToolsTest(unittest.TestCase):
    def test_palette_and_pixel(self):
        pal = run("palette_extractor", {"input": b64(RED_BLUE)})["result"]
        self.assertEqual(len(pal["colours"]), 2)
        self.assertAlmostEqual(pal["colours"][0]["share"], 0.5, places=2)
        px = run("pixel_picker", {"input": b64(RED_BLUE), "x": 5, "y": 5})
        self.assertEqual(px["result"]["rgba"], [30, 30, 200, 255])
        with self.assertRaises(ValueError):
            run("pixel_picker", {"input": b64(RED_BLUE), "x": 99, "y": 0})

    def test_clip_split_stitch_convert(self):
        clip = run("image_clipper", {"input": b64(RED_BLUE), "x": 10,
                   "y": 5, "width": 10, "height": 10})["result"]
        self.assertEqual((clip["width"], clip["height"]), (10, 10))
        with self.assertRaises(ValueError):
            run("image_clipper", {"input": b64(RED_BLUE), "x": 35,
                "width": 10})
        tiles = run("image_splitter", {"input": b64(RED_BLUE),
                    "cols": 2, "rows": 3})["result"]["tiles"]
        self.assertEqual(len(tiles), 6)
        stitched = run("image_stitcher",
                       {"images": [t["data_b64"] for t in tiles[:2]]})
        self.assertEqual(stitched["result"]["width"], 40)
        bmp = run("image_converter", {"input": b64(RED_BLUE),
                  "to": "bmp"})["result"]
        back = run("image_converter", {"input": bmp["data_b64"],
                   "to": "png"})["result"]
        self.assertEqual((back["width"], back["height"]), (40, 30))
        ppm = run("image_converter", {"input": b64(RED_BLUE),
                  "to": "ppm"})["result"]
        self.assertTrue(unb64(ppm["data_b64"]).startswith(b"P6"))

    def test_compressor_shrinks_bmp(self):
        bmp = bmp24(60, 60, lambda x, y: (128, 128, 128, 255))
        out = run("image_compressor", {"input": b64(bmp)})["result"]
        self.assertLess(out["bytes"], len(bmp) // 4)
        self.assertGreater(out["saved_percent"], 50)

    def test_enhancer_background_watermark_seamless(self):
        # White border, red centre block with a white hole inside it:
        # flood fill must remove border but keep the interior hole.
        img = png_rgba(40, 40, lambda x, y:
                       (255, 255, 255, 255) if x < 8 or y < 8 or x > 31
                       or y > 31 or (18 < x < 22 and 18 < y < 22)
                       else (220, 0, 0, 255))
        out = run("background_remover", {"input": b64(img)})["result"]
        self.assertGreater(out["removed_percent"], 30)
        px = run("pixel_picker", {"input": out["data_b64"],
                 "x": 20, "y": 20})["result"]
        self.assertEqual(px["rgba"][3], 255)  # interior hole survives
        px = run("pixel_picker", {"input": out["data_b64"],
                 "x": 0, "y": 0})["result"]
        self.assertEqual(px["rgba"][3], 0)
        wm = run("watermarker", {"input": b64(RED_BLUE),
                 "text": "TEST"})["result"]
        self.assertNotEqual(unb64(wm["data_b64"]), RED_BLUE)
        ss = run("seamless_scroll_generator",
                 {"input": b64(RED_BLUE), "blend": 8})["result"]
        left = run("pixel_picker", {"input": ss["data_b64"],
                   "x": 0, "y": 15})["result"]["rgba"]
        right = run("pixel_picker", {"input": ss["data_b64"],
                    "x": 39, "y": 15})["result"]["rgba"]
        self.assertEqual(left, right)  # wraps seamlessly
        enh = run("artwork_enhancer", {"input": b64(RED_BLUE)})["result"]
        self.assertEqual(enh["format"], "png")

    def test_tracer_substrata_deskew(self):
        tr = run("image_tracer", {"input": b64(RED_BLUE)})["result"]
        self.assertIn("<svg", tr["svg"])
        self.assertEqual(tr["rects"], 60)  # 2 runs x 30 rows, exact
        overlay = png_rgba(10, 10, lambda x, y: (0, 255, 0, 128))
        comp = run("substrata", {"input": b64(RED_BLUE), "layers": [
            {"input": b64(overlay), "x": 0, "y": 0}]})["result"]
        px = run("pixel_picker", {"input": comp["data_b64"],
                 "x": 5, "y": 5})["result"]["rgba"]
        self.assertGreater(px[1], 100)  # green blended in
        rot = run("image_de_skewer", {"input": b64(RED_BLUE),
                  "degrees": 10})["result"]
        self.assertEqual(rot["rotated_degrees"], 10)
        # Auto estimate: horizontal dark lines tilted by construction.
        lines = png_rgba(200, 120, lambda x, y:
                         (0, 0, 0, 255) if (y - x // 10) % 20 < 3
                         else (255, 255, 255, 255))
        est = run("image_de_skewer", {"input": b64(lines)})["result"]
        self.assertIn("estimated_skew_degrees", est)

    def test_hostile_images(self):
        for bad in (b"not an image", b"\x89PNG\r\n\x1a\n truncated",
                    RED_BLUE[:40]):
            with self.assertRaises(ValueError):
                run("palette_extractor", {"input": b64(bad)})
        with self.assertRaises(ValueError):  # not base64
            run("palette_extractor", {"input": "!!!"})
        # Decompression bomb header: 100000x100000 IHDR.
        bomb = png_rgba(2, 2, lambda x, y: (0, 0, 0, 255))
        bomb = bomb[:16] + struct.pack(">II", 100000, 100000) + bomb[24:]
        with self.assertRaises(ValueError):
            run("palette_extractor", {"input": b64(bomb)})


class QrGraphTest(unittest.TestCase):
    def test_qr_roundtrip_payload(self):
        r = run("qr_generator", {"input": "HELLO WORLD"})["result"]
        self.assertEqual(r["version"], 1)
        m = [[int(c) for c in row] for row in r["matrix"]]
        # Format bits: BCH check.
        bits = 0
        for i in range(6):
            bits |= m[8][i] << i
        bits |= m[8][7] << 6 | m[8][8] << 7 | m[7][8] << 8
        for i in range(9, 15):
            bits |= m[14 - i][8] << i
        unmasked = bits ^ 0x5412
        rem = unmasked >> 10
        check = rem
        for _ in range(10):
            check = (check << 1) ^ (0x537 if check >> 9 else 0)
        self.assertEqual(check & 0x3FF, unmasked & 0x3FF)
        self.assertEqual((unmasked >> 10) & 7, r["mask"])
        # Unmask data cells and read the byte-mode payload back.
        from kevoroom.toolbox_engines import _qr_data_cells, _qr_mask_bit
        cells = set(_qr_data_cells(1, 21))
        stream = []
        upward, x = True, 20
        while x > 0:
            if x == 6:
                x -= 1
            ys = range(20, -1, -1) if upward else range(21)
            for y in ys:
                for dx in (0, -1):
                    if (x + dx, y) in cells:
                        bit = m[y][x + dx]
                        if _qr_mask_bit(r["mask"], x + dx, y):
                            bit ^= 1
                        stream.append(bit)
            upward = not upward
            x -= 2
        codewords = [int("".join(map(str, stream[i:i+8])), 2)
                     for i in range(0, len(stream), 8)]
        data = codewords[:16]  # v1-M: 16 data codewords, 1 block
        bits_str = "".join(format(c, "08b") for c in data)
        self.assertEqual(bits_str[:4], "0100")          # byte mode
        length = int(bits_str[4:12], 2)
        payload = bytes(int(bits_str[12+i*8:20+i*8], 2)
                        for i in range(length))
        self.assertEqual(payload, b"HELLO WORLD")

    def test_qr_error_correction_syndromes(self):
        # Independent check: each block's full codeword polynomial
        # vanishes at alpha^0..alpha^(ec-1) (catches EC table/coef bugs
        # that a payload roundtrip cannot).
        from kevoroom.toolbox_engines import (_GF_EXP, _QR_EC, _gf_mul,
                                              _qr_data_cells, _qr_mask_bit,
                                              _qr_matrix)
        for text, level in [("HELLO WORLD", "M"), ("x" * 120, "M"),
                            ("test 123", "Q"), ("y" * 50, "H")]:
            m, v, mask = _qr_matrix(text.encode(), level)
            size = len(m)
            cells = set(_qr_data_cells(v, size))
            stream, upward, x = [], True, size - 1
            while x > 0:
                if x == 6:
                    x -= 1
                ys = range(size-1, -1, -1) if upward else range(size)
                for y in ys:
                    for dx in (0, -1):
                        if (x+dx, y) in cells:
                            bit = m[y][x+dx]
                            if _qr_mask_bit(mask, x+dx, y):
                                bit ^= 1
                            stream.append(bit)
                upward, x = not upward, x - 2
            cw = [int("".join(map(str, stream[i:i+8])), 2)
                  for i in range(0, len(stream)//8*8, 8)]
            ec_len, groups = _QR_EC[level][v-1]
            sizes = []
            for n, d in groups:
                sizes += [d] * n
            blocks = [[] for _ in sizes]
            idx = 0
            for i in range(max(sizes)):
                for bi, sz in enumerate(sizes):
                    if i < sz:
                        blocks[bi].append(cw[idx]); idx += 1
            for i in range(ec_len):
                for bi in range(len(sizes)):
                    blocks[bi].append(cw[idx]); idx += 1
            for block in blocks:
                for root in range(ec_len):
                    acc = 0
                    for c in block:
                        acc = _gf_mul(acc, _GF_EXP[root]) ^ c
                    self.assertEqual(acc, 0, (text, level, root))

    def test_qr_versions_and_refusals(self):
        big = run("qr_generator", {"input": "x" * 200})["result"]
        self.assertGreaterEqual(big["version"], 9)
        with self.assertRaises(ValueError):
            run("qr_generator", {"input": "x" * 400})
        with self.assertRaises(ValueError):
            run("qr_generator", {"input": ""})

    def test_graph(self):
        g = run("graph_calculator", {"input": "sin(x)"})["result"]
        self.assertIn("<polyline", g["svg"])
        self.assertAlmostEqual(g["ymax"], 1.0, places=2)
        g = run("graph_calculator", {"input": "1/x", "xmin": -1,
                  "xmax": 1})["result"]  # asymptote handled
        with self.assertRaises(ValueError):
            run("graph_calculator", {"input": "__import__('os')"})
        with self.assertRaises(ValueError):
            run("graph_calculator", {"input": "sqrt(-1)"})


class AudioVideoTest(unittest.TestCase):
    def test_audio_tools(self):
        wav = wav_bytes()
        atlas = run("audio_atlas", {"input": b64(wav)})["result"]
        self.assertEqual(atlas["duration_seconds"], 1.0)
        self.assertAlmostEqual(atlas["dominant_frequency_hz"], 440, delta=30)
        norm = run("audio_normaliser", {"input": b64(wav)})["result"]
        after = run("audio_atlas", {"input": norm["data_b64"]})["result"]
        self.assertAlmostEqual(after["peak_dbfs"], -1.0, delta=0.2)
        trim = run("audio_trimmer", {"input": b64(wav), "start": 0.2,
                   "end": 0.5})["result"]
        self.assertEqual(trim["duration_seconds"], 0.3)
        with self.assertRaises(ValueError):  # silent cannot normalise
            run("audio_normaliser", {"input": b64(wav_bytes(amp=0))})
        with self.assertRaises(ValueError):
            run("audio_trimmer", {"input": b64(wav), "start": 5, "end": 6})

    def test_avi_tools(self):
        avi = avi_bytes()
        atlas = run("video_atlas", {"input": b64(avi)})["result"]
        self.assertEqual(atlas["format"], "avi")
        self.assertEqual(len(atlas["streams"]), 2)
        ext = run("audio_extractor", {"input": b64(avi)})["result"]
        self.assertEqual(ext["format"], "wav")
        self.assertGreater(ext["duration_seconds"], 0)
        muted = run("video_muter", {"input": b64(avi)})["result"]
        after = run("video_atlas", {"input": muted["data_b64"]})["result"]
        self.assertEqual(len(after["streams"]), 1)
        with self.assertRaises(ValueError):  # already silent
            run("video_muter", {"input": muted["data_b64"]})
        frame = run("frame_extractor", {"input": b64(avi),
                    "frame": 2})["result"]
        self.assertEqual((frame["width"], frame["height"]), (4, 3))
        gif = run("video_to_gif", {"input": b64(avi)})["result"]
        self.assertEqual(gif["frames"], 6)
        trimmed = run("video_trimmer", {"input": b64(avi), "start": 0.2,
                      "end": 0.4})["result"]
        self.assertEqual(trimmed["frames"], 2)

    def test_gif_tools(self):
        gif = run("video_to_gif", {"frames": [b64(RED_BLUE)] * 3,
                  "fps": 10})["result"]
        atlas = run("video_atlas", {"input": gif["data_b64"]})["result"]
        self.assertEqual(atlas["frames"], 3)
        frame = run("frame_extractor", {"input": gif["data_b64"],
                    "frame": 1})["result"]
        px = run("pixel_picker", {"input": frame["data_b64"],
                 "x": 5, "y": 5})["result"]
        self.assertEqual(px["rgba"][:3], [30, 30, 200])
        trimmed = run("video_trimmer", {"input": gif["data_b64"],
                      "start": 0.1, "end": 0.2})["result"]
        self.assertEqual(trimmed["frames"], 1)

    def test_recorders_and_auto_subtitle(self):
        rec = run("voice_recorder", {"input": b64(wav_bytes())})["result"]
        self.assertEqual(rec["format"], "wav")
        self.assertEqual(rec["duration_seconds"], 1.0)
        webm = b"\x1a\x45\xdf\xa3" + b"\0" * 100
        rec = run("screen_recorder", {"input": b64(webm)})["result"]
        self.assertEqual(rec["format"], "webm")
        with self.assertRaises(ValueError):
            run("voice_recorder", {"input": b64(b"garbage")})
        sub = run("auto_subtitle", {"segments": [
            {"start": 0, "end": 1.5, "text": "Hello"},
            {"start": 1.5, "end": 3, "text": "world"}]})["result"]
        self.assertIn("00:00:01,500 --> 00:00:03,000", sub["srt"])
        self.assertTrue(sub["vtt"].startswith("WEBVTT"))
        with self.assertRaises(ValueError):  # no fake transcription
            run("auto_subtitle", {})


class PdfToolsTest(unittest.TestCase):
    def setUp(self):
        self.pdf = run("images_to_pdf",
                       {"images": [b64(RED_BLUE)] * 4})["result"]

    def test_images_to_pdf_and_preflight(self):
        self.assertEqual(self.pdf["pages"], 4)
        pre = run("pdf_preflight", {"input": self.pdf["data_b64"]})["result"]
        self.assertEqual(pre["pages"], 4)
        self.assertEqual(pre["images"], 4)
        self.assertFalse(pre["encrypted"])

    def test_organise_rotate_numbers_compress(self):
        org = run("pdf_organiser", {"input": self.pdf["data_b64"],
                  "order": [4, 3, 2, 1, 1]})["result"]
        self.assertEqual(org["pages"], 5)
        pre = run("pdf_preflight", {"input": org["data_b64"]})["result"]
        self.assertEqual(pre["pages"], 5)
        with self.assertRaises(ValueError):
            run("pdf_organiser", {"input": self.pdf["data_b64"],
                "order": [9]})
        rot = run("pdf_rotate_crop", {"input": self.pdf["data_b64"],
                  "rotate": 90, "pages": [1]})["result"]
        pre = run("pdf_preflight", {"input": rot["data_b64"]})["result"]
        self.assertEqual(pre["page_sizes"][0]["rotate"], 90)
        self.assertEqual(pre["page_sizes"][1]["rotate"], 0)
        num = run("pdf_page_numbers", {"input": self.pdf["data_b64"],
                  "format": "Page {page} of {pages}"})["result"]
        self.assertIn(b"Page 1 of 4", unb64(num["data_b64"]))
        comp = run("pdf_compressor", {"input": org["data_b64"]})["result"]
        pre = run("pdf_preflight", {"input": comp["data_b64"]})["result"]
        self.assertEqual(pre["pages"], 5)

    def test_imposers(self):
        imp = run("print_imposer", {"input": self.pdf["data_b64"]})["result"]
        self.assertEqual(imp["order"], [4, 1, 2, 3])
        self.assertEqual(imp["sheet_sides"], 2)
        pre = run("pdf_preflight", {"input": imp["data_b64"]})["result"]
        self.assertEqual(pre["pages"], 2)
        zine = run("zine_imposer", {"input": self.pdf["data_b64"]})["result"]
        self.assertEqual(zine["sheets"], 1)
        pre = run("pdf_preflight", {"input": zine["data_b64"]})["result"]
        self.assertEqual(pre["pages"], 1)
        plan = run("zine_imposer", {"pages": 8})["result"]
        self.assertEqual(plan["layout_per_sheet"]["bottom_row"], [6, 7, 8, 1])

    def test_hostile_pdf(self):
        with self.assertRaises(ValueError):
            run("pdf_preflight", {"input": b64(b"%PDF-1.7 garbage")})
        with self.assertRaises(ValueError):
            run("pdf_organiser", {"input": b64(b"not pdf"), "order": [1]})


if __name__ == "__main__":
    unittest.main()
