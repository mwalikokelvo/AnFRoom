"""Original stdlib engines for the 36 toolbox tools that need real
media/PDF/QR work. No third-party code, no network. Every function
actually computes on the supplied bytes and refuses honestly outside
its stated format scope (see _PARTIAL notes in toolbox.py).

Formats implemented from their public specifications:
PNG (decode/encode), BMP, PPM/PGM, GIF (decode/encode, LZW),
WAV (via wave + manual RIFF), AVI (RIFF chunk surgery + uncompressed
frames), PDF (classic + xref-stream/object-stream reading, classic
writing), QR Code byte mode (Reed-Solomon over GF(256)).
"""
import base64, binascii, collections, hashlib, html, io, json, math, re
import struct, wave, zlib
from datetime import datetime, timezone

MAX_BYTES = 700_000          # fits the server's 1 MB JSON body cap as b64
MAX_PIXELS = 4_000_000
MAX_FRAMES = 240

def _b64(args, key="input"):
    v = args.get(key, "")
    if not isinstance(v, str) or not v:
        raise ValueError(key + " must be base64 text")
    if len(v) > MAX_BYTES * 4 // 3 + 8:
        raise ValueError("file too large (max %d bytes)" % MAX_BYTES)
    raw = base64.b64decode(v, validate=True)
    if len(raw) > MAX_BYTES:
        raise ValueError("file too large (max %d bytes)" % MAX_BYTES)
    return raw

def _num(args, key, default=None):
    v = args.get(key, default)
    try:
        out = float(v)
    except (TypeError, ValueError):
        raise ValueError(key + " must be a number")
    if not math.isfinite(out):
        raise ValueError(key + " must be finite")
    return out

def _out(raw, fmt, **extra):
    d = {"format": fmt, "bytes": len(raw),
         "data_b64": base64.b64encode(raw).decode()}
    d.update(extra)
    return d

# ---------------- image core: (w, h, bytearray RGBA) ----------------
def _check_dims(w, h):
    if w <= 0 or h <= 0 or w * h > MAX_PIXELS:
        raise ValueError("image dimensions out of bounds (max %d px)" % MAX_PIXELS)

def _png_decode(raw):
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, plte, trns, hdr = 8, bytearray(), None, None, None
    while pos + 8 <= len(raw):
        ln = struct.unpack(">I", raw[pos:pos+4])[0]
        kind, data = raw[pos+4:pos+8], raw[pos+8:pos+8+ln]
        if len(data) < ln:
            raise ValueError("truncated PNG chunk")
        if kind == b"IHDR":
            hdr = struct.unpack(">IIBBBBB", data[:13])
        elif kind == b"PLTE":
            plte = data
        elif kind == b"tRNS":
            trns = data
        elif kind == b"IDAT":
            idat += data
            if len(idat) > MAX_BYTES:
                raise ValueError("PNG data too large")
        elif kind == b"IEND":
            break
        pos += 12 + ln
    if hdr is None:
        raise ValueError("PNG missing IHDR")
    w, h, depth, ctype, _comp, _filt, interlace = hdr
    _check_dims(w, h)
    if interlace:
        raise ValueError("interlaced PNG not supported")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if channels is None or depth not in (1, 2, 4, 8, 16):
        raise ValueError("unsupported PNG colour type/depth")
    if ctype in (2, 4, 6) and depth < 8:
        raise ValueError("unsupported PNG depth for colour type")
    bpp_bits = channels * depth
    stride = (w * bpp_bits + 7) // 8
    try:
        scan = zlib.decompress(bytes(idat), bufsize=stride * h + h)
    except zlib.error as e:
        raise ValueError("bad PNG image data: %s" % e)
    if len(scan) < (stride + 1) * h:
        raise ValueError("short PNG image data")
    # Unfilter.
    rows, prev, p = [], bytearray(stride), 0
    fb = max(1, bpp_bits // 8)
    for _y in range(h):
        ft, line = scan[p], bytearray(scan[p+1:p+1+stride])
        p += stride + 1
        if ft == 1:
            for i in range(fb, stride):
                line[i] = (line[i] + line[i-fb]) & 255
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif ft == 3:
            for i in range(stride):
                left = line[i-fb] if i >= fb else 0
                line[i] = (line[i] + (left + prev[i]) // 2) & 255
        elif ft == 4:
            for i in range(stride):
                a = line[i-fb] if i >= fb else 0
                b = prev[i]
                c = prev[i-fb] if i >= fb else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else b if pb <= pc else c
                line[i] = (line[i] + pr) & 255
        elif ft != 0:
            raise ValueError("bad PNG filter")
        rows.append(bytes(line))
        prev = line
    px = bytearray(w * h * 4)
    def sample(row, x, ch):
        bit = (x * channels + ch) * depth
        byte = row[bit // 8]
        if depth == 8:
            return byte
        if depth == 16:
            return byte  # high byte
        shift = 8 - depth - (bit % 8)
        return (byte >> shift) & ((1 << depth) - 1)
    maxv = (1 << depth) - 1
    for y in range(h):
        row = rows[y]
        for x in range(w):
            o = (y * w + x) * 4
            if ctype == 6:
                px[o:o+4] = bytes(sample(row, x, c) for c in range(4))
            elif ctype == 2:
                px[o:o+3] = bytes(sample(row, x, c) for c in range(3))
                px[o+3] = 255
            elif ctype == 4:
                g = sample(row, x, 0)
                px[o:o+4] = bytes((g, g, g, sample(row, x, 1)))
            elif ctype == 0:
                g = sample(row, x, 0) * 255 // maxv if depth < 8 else sample(row, x, 0)
                px[o:o+4] = bytes((g, g, g, 255))
            else:  # palette
                idx = sample(row, x, 0)
                if plte is None or idx * 3 + 2 >= len(plte):
                    raise ValueError("PNG palette index out of range")
                px[o:o+3] = plte[idx*3:idx*3+3]
                px[o+3] = trns[idx] if trns and idx < len(trns) else 255
    return w, h, px

def _chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data +
            struct.pack(">I", binascii.crc32(kind + data) & 0xffffffff))

def _png_encode(w, h, px, level=9, rgb_only=False):
    _check_dims(w, h)
    ch = 3 if rgb_only else 4
    raw = bytearray()
    prev = bytes(w * ch)
    for y in range(h):
        if rgb_only:
            line = bytearray(w * 3)
            src = px[y*w*4:(y+1)*w*4]
            for x in range(w):
                line[x*3:x*3+3] = src[x*4:x*4+3]
        else:
            line = bytearray(px[y*w*4:(y+1)*w*4])
        # Try None/Sub/Up, keep the smallest signed-byte sum (cheap heuristic).
        cands = [(0, bytes(line))]
        sub = bytearray(line)
        for i in range(len(line) - 1, ch - 1, -1):
            sub[i] = (line[i] - line[i-ch]) & 255
        cands.append((1, bytes(sub)))
        up = bytes((line[i] - prev[i]) & 255 for i in range(len(line)))
        cands.append((2, up))
        ft, best = min(cands, key=lambda c: sum(b if b < 128 else 256 - b
                                                for b in c[1]))
        raw.append(ft)
        raw += best
        prev = bytes(line)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2 if rgb_only else 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) +
            _chunk(b"IDAT", zlib.compress(bytes(raw), level)) +
            _chunk(b"IEND", b""))

def _bmp_decode(raw):
    if raw[:2] != b"BM" or len(raw) < 54:
        raise ValueError("not a BMP")
    off = struct.unpack("<I", raw[10:14])[0]
    dib = struct.unpack("<I", raw[14:18])[0]
    if dib < 40:
        raise ValueError("old BMP header not supported")
    w, h = struct.unpack("<ii", raw[18:26])
    planes, bpp, comp = struct.unpack("<HHI", raw[26:34])
    if planes != 1 or bpp not in (24, 32) or comp != 0:
        raise ValueError("only uncompressed 24/32-bit BMP supported")
    top_down = h < 0
    h = abs(h)
    _check_dims(w, h)
    stride = ((bpp * w + 31) // 32) * 4
    if off + stride * h > len(raw):
        raise ValueError("truncated BMP")
    px = bytearray(w * h * 4)
    for y in range(h):
        sy = y if top_down else h - 1 - y
        base = off + sy * stride
        for x in range(w):
            s = base + x * (bpp // 8)
            o = (y * w + x) * 4
            px[o:o+3] = bytes((raw[s+2], raw[s+1], raw[s]))
            px[o+3] = raw[s+3] if bpp == 32 else 255
    return w, h, px

def _bmp_encode(w, h, px):
    stride = w * 4
    size = 54 + stride * h
    out = bytearray(size)
    out[0:2] = b"BM"
    struct.pack_into("<IHHI", out, 2, size, 0, 0, 54)
    struct.pack_into("<IiiHHIIiiII", out, 14, 40, w, -h, 1, 32, 0,
                     stride * h, 2835, 2835, 0, 0)
    for i in range(w * h):
        s, d = i * 4, 54 + i * 4
        out[d:d+4] = bytes((px[s+2], px[s+1], px[s], px[s+3]))
    return bytes(out)

def _ppm_decode(raw):
    m = re.match(rb"(P[2356])\s+(?:#[^\n]*\n\s*)*(\d+)\s+(\d+)\s+(\d+)\s", raw)
    if not m:
        raise ValueError("not a PPM/PGM")
    kind, w, h, maxv = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))
    _check_dims(w, h)
    if maxv <= 0 or maxv > 65535:
        raise ValueError("bad PPM max value")
    ch = 3 if kind in (b"P6", b"P3") else 1
    body = raw[m.end():]
    if kind in (b"P6", b"P5"):
        step = 2 if maxv > 255 else 1
        need = w * h * ch * step
        if len(body) < need:
            raise ValueError("truncated PPM")
        vals = [body[i] if step == 1 else body[i] for i in range(0, need, step)]
    else:
        vals = [int(t) for t in body.split()[:w*h*ch]]
        if len(vals) < w * h * ch:
            raise ValueError("truncated PPM")
    px = bytearray(w * h * 4)
    for i in range(w * h):
        o = i * 4
        if ch == 3:
            px[o:o+3] = bytes(min(255, v * 255 // maxv) for v in vals[i*3:i*3+3])
        else:
            g = min(255, vals[i] * 255 // maxv)
            px[o:o+3] = bytes((g, g, g))
        px[o+3] = 255
    return w, h, px

def _ppm_encode(w, h, px):
    body = bytearray()
    for i in range(w * h):
        body += px[i*4:i*4+3]
    return b"P6\n%d %d\n255\n" % (w, h) + bytes(body)

def _jpeg_dims(raw):
    if raw[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    i = 2
    while i + 4 <= len(raw):
        if raw[i] != 0xFF:
            raise ValueError("bad JPEG marker")
        marker = raw[i+1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        ln = struct.unpack(">H", raw[i+2:i+4])[0]
        if marker in (0xC0, 0xC1, 0xC2):
            hh, ww = struct.unpack(">HH", raw[i+5:i+9])
            return ww, hh, raw[i+9]  # w, h, components
        i += 2 + ln
    raise ValueError("JPEG size not found")

def _decode_image(raw):
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return _png_decode(raw) + ("png",)
    if raw[:2] == b"BM":
        return _bmp_decode(raw) + ("bmp",)
    if raw[:2] in (b"P6", b"P5", b"P3", b"P2"):
        return _ppm_decode(raw) + ("ppm",)
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        frames, delays, w, h = _gif_decode(raw)
        return w, h, frames[0], "gif"
    raise ValueError("image must be PNG, BMP, PPM/PGM or GIF "
                     "(JPEG pixels are not decoded; JPEG works in Images to PDF)")

def _encode_image(w, h, px, fmt):
    if fmt == "png":
        return _png_encode(w, h, px)
    if fmt == "bmp":
        return _bmp_encode(w, h, px)
    if fmt == "ppm":
        return _ppm_encode(w, h, px)
    if fmt == "gif":
        return _gif_encode(w, h, [px], [100])
    raise ValueError("output format must be png, bmp, ppm or gif")

def _resize(w, h, px, nw, nh):
    _check_dims(nw, nh)
    out = bytearray(nw * nh * 4)
    for y in range(nh):
        sy = min(h - 1, y * h // nh)
        for x in range(nw):
            sx = min(w - 1, x * w // nw)
            s, d = (sy * w + sx) * 4, (y * nw + x) * 4
            out[d:d+4] = px[s:s+4]
    return out

# ---------------- GIF ----------------
def _gif_lzw_decode(data, min_code, expected):
    clear, eoi = 1 << min_code, (1 << min_code) + 1
    out, table, code_size, prev = bytearray(), None, min_code + 1, None
    bitpos = 0
    def reset():
        return {i: bytes((i,)) for i in range(clear)}
    table = reset()
    next_code = eoi + 1
    total_bits = len(data) * 8
    while bitpos + code_size <= total_bits:
        byte_i, bit_i = divmod(bitpos, 8)
        chunk = int.from_bytes(data[byte_i:byte_i+3].ljust(3, b"\0"), "little")
        code = (chunk >> bit_i) & ((1 << code_size) - 1)
        bitpos += code_size
        if code == clear:
            table, next_code, code_size, prev = reset(), eoi + 1, min_code + 1, None
            continue
        if code == eoi:
            break
        if prev is None:
            entry = table.get(code)
            if entry is None:
                raise ValueError("bad GIF LZW code")
            out += entry
            prev = entry
            continue
        if code in table:
            entry = table[code]
        elif code == next_code:
            entry = prev + prev[:1]
        else:
            raise ValueError("bad GIF LZW code")
        out += entry
        if len(out) > expected:
            raise ValueError("GIF frame too large")
        if next_code < 4096:
            table[next_code] = prev + entry[:1]
            next_code += 1
            if next_code > (1 << code_size) and code_size < 12:
                code_size += 1
        prev = entry
    if len(out) < expected:
        raise ValueError("short GIF frame")
    return bytes(out[:expected])

def _gif_decode(raw):
    if raw[:6] not in (b"GIF87a", b"GIF89a") or len(raw) < 13:
        raise ValueError("not a GIF")
    w, h = struct.unpack("<HH", raw[6:10])
    _check_dims(w, h)
    packed = raw[10]
    pos = 13
    gct = None
    if packed & 0x80:
        n = 3 * (2 ** ((packed & 7) + 1))
        gct, pos = raw[pos:pos+n], pos + n
    frames, delays = [], []
    canvas = bytearray(w * h * 4)
    delay, trans_idx, disposal = 10, None, 0
    while pos < len(raw):
        marker = raw[pos]
        if marker == 0x3B:
            break
        if marker == 0x21:  # extension
            label = raw[pos+1]
            pos += 2
            blocks = []
            while pos < len(raw) and raw[pos]:
                ln = raw[pos]
                blocks.append(raw[pos+1:pos+1+ln])
                pos += 1 + ln
            pos += 1
            if label == 0xF9 and blocks and len(blocks[0]) >= 4:
                b = blocks[0]
                disposal = (b[0] >> 2) & 7
                delay = struct.unpack("<H", b[1:3])[0]
                trans_idx = b[3] if b[0] & 1 else None
            continue
        if marker != 0x2C:
            raise ValueError("bad GIF block")
        if len(frames) >= MAX_FRAMES:
            raise ValueError("too many GIF frames (max %d)" % MAX_FRAMES)
        x, y, fw, fh = struct.unpack("<HHHH", raw[pos+1:pos+9])
        ipacked = raw[pos+9]
        pos += 10
        table = gct
        if ipacked & 0x80:
            n = 3 * (2 ** ((ipacked & 7) + 1))
            table, pos = raw[pos:pos+n], pos + n
        if table is None:
            raise ValueError("GIF frame without colour table")
        min_code = raw[pos]
        pos += 1
        data = bytearray()
        while pos < len(raw) and raw[pos]:
            ln = raw[pos]
            data += raw[pos+1:pos+1+ln]
            pos += 1 + ln
            if len(data) > MAX_BYTES:
                raise ValueError("GIF frame data too large")
        pos += 1
        idx = _gif_lzw_decode(bytes(data), min_code, fw * fh)
        if ipacked & 0x40:  # interlaced row order
            order = (list(range(0, fh, 8)) + list(range(4, fh, 8)) +
                     list(range(2, fh, 4)) + list(range(1, fh, 2)))
            rows = [idx[i*fw:(i+1)*fw] for i in range(fh)]
            fixed = [b""] * fh
            for src_i, dst_y in enumerate(order):
                fixed[dst_y] = rows[src_i]
            idx = b"".join(fixed)
        before = bytes(canvas)
        for fy in range(fh):
            cy = y + fy
            if cy >= h:
                break
            for fx in range(fw):
                cx = x + fx
                if cx >= w:
                    break
                ci = idx[fy*fw+fx]
                if ci == trans_idx:
                    continue
                if ci * 3 + 2 >= len(table):
                    raise ValueError("GIF colour index out of range")
                o = (cy * w + cx) * 4
                canvas[o:o+3] = table[ci*3:ci*3+3]
                canvas[o+3] = 255
        frames.append(bytearray(canvas))
        delays.append(max(2, delay))
        if disposal == 2:
            for fy in range(fh):
                for fx in range(fw):
                    o = ((y+fy) * w + x + fx) * 4
                    if o + 4 <= len(canvas):
                        canvas[o:o+4] = b"\0\0\0\0"
        elif disposal == 3:
            canvas = bytearray(before)
        delay, trans_idx, disposal = 10, None, 0
    if not frames:
        raise ValueError("GIF has no frames")
    return frames, delays, w, h

def _gif_lzw_encode(indices, min_code):
    clear, eoi = 1 << min_code, (1 << min_code) + 1
    out_bits = []
    def emit(code, size):
        out_bits.append((code, size))
    table = {(i,): i for i in range(clear)}
    next_code, code_size = eoi + 1, min_code + 1
    emit(clear, code_size)
    buf = ()
    for idx in indices:
        cand = buf + (idx,)
        if cand in table:
            buf = cand
            continue
        emit(table[buf], code_size)
        if next_code < 4096:
            table[cand] = next_code
            next_code += 1
            if next_code - 1 >= (1 << code_size) and code_size < 12:
                code_size += 1
        else:
            emit(clear, code_size)
            table = {(i,): i for i in range(clear)}
            next_code, code_size = eoi + 1, min_code + 1
        buf = (idx,)
    if buf:
        emit(table[buf], code_size)
    emit(eoi, code_size)
    packed, acc, nbits = bytearray(), 0, 0
    for code, size in out_bits:
        acc |= code << nbits
        nbits += size
        while nbits >= 8:
            packed.append(acc & 255)
            acc >>= 8
            nbits -= 8
    if nbits:
        packed.append(acc & 255)
    return bytes(packed)

def _gif_encode(w, h, frames, delays_cs):
    _check_dims(w, h)
    if not frames or len(frames) > MAX_FRAMES:
        raise ValueError("frame count out of bounds")
    # Palette: exact colours if <=255 (index 0 = transparent), else 3-3-2.
    colours = {}
    exact = True
    for px in frames:
        for i in range(w * h):
            if px[i*4+3] < 128:
                continue
            key = bytes(px[i*4:i*4+3])
            if key not in colours:
                if len(colours) >= 255:
                    exact = False
                    break
                colours[key] = len(colours) + 1
        if not exact:
            break
    if exact:
        palette = [b"\0\0\0"] + [k for k, _v in
                                 sorted(colours.items(), key=lambda kv: kv[1])]
        while len(palette) < 256:
            palette.append(b"\0\0\0")
        def index_of(px, i):
            return 0 if px[i*4+3] < 128 else colours[bytes(px[i*4:i*4+3])]
    else:
        palette = [bytes(((i >> 5) * 255 // 7, ((i >> 2) & 7) * 255 // 7,
                          (i & 3) * 255 // 3)) for i in range(256)]
        def index_of(px, i):
            if px[i*4+3] < 128:
                return 0
            r, g, b = px[i*4], px[i*4+1], px[i*4+2]
            return max(1, ((r >> 5) << 5) | ((g >> 5) << 2) | (b >> 6))
    out = bytearray(b"GIF89a")
    out += struct.pack("<HHBBB", w, h, 0xF7, 0, 0)
    out += b"".join(palette)
    if len(frames) > 1:
        out += b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00"
    for fi, px in enumerate(frames):
        delay = max(2, min(65535, int(delays_cs[fi]) if fi < len(delays_cs) else 10))
        out += b"\x21\xf9\x04\x09" + struct.pack("<H", delay) + b"\x00\x00"
        out += b"\x2c" + struct.pack("<HHHHB", 0, 0, w, h, 0)
        indices = [index_of(px, i) for i in range(w * h)]
        data = _gif_lzw_encode(indices, 8)
        out.append(8)
        for i in range(0, len(data), 255):
            blk = data[i:i+255]
            out.append(len(blk))
            out += blk
        out.append(0)
    out.append(0x3B)
    return bytes(out)

# ---------------- image tools ----------------
def palette_extractor(a):
    w, h, px, fmt = _decode_image(_b64(a))
    count = max(1, min(64, int(_num(a, "count", 8))))
    hist = collections.Counter()
    step = max(1, (w * h) // 200_000)
    for i in range(0, w * h, step):
        if px[i*4+3] >= 128:
            # 5-bit buckets, reported at bucket centre.
            hist[tuple((px[i*4+c] >> 3) for c in range(3))] += 1
    total = sum(hist.values()) or 1
    colours = []
    for (r, g, b), n in hist.most_common(count):
        rgb = [min(255, v * 8 + 4) for v in (r, g, b)]
        colours.append({"hex": "#%02x%02x%02x" % tuple(rgb), "rgb": rgb,
                        "share": round(n / total, 4)})
    return {"width": w, "height": h, "source_format": fmt, "colours": colours}

def pixel_picker(a):
    w, h, px, fmt = _decode_image(_b64(a))
    x, y = int(_num(a, "x", 0)), int(_num(a, "y", 0))
    if not (0 <= x < w and 0 <= y < h):
        raise ValueError("pixel outside image (%dx%d)" % (w, h))
    o = (y * w + x) * 4
    r, g, b, al = px[o:o+4]
    return {"x": x, "y": y, "rgba": [r, g, b, al],
            "hex": "#%02x%02x%02x" % (r, g, b), "width": w, "height": h}

def image_clipper(a):
    w, h, px, fmt = _decode_image(_b64(a))
    x, y = int(_num(a, "x", 0)), int(_num(a, "y", 0))
    cw = int(_num(a, "width", w - x)); ch = int(_num(a, "height", h - y))
    if x < 0 or y < 0 or cw <= 0 or ch <= 0 or x + cw > w or y + ch > h:
        raise ValueError("clip rectangle outside image (%dx%d)" % (w, h))
    out = bytearray(cw * ch * 4)
    for row in range(ch):
        s = ((y + row) * w + x) * 4
        out[row*cw*4:(row+1)*cw*4] = px[s:s+cw*4]
    return _out(_png_encode(cw, ch, out), "png", width=cw, height=ch)

def image_compressor(a):
    raw = _b64(a)
    w, h, px, fmt = _decode_image(raw)
    scale = _num(a, "scale", 1.0)
    if not 0.05 <= scale <= 1.0:
        raise ValueError("scale must be 0.05..1")
    colours = int(_num(a, "colours", 0))
    if scale < 1.0:
        nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
        px, w, h = _resize(w, h, px, nw, nh), nw, nh
    if colours:
        if not 2 <= colours <= 256:
            raise ValueError("colours must be 2..256")
        bits = max(1, round(math.log2(colours) / 3))
        mask = (0xFF << (8 - bits)) & 0xFF if bits < 8 else 0xFF
        for i in range(w * h):
            for c in range(3):
                px[i*4+c] = px[i*4+c] & mask
    opaque = all(px[i*4+3] == 255 for i in range(w * h))
    data = _png_encode(w, h, px, level=9, rgb_only=opaque)
    return _out(data, "png", width=w, height=h, bytes_before=len(raw),
                saved_percent=round(100 * (1 - len(data) / len(raw)), 1),
                note="re-encoded PNG (filter+zlib); scale/colours shrink more")

def image_converter(a):
    raw = _b64(a)
    w, h, px, fmt = _decode_image(raw)
    to = str(a.get("to", "png")).lower()
    data = _encode_image(w, h, px, to)
    return _out(data, to, width=w, height=h, from_format=fmt)

def _rotate(w, h, px, degrees):
    rad = math.radians(degrees)
    cosr, sinr = abs(math.cos(rad)), abs(math.sin(rad))
    nw = max(1, round(w * cosr + h * sinr))
    nh = max(1, round(w * sinr + h * cosr))
    _check_dims(nw, nh)
    out = bytearray(nw * nh * 4)
    c, s = math.cos(-rad), math.sin(-rad)
    for y in range(nh):
        for x in range(nw):
            dx, dy = x - nw / 2, y - nh / 2
            sx = round(dx * c - dy * s + w / 2)
            sy = round(dx * s + dy * c + h / 2)
            if 0 <= sx < w and 0 <= sy < h:
                so, do = (sy * w + sx) * 4, (y * nw + x) * 4
                out[do:do+4] = px[so:so+4]
    return nw, nh, out

def image_de_skewer(a):
    w, h, px, fmt = _decode_image(_b64(a))
    if a.get("degrees") is not None:
        deg = _num(a, "degrees")
        if not -45 <= deg <= 45:
            raise ValueError("degrees must be -45..45")
        nw, nh, out = _rotate(w, h, px, deg)
        return _out(_png_encode(nw, nh, out), "png", width=nw, height=nh,
                    rotated_degrees=deg)
    # Estimate skew: projection-profile variance over candidate angles
    # on a downscaled binarised copy, then rotate by the best correction.
    scale = min(1.0, 400 / max(w, h))
    sw, sh = max(1, round(w * scale)), max(1, round(h * scale))
    small = _resize(w, h, px, sw, sh)
    dark = [(x, y) for y in range(sh) for x in range(sw)
            if small[(y*sw+x)*4+3] > 128 and
            sum(small[(y*sw+x)*4:(y*sw+x)*4+3]) < 384]
    if len(dark) < 50:
        raise ValueError("not enough dark content to estimate skew; "
                         "pass degrees explicitly")
    best = None
    for cand10 in range(-100, 101, 5):
        cand = cand10 / 10.0
        s = math.sin(math.radians(cand))
        rows = collections.Counter(round(y - x * s) for x, y in dark)
        score = sum(n * n for n in rows.values())
        if best is None or score > best[0]:
            best = (score, cand)
    # Text lines tilted by `best` degrees need rotation by -best... sign
    # convention: row index y - x*sin(cand) flattens lines rising with
    # slope sin(cand); rotating image by -cand levels them.
    correction = -best[1]
    nw, nh, out = _rotate(w, h, px, correction)
    return _out(_png_encode(nw, nh, out), "png", width=nw, height=nh,
                estimated_skew_degrees=best[1], rotated_degrees=correction,
                note="projection-profile estimate, +-0.5 degree steps")

def image_splitter(a):
    w, h, px, fmt = _decode_image(_b64(a))
    cols = max(1, min(16, int(_num(a, "cols", 2))))
    rows = max(1, min(16, int(_num(a, "rows", 2))))
    tiles = []
    for r in range(rows):
        for c in range(cols):
            x0, x1 = c * w // cols, (c + 1) * w // cols
            y0, y1 = r * h // rows, (r + 1) * h // rows
            tw, th = x1 - x0, y1 - y0
            tile = bytearray(tw * th * 4)
            for y in range(th):
                s = ((y0 + y) * w + x0) * 4
                tile[y*tw*4:(y+1)*tw*4] = px[s:s+tw*4]
            tiles.append({"row": r, "col": c, "width": tw, "height": th,
                          "data_b64": base64.b64encode(
                              _png_encode(tw, th, tile)).decode()})
    return {"cols": cols, "rows": rows, "tiles": tiles}

def _image_list(a, key="images"):
    items = a.get(key)
    if not isinstance(items, list) or not items or len(items) > 32:
        raise ValueError(key + " must be a list of 1..32 base64 images")
    return [_decode_image(_b64({"input": it})) for it in items]

def image_stitcher(a):
    imgs = _image_list(a)
    direction = str(a.get("direction", "horizontal")).lower()
    if direction not in ("horizontal", "vertical"):
        raise ValueError("direction must be horizontal or vertical")
    if direction == "horizontal":
        th = max(im[1] for im in imgs)
        tw = sum(im[0] for im in imgs)
    else:
        tw = max(im[0] for im in imgs)
        th = sum(im[1] for im in imgs)
    _check_dims(tw, th)
    out = bytearray(tw * th * 4)
    ox = oy = 0
    for w, h, px, _f in imgs:
        for y in range(h):
            s, d = y * w * 4, ((oy + y) * tw + ox) * 4
            out[d:d+w*4] = px[s:s+w*4]
        if direction == "horizontal":
            ox += w
        else:
            oy += h
    return _out(_png_encode(tw, th, out), "png", width=tw, height=th,
                images=len(imgs), direction=direction)

def image_tracer(a):
    w, h, px, fmt = _decode_image(_b64(a))
    max_dim = max(16, min(512, int(_num(a, "max_dim", 160))))
    if max(w, h) > max_dim:
        scale = max_dim / max(w, h)
        nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
        px, w, h = _resize(w, h, px, nw, nh), nw, nh
    # Exact run-length vectorisation: merge horizontal runs of one colour.
    rects = []
    for y in range(h):
        x = 0
        while x < w:
            o = (y * w + x) * 4
            colour = bytes(px[o:o+4])
            x2 = x + 1
            while x2 < w and bytes(px[(y*w+x2)*4:(y*w+x2)*4+4]) == colour:
                x2 += 1
            if colour[3] > 0:
                rects.append('<rect x="%d" y="%d" width="%d" height="1" '
                             'fill="#%02x%02x%02x" fill-opacity="%.2f"/>'
                             % (x, y, x2 - x, colour[0], colour[1],
                                colour[2], colour[3] / 255))
            x = x2
        if len(rects) > 60_000:
            raise ValueError("too detailed to trace; lower max_dim")
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" '
           'width="%d" height="%d">%s</svg>' % (w, h, w, h, "".join(rects)))
    return {"svg": svg, "width": w, "height": h, "rects": len(rects),
            "note": "exact run-length trace at traced resolution, "
                    "not curve fitting"}

def artwork_enhancer(a):
    w, h, px, fmt = _decode_image(_b64(a))
    contrast = _num(a, "contrast", 1.15)
    brightness = _num(a, "brightness", 0)
    sharpen = _num(a, "sharpen", 0.5)
    if not 0.2 <= contrast <= 3 or not -128 <= brightness <= 128 \
            or not 0 <= sharpen <= 2:
        raise ValueError("contrast 0.2..3, brightness -128..128, sharpen 0..2")
    # Autocontrast stretch from 1st/99th percentile luminance.
    lums = sorted(sum(px[i*4:i*4+3]) // 3 for i in range(0, w*h, max(1, w*h//50000)))
    lo, hi = lums[len(lums)//100], lums[-max(1, len(lums)//100)]
    out = bytearray(px)
    for i in range(w * h):
        for c in range(3):
            v = px[i*4+c]
            if hi > lo:
                v = (v - lo) * 255 / (hi - lo)
            v = (v - 128) * contrast + 128 + brightness
            out[i*4+c] = max(0, min(255, round(v)))
    if sharpen > 0 and w > 2 and h > 2:
        src = bytes(out)
        for y in range(1, h - 1):
            for x in range(1, w - 1):
                o = (y * w + x) * 4
                for c in range(3):
                    blur = (src[o-w*4+c] + src[o+w*4+c] + src[o-4+c] +
                            src[o+4+c]) / 4
                    v = src[o+c] + sharpen * (src[o+c] - blur)
                    out[o+c] = max(0, min(255, round(v)))
    return _out(_png_encode(w, h, out), "png", width=w, height=h,
                note="classic autocontrast/contrast/unsharp; no AI model")

def background_remover(a):
    w, h, px, fmt = _decode_image(_b64(a))
    tol = _num(a, "tolerance", 32)
    if not 0 <= tol <= 255:
        raise ValueError("tolerance 0..255")
    corners = [(0, 0), (w-1, 0), (0, h-1), (w-1, h-1)]
    seeds = [bytes(px[(y*w+x)*4:(y*w+x)*4+3]) for x, y in corners]
    def is_bg(i):
        return any(max(abs(px[i*4+c] - s[c]) for c in range(3)) <= tol
                   for s in seeds)
    # Flood fill from the border so same-coloured interior survives.
    seen = bytearray(w * h)
    stack = [x for x in range(w)] + [(h-1)*w + x for x in range(w)] + \
            [y*w for y in range(h)] + [y*w + w-1 for y in range(h)]
    removed = 0
    out = bytearray(px)
    while stack:
        i = stack.pop()
        if seen[i]:
            continue
        seen[i] = 1
        if not is_bg(i):
            continue
        out[i*4+3] = 0
        removed += 1
        x, y = i % w, i // w
        if x > 0: stack.append(i - 1)
        if x < w - 1: stack.append(i + 1)
        if y > 0: stack.append(i - w)
        if y < h - 1: stack.append(i + w)
    return _out(_png_encode(w, h, out), "png", width=w, height=h,
                removed_percent=round(100 * removed / (w * h), 1),
                note="border flood-fill: solid backgrounds only, "
                        "no segmentation model")

def substrata(a):
    """Layer compositor: base image + overlay layers with offset/opacity."""
    w, h, px, fmt = _decode_image(_b64(a))
    layers = a.get("layers")
    if not isinstance(layers, list) or not layers or len(layers) > 16:
        raise ValueError("layers must be a list of 1..16 "
                         "{input, x, y, opacity} objects")
    out = bytearray(px)
    for layer in layers:
        if not isinstance(layer, dict):
            raise ValueError("each layer must be an object")
        lw, lh, lpx, _f = _decode_image(_b64(layer))
        ox, oy = int(_num(layer, "x", 0)), int(_num(layer, "y", 0))
        opacity = _num(layer, "opacity", 1.0)
        if not 0 <= opacity <= 1:
            raise ValueError("opacity 0..1")
        for y in range(lh):
            cy = oy + y
            if not 0 <= cy < h:
                continue
            for x in range(lw):
                cx = ox + x
                if not 0 <= cx < w:
                    continue
                s, d = (y*lw+x)*4, (cy*w+cx)*4
                alpha = lpx[s+3] / 255 * opacity
                for c in range(3):
                    out[d+c] = round(lpx[s+c] * alpha +
                                     out[d+c] * (1 - alpha))
                out[d+3] = round(255 * (alpha + out[d+3]/255 * (1-alpha)))
    return _out(_png_encode(w, h, out), "png", width=w, height=h,
                layers=len(layers),
                note="alpha layer compositing (base + overlays)")

_FONT5x7 = {
 "A":("01110","10001","10001","11111","10001","10001","10001"),
 "B":("11110","10001","10001","11110","10001","10001","11110"),
 "C":("01110","10001","10000","10000","10000","10001","01110"),
 "D":("11100","10010","10001","10001","10001","10010","11100"),
 "E":("11111","10000","10000","11110","10000","10000","11111"),
 "F":("11111","10000","10000","11110","10000","10000","10000"),
 "G":("01110","10001","10000","10111","10001","10001","01111"),
 "H":("10001","10001","10001","11111","10001","10001","10001"),
 "I":("01110","00100","00100","00100","00100","00100","01110"),
 "J":("00111","00010","00010","00010","00010","10010","01100"),
 "K":("10001","10010","10100","11000","10100","10010","10001"),
 "L":("10000","10000","10000","10000","10000","10000","11111"),
 "M":("10001","11011","10101","10101","10001","10001","10001"),
 "N":("10001","11001","10101","10011","10001","10001","10001"),
 "O":("01110","10001","10001","10001","10001","10001","01110"),
 "P":("11110","10001","10001","11110","10000","10000","10000"),
 "Q":("01110","10001","10001","10001","10101","10010","01101"),
 "R":("11110","10001","10001","11110","10100","10010","10001"),
 "S":("01111","10000","10000","01110","00001","00001","11110"),
 "T":("11111","00100","00100","00100","00100","00100","00100"),
 "U":("10001","10001","10001","10001","10001","10001","01110"),
 "V":("10001","10001","10001","10001","10001","01010","00100"),
 "W":("10001","10001","10001","10101","10101","11011","10001"),
 "X":("10001","01010","00100","00100","00100","01010","10001"),
 "Y":("10001","01010","00100","00100","00100","00100","00100"),
 "Z":("11111","00001","00010","00100","01000","10000","11111"),
 "0":("01110","10001","10011","10101","11001","10001","01110"),
 "1":("00100","01100","00100","00100","00100","00100","01110"),
 "2":("01110","10001","00001","00010","00100","01000","11111"),
 "3":("11111","00010","00100","00010","00001","10001","01110"),
 "4":("00010","00110","01010","10010","11111","00010","00010"),
 "5":("11111","10000","11110","00001","00001","10001","01110"),
 "6":("00110","01000","10000","11110","10001","10001","01110"),
 "7":("11111","00001","00010","00100","01000","01000","01000"),
 "8":("01110","10001","10001","01110","10001","10001","01110"),
 "9":("01110","10001","10001","01111","00001","00010","01100"),
 " ":("00000",)*7, ".":("00000","00000","00000","00000","00000","01100","01100"),
 "-":("00000","00000","00000","01110","00000","00000","00000"),
 "@":("01110","10001","10111","10101","10110","10000","01110"),
 "(c)":("01110","10001","10110","10100","10110","10001","01110"),
}
def _draw_text(px, w, h, text, ox, oy, scale, rgb, alpha):
    cx = ox
    for ch in text.upper():
        glyph = _FONT5x7.get(ch, _FONT5x7[" "])
        for gy, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit != "1":
                    continue
                for dy in range(scale):
                    for dx in range(scale):
                        x, y = cx + gx*scale + dx, oy + gy*scale + dy
                        if 0 <= x < w and 0 <= y < h:
                            o = (y*w+x)*4
                            for c in range(3):
                                px[o+c] = round(rgb[c]*alpha +
                                                px[o+c]*(1-alpha))
        cx += 6 * scale
    return cx - ox

def watermarker(a):
    w, h, px, fmt = _decode_image(_b64(a))
    text = str(a.get("text", "(c)"))[:60] or "(c)"
    opacity = _num(a, "opacity", 0.45)
    if not 0.05 <= opacity <= 1:
        raise ValueError("opacity 0.05..1")
    tile = bool(a.get("tile"))
    out = bytearray(px)
    scale = max(1, min(8, w // max(60, len(text) * 6)))
    tw = len(text) * 6 * scale
    if tile:
        step_x, step_y = tw + 40, 7 * scale + 60
        for oy in range(10, h, step_y):
            for ox in range(10, w, step_x):
                _draw_text(out, w, h, text, ox, oy, scale,
                           (255, 255, 255), opacity)
    else:
        _draw_text(out, w, h, text, max(0, w - tw - 8),
                   max(0, h - 7*scale - 8), scale, (255, 255, 255), opacity)
    return _out(_png_encode(w, h, out), "png", width=w, height=h,
                text=text, tiled=tile)

def seamless_scroll_generator(a):
    w, h, px, fmt = _decode_image(_b64(a))
    blend = max(2, min(w // 2, h // 2, int(_num(a, "blend", 32))))
    out = bytearray(px)
    # Crossfade left/right and top/bottom edges so the tile wraps.
    for y in range(h):
        for i in range(blend):
            t = i / blend
            lo, ro = (y*w+i)*4, (y*w+w-1-i)*4
            for c in range(4):
                lv, rv = px[lo+c], px[ro+c]
                out[lo+c] = round(lv*t + rv*(1-t)) if i == 0 else \
                    round(lv*(0.5+t/2) + rv*(0.5-t/2))
                out[ro+c] = out[lo+c] if i == 0 else \
                    round(rv*(0.5+t/2) + lv*(0.5-t/2))
    src = bytes(out)
    for x in range(w):
        for i in range(blend):
            t = i / blend
            to_, bo = (i*w+x)*4, ((h-1-i)*w+x)*4
            for c in range(4):
                tv, bv = src[to_+c], src[bo+c]
                out[to_+c] = round(tv*t + bv*(1-t)) if i == 0 else \
                    round(tv*(0.5+t/2) + bv*(0.5-t/2))
                out[bo+c] = out[to_+c] if i == 0 else \
                    round(bv*(0.5+t/2) + tv*(0.5-t/2))
    data = _png_encode(w, h, out)
    return _out(data, "png", width=w, height=h, blend=blend,
                css="background-repeat: repeat; animation: scroll 20s linear infinite;",
                note="edges crossfaded so the image tiles seamlessly")

# ---------------- graph calculator ----------------
def graph_calculator(a):
    import ast as _ast
    expr = str(a.get("input", "")).replace("^", "**")
    if not expr or len(expr) > 300:
        raise ValueError("expression required (max 300 chars)")
    xmin, xmax = _num(a, "xmin", -10), _num(a, "xmax", 10)
    if not xmin < xmax:
        raise ValueError("xmin must be < xmax")
    n = max(16, min(1000, int(_num(a, "points", 200))))
    funcs = {k: getattr(math, k) for k in
             ("sin", "cos", "tan", "sqrt", "log", "log10", "exp",
              "floor", "ceil", "asin", "acos", "atan")}
    funcs["abs"] = abs
    funcs.update({"pi": math.pi, "e": math.e})
    tree = _ast.parse(expr, mode="eval")
    def ev(node, x):
        if isinstance(node, _ast.Expression):
            return ev(node.body, x)
        if isinstance(node, _ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, _ast.Name):
            if node.id == "x":
                return x
            if node.id in funcs and isinstance(funcs[node.id], float):
                return funcs[node.id]
            raise ValueError("unknown name %s" % node.id)
        if isinstance(node, _ast.BinOp):
            l, r = ev(node.left, x), ev(node.right, x)
            ops = {_ast.Add: lambda: l+r, _ast.Sub: lambda: l-r,
                   _ast.Mult: lambda: l*r, _ast.Div: lambda: l/r,
                   _ast.Pow: lambda: l**r if abs(r) <= 100 else (_ for _ in ()).throw(ValueError("exponent too large")),
                   _ast.Mod: lambda: l % r}
            if type(node.op) in ops:
                return ops[type(node.op)]()
        if isinstance(node, _ast.UnaryOp) and isinstance(node.op, (_ast.USub, _ast.UAdd)):
            v = ev(node.operand, x)
            return -v if isinstance(node.op, _ast.USub) else v
        if isinstance(node, _ast.Call) and isinstance(node.func, _ast.Name) \
                and node.func.id in funcs and callable(funcs[node.func.id]):
            return funcs[node.func.id](*[ev(arg, x) for arg in node.args])
        raise ValueError("unsupported expression")
    pts = []
    for i in range(n + 1):
        x = xmin + (xmax - xmin) * i / n
        try:
            y = ev(tree, x)
            if not math.isfinite(y) or abs(y) > 1e12:
                y = None
        except (ValueError, ZeroDivisionError, OverflowError):
            y = None
        pts.append((round(x, 6), None if y is None else round(y, 6)))
    ys = [y for _x, y in pts if y is not None]
    if not ys:
        raise ValueError("expression has no finite values in range")
    ymin, ymax = min(ys), max(ys)
    if ymin == ymax:
        ymin, ymax = ymin - 1, ymax + 1
    W, H, pad = 640, 400, 40
    def sx(x): return pad + (x - xmin) / (xmax - xmin) * (W - 2*pad)
    def sy(y): return H - pad - (y - ymin) / (ymax - ymin) * (H - 2*pad)
    segs, cur = [], []
    for x, y in pts:
        if y is None or not (ymin - (ymax-ymin) <= y <= ymax + (ymax-ymin)):
            if len(cur) > 1:
                segs.append(cur)
            cur = []
            continue
        cur.append("%.1f,%.1f" % (sx(x), sy(max(ymin, min(ymax, y)))))
    if len(cur) > 1:
        segs.append(cur)
    lines = "".join('<polyline fill="none" stroke="#14532d" stroke-width="2" '
                    'points="%s"/>' % " ".join(s) for s in segs)
    axis = ""
    if xmin < 0 < xmax:
        axis += '<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="#999"/>' % (sx(0), pad, sx(0), H-pad)
    if ymin < 0 < ymax:
        axis += '<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#999"/>' % (pad, sy(0), W-pad, sy(0))
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d">'
           '<rect width="100%%" height="100%%" fill="#fff"/>%s%s'
           '<text x="%d" y="%d" font-size="12">y = %s</text></svg>'
           % (W, H, axis, lines, pad, 24, html.escape(expr)))
    return {"svg": svg, "points": pts[::max(1, n//20)],
            "xmin": xmin, "xmax": xmax, "ymin": ymin, "ymax": ymax}

# ---------------- QR generator (byte mode, versions 1-10) ----------------
_QR_EC = {  # level -> per version: (ec codewords/block, [(blocks, data cw)])
 "L": [(7,[(1,19)]),(10,[(1,34)]),(15,[(1,55)]),(20,[(1,80)]),(26,[(1,108)]),
       (18,[(2,68)]),(20,[(2,78)]),(24,[(2,97)]),(30,[(2,116)]),
       (18,[(2,68),(2,69)])],
 "M": [(10,[(1,16)]),(16,[(1,28)]),(26,[(1,44)]),(18,[(2,32)]),(24,[(2,43)]),
       (16,[(4,27)]),(18,[(4,31)]),(22,[(2,38),(2,39)]),(22,[(3,36),(2,37)]),
       (26,[(4,43),(1,44)])],
 "Q": [(13,[(1,13)]),(22,[(1,22)]),(18,[(2,17)]),(26,[(2,24)]),
       (18,[(2,15),(2,16)]),(24,[(4,19)]),(18,[(2,14),(4,15)]),
       (22,[(4,18),(2,19)]),(20,[(4,16),(4,17)]),(24,[(6,19),(2,20)])],
 "H": [(17,[(1,9)]),(28,[(1,16)]),(22,[(2,13)]),(16,[(4,9)]),
       (22,[(2,11),(2,12)]),(28,[(4,15)]),(26,[(4,13),(1,14)]),
       (26,[(4,14),(2,15)]),(24,[(4,12),(4,13)]),(28,[(6,15),(2,16)])]}
_QR_ALIGN = [[], [6,18], [6,22], [6,26], [6,30], [6,34], [6,22,38],
             [6,24,42], [6,26,46], [6,28,50]]
_QR_REMAINDER = [0, 7, 7, 7, 7, 7, 0, 0, 0, 0]
_QR_VERSION_INFO = {7: 0x07C94, 8: 0x085BC, 9: 0x09A99, 10: 0x0A4D3}
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]

def _gf_mul(a, b):
    return 0 if a == 0 or b == 0 else _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]

def _rs_ec(data, n_ec):
    gen = _rs_gen(n_ec)[1:]  # drop leading 1 coefficient
    res = [0] * n_ec
    for byte in data:
        factor = byte ^ res.pop(0)
        res.append(0)
        for i in range(n_ec):
            res[i] ^= _gf_mul(gen[i], factor)
    return res

_RS_GEN_CACHE = {0: [1]}
def _rs_gen(n):
    if n in _RS_GEN_CACHE:
        return _RS_GEN_CACHE[n]
    prev = _rs_gen(n - 1)
    out = [0] * (len(prev) + 1)
    for i, coef in enumerate(prev):
        out[i] ^= coef
        out[i + 1] ^= _gf_mul(coef, _GF_EXP[n - 1])
    _RS_GEN_CACHE[n] = out
    return out

def _qr_matrix(payload, level):
    for version in range(1, 11):
        ec_len, groups = _QR_EC[level][version - 1]
        data_cap = sum(n * d for n, d in groups)
        len_bits = 8 if version <= 9 else 16
        if 4 + len_bits + 8 * len(payload) <= data_cap * 8:
            break
    else:
        raise ValueError("text too long for QR version 10-%s "
                         "(max ~213 bytes at M)" % level)
    bits = []
    def put(val, n):
        for i in range(n - 1, -1, -1):
            bits.append((val >> i) & 1)
    put(0b0100, 4)
    put(len(payload), 8 if version <= 9 else 16)
    for b in payload:
        put(b, 8)
    put(0, min(4, data_cap * 8 - len(bits)))
    while len(bits) % 8:
        bits.append(0)
    pad = [0xEC, 0x11]
    i = 0
    while len(bits) < data_cap * 8:
        put(pad[i % 2], 8)
        i += 1
    data = [int("".join(map(str, bits[j:j+8])), 2)
            for j in range(0, len(bits), 8)]
    blocks, pos = [], 0
    for n_blocks, dlen in groups:
        for _ in range(n_blocks):
            blk = data[pos:pos+dlen]
            pos += dlen
            blocks.append((blk, _rs_ec(blk, ec_len)))
    final = []
    for i in range(max(len(b[0]) for b in blocks)):
        for blk, _ec in blocks:
            if i < len(blk):
                final.append(blk[i])
    for i in range(ec_len):
        for _blk, ec in blocks:
            final.append(ec[i])
    stream = []
    for byte in final:
        for i in range(7, -1, -1):
            stream.append((byte >> i) & 1)
    stream += [0] * _QR_REMAINDER[version - 1]

    size = 17 + 4 * version
    mod = [[None] * size for _ in range(size)]
    def setm(x, y, v):
        if 0 <= x < size and 0 <= y < size:
            mod[y][x] = v
    def finder(cx, cy):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                d = max(abs(dx), abs(dy))
                setm(cx + dx, cy + dy, 1 if d != 2 and d != 4 else 0)
    finder(3, 3); finder(size - 4, 3); finder(3, size - 4)
    for i in range(size):
        if mod[6][i] is None:
            mod[6][i] = 1 if i % 2 == 0 else 0
        if mod[i][6] is None:
            mod[i][6] = 1 if i % 2 == 0 else 0
    centers = _QR_ALIGN[version - 1]
    for cy in centers:
        for cx in centers:
            if centers and (cx, cy) in ((centers[0], centers[0]),
                    (centers[0], centers[-1]), (centers[-1], centers[0])):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    setm(cx + dx, cy + dy,
                         1 if max(abs(dx), abs(dy)) != 1 else 0)
    # Reserve format info + dark module.
    for i in range(9):
        if mod[8][i] is None: mod[8][i] = 0
        if mod[i][8] is None: mod[i][8] = 0
    for i in range(8):
        mod[8][size - 1 - i] = 0
        mod[size - 1 - i][8] = 0
    mod[size - 8][8] = 1
    if version >= 7:
        info = _QR_VERSION_INFO[version]
        for i in range(18):
            bit = (info >> i) & 1
            mod[i // 3][size - 11 + i % 3] = bit
            mod[size - 11 + i % 3][i // 3] = bit
    # Place data zigzag.
    bit_i, upward, x = 0, True, size - 1
    while x > 0:
        if x == 6:
            x -= 1
        ys = range(size - 1, -1, -1) if upward else range(size)
        for y in ys:
            for dx in (0, -1):
                xx = x + dx
                if mod[y][xx] is None:
                    mod[y][xx] = stream[bit_i] if bit_i < len(stream) else 0
                    bit_i += 1
        upward = not upward
        x -= 2
    if bit_i != len(stream):
        raise ValueError("internal QR capacity mismatch")

    data_cells = _qr_data_cells(version, size)
    best = None
    for mask in range(8):
        m = [row[:] for row in mod]
        for (cx, cy) in data_cells:
            if _qr_mask_bit(mask, cx, cy):
                m[cy][cx] ^= 1
        _qr_format(m, size, level, mask)
        score = _qr_penalty(m, size)
        if best is None or score < best[0]:
            best = (score, mask, m)
    return best[2], version, best[1]

def _qr_data_cells(version, size):
    mod = [[None] * size for _ in range(size)]
    def setm(x, y):
        if 0 <= x < size and 0 <= y < size:
            mod[y][x] = 0
    for cx, cy in ((3, 3), (size-4, 3), (3, size-4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                setm(cx+dx, cy+dy)
    for i in range(size):
        mod[6][i] = 0
        mod[i][6] = 0
    centers = _QR_ALIGN[version - 1]
    for cy in centers:
        for cx in centers:
            if centers and (cx, cy) in ((centers[0], centers[0]),
                    (centers[0], centers[-1]), (centers[-1], centers[0])):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    setm(cx+dx, cy+dy)
    for i in range(9):
        mod[8][i] = 0
        mod[i][8] = 0
    for i in range(8):
        mod[8][size-1-i] = 0
        mod[size-1-i][8] = 0
    if version >= 7:
        for i in range(18):
            mod[i//3][size-11+i % 3] = 0
            mod[size-11+i % 3][i//3] = 0
    return [(x, y) for y in range(size) for x in range(size)
            if mod[y][x] is None]

def _qr_mask_bit(mask, x, y):
    if mask == 0: return (x + y) % 2 == 0
    if mask == 1: return y % 2 == 0
    if mask == 2: return x % 3 == 0
    if mask == 3: return (x + y) % 3 == 0
    if mask == 4: return (y // 2 + x // 3) % 2 == 0
    if mask == 5: return (x*y) % 2 + (x*y) % 3 == 0
    if mask == 6: return ((x*y) % 2 + (x*y) % 3) % 2 == 0
    return ((x + y) % 2 + (x*y) % 3) % 2 == 0

def _qr_format(m, size, level, mask):
    ec_bits = {"L": 0b01, "M": 0b00, "Q": 0b11, "H": 0b10}[level]
    data = (ec_bits << 3) | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ (0x537 if rem >> 9 else 0)
    bits = ((data << 10) | (rem & 0x3FF)) ^ 0x5412
    def bit(i):
        return (bits >> i) & 1
    # First copy.
    for i in range(6):
        m[8][i] = bit(i)
    m[8][7] = bit(6)
    m[8][8] = bit(7)
    m[7][8] = bit(8)
    for i in range(9, 15):
        m[14 - i][8] = bit(i)
    # Second copy.
    for i in range(8):
        m[size - 1 - i][8] = bit(i)
    for i in range(8, 15):
        m[8][size - 15 + i] = bit(i)
    m[size - 8][8] = 1

def _qr_penalty(m, size):
    score = 0
    lines = m + [[m[y][x] for y in range(size)] for x in range(size)]
    for line in lines:
        run, prev = 1, line[0]
        for v in line[1:]:
            if v == prev:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run, prev = 1, v
        if run >= 5:
            score += run - 2
    for y in range(size - 1):
        for x in range(size - 1):
            if m[y][x] == m[y][x+1] == m[y+1][x] == m[y+1][x+1]:
                score += 3
    dark = sum(sum(row) for row in m)
    ratio = dark * 100 // (size * size)
    score += (abs(ratio - 50) // 5) * 10
    return score

def qr_generator(a):
    text = a.get("input", "")
    if not isinstance(text, str) or not text:
        raise ValueError("input text required")
    if len(text) > 400:
        raise ValueError("text too long")
    level = str(a.get("level", "M")).upper()
    if level not in _QR_EC:
        raise ValueError("level must be L, M, Q or H")
    scale = max(1, min(20, int(_num(a, "scale", 8))))
    matrix, version, mask = _qr_matrix(text.encode("utf-8"), level)
    size = len(matrix)
    quiet = 4
    dim = (size + 2 * quiet) * scale
    rects = []
    for y, row in enumerate(matrix):
        x = 0
        while x < size:
            if row[x]:
                x2 = x
                while x2 < size and row[x2]:
                    x2 += 1
                rects.append('<rect x="%d" y="%d" width="%d" height="%d"/>'
                             % ((x+quiet)*scale, (y+quiet)*scale,
                                (x2-x)*scale, scale))
                x = x2
            else:
                x += 1
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" '
           'width="%d" height="%d"><rect width="100%%" height="100%%" '
           'fill="#fff"/><g fill="#000">%s</g></svg>'
           % (dim, dim, dim, dim, "".join(rects)))
    return {"svg": svg, "version": version, "level": level, "mask": mask,
            "modules": size, "text": text,
            "matrix": ["".join(str(b) for b in row) for row in matrix]}

# ---------------- audio (WAV) ----------------
def _wav_read(raw):
    try:
        with wave.open(io.BytesIO(raw)) as w:
            ch, width, rate, n = (w.getnchannels(), w.getsampwidth(),
                                  w.getframerate(), w.getnframes())
            data = w.readframes(n)
    except (wave.Error, EOFError) as e:
        raise ValueError("not a readable WAV: %s" % e)
    if ch < 1 or ch > 8 or rate <= 0 or n > rate * 3600:
        raise ValueError("WAV parameters out of bounds")
    samples = []
    if width == 1:
        samples = [(b - 128) / 128 for b in data]
    elif width == 2:
        samples = [v / 32768 for v in struct.unpack("<%dh" % (len(data)//2), data)]
    elif width == 3:
        for i in range(0, len(data) - 2, 3):
            v = data[i] | data[i+1] << 8 | data[i+2] << 16
            if v & 0x800000:
                v -= 1 << 24
            samples.append(v / 8388608)
    elif width == 4:
        samples = [v / 2147483648 for v in
                   struct.unpack("<%di" % (len(data)//4), data)]
    else:
        raise ValueError("unsupported WAV sample width")
    return ch, rate, samples  # interleaved floats -1..1

def _wav_write(ch, rate, samples):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack(
            "<h", max(-32768, min(32767, round(s * 32767)))) for s in samples))
    return buf.getvalue()

def _fft(vals):
    n = len(vals)
    if n == 1:
        return vals
    even, odd = _fft(vals[0::2]), _fft(vals[1::2])
    out = [0j] * n
    for k in range(n // 2):
        t = complex(math.cos(-2*math.pi*k/n), math.sin(-2*math.pi*k/n)) * odd[k]
        out[k], out[k + n//2] = even[k] + t, even[k] - t
    return out

def audio_atlas(a):
    ch, rate, s = _wav_read(_b64(a))
    frames = len(s) // ch
    if frames == 0:
        raise ValueError("empty WAV")
    peak = max(abs(v) for v in s)
    rms = math.sqrt(sum(v*v for v in s) / len(s))
    mono = [sum(s[i*ch:(i+1)*ch]) / ch for i in range(frames)]
    silent = sum(1 for v in mono if abs(v) < 0.001) / frames
    zc = sum(1 for i in range(1, frames) if (mono[i-1] < 0) != (mono[i] < 0))
    # Spectrum of a middle 4096-sample window (or zero-padded).
    n = 4096
    start = max(0, frames // 2 - n // 2)
    window = [(mono[start+i] if start+i < frames else 0) *
              (0.5 - 0.5 * math.cos(2*math.pi*i/(n-1))) for i in range(n)]
    spec = _fft([complex(v, 0) for v in window])
    mags = [abs(spec[k]) for k in range(n // 2)]
    bands = {}
    edges = [(0, 60), (60, 250), (250, 2000), (2000, 6000), (6000, rate//2)]
    total_mag = sum(mags) or 1
    for lo, hi in edges:
        if lo >= rate // 2:
            continue
        k0, k1 = int(lo * n / rate), max(int(hi * n / rate), int(lo*n/rate)+1)
        bands["%d-%dHz" % (lo, min(hi, rate//2))] = round(
            sum(mags[k0:k1]) / total_mag, 4)
    peak_bin = max(range(1, len(mags)), key=lambda k: mags[k])
    return {"format": "wav", "channels": ch, "sample_rate": rate,
            "frames": frames, "duration_seconds": round(frames / rate, 3),
            "peak_dbfs": round(20 * math.log10(peak), 2) if peak else None,
            "rms_dbfs": round(20 * math.log10(rms), 2) if rms else None,
            "silence_percent": round(100 * silent, 1),
            "zero_crossings_per_second": round(zc / (frames / rate), 1),
            "dominant_frequency_hz": round(peak_bin * rate / n, 1),
            "band_energy_share": bands}

def audio_normaliser(a):
    ch, rate, s = _wav_read(_b64(a))
    mode = str(a.get("mode", "peak")).lower()
    target_db = _num(a, "target_db", -1.0)
    if not -60 <= target_db <= 0:
        raise ValueError("target_db -60..0")
    if mode == "peak":
        level = max((abs(v) for v in s), default=0)
    elif mode == "rms":
        level = math.sqrt(sum(v*v for v in s) / len(s)) if s else 0
    else:
        raise ValueError("mode must be peak or rms")
    if level == 0:
        raise ValueError("silent audio cannot be normalised")
    gain = (10 ** (target_db / 20)) / level
    # Never clip: cap gain so peak <= 0 dBFS, and say so.
    peak = max(abs(v) for v in s)
    capped = gain * peak > 1.0
    if capped:
        gain = 1.0 / peak
    out = [v * gain for v in s]
    return _out(_wav_write(ch, rate, out), "wav", mode=mode,
                gain_db=round(20 * math.log10(gain), 2),
                capped_to_avoid_clipping=capped,
                duration_seconds=round(len(s) / ch / rate, 3))

def audio_trimmer(a):
    ch, rate, s = _wav_read(_b64(a))
    frames = len(s) // ch
    start = _num(a, "start", 0)
    end = _num(a, "end", frames / rate)
    if start < 0 or end <= start or start >= frames / rate:
        raise ValueError("need 0 <= start < end within the audio")
    f0, f1 = int(start * rate), min(frames, int(end * rate))
    out = s[f0*ch:f1*ch]
    return _out(_wav_write(ch, rate, out), "wav",
                duration_seconds=round((f1 - f0) / rate, 3),
                start=start, end=round(f1 / rate, 3))

# ---------------- AVI (RIFF) ----------------
def _riff_chunks(raw, start, end):
    """Yield (fourcc, data_start, data_size, chunk_start) at one level."""
    pos = start
    while pos + 8 <= end:
        fourcc = raw[pos:pos+4]
        size = struct.unpack("<I", raw[pos+4:pos+8])[0]
        if pos + 8 + size > end + 1:
            raise ValueError("truncated RIFF chunk %r" % fourcc)
        yield fourcc, pos + 8, size, pos
        pos += 8 + size + (size & 1)

def _avi_parse(raw):
    if raw[:4] != b"RIFF" or raw[8:12] != b"AVI ":
        raise ValueError("not an AVI file")
    streams, movi, avih = [], None, None
    for fourcc, ds, size, _cs in _riff_chunks(raw, 12, len(raw)):
        if fourcc == b"LIST" and raw[ds:ds+4] == b"hdrl":
            for f2, d2, s2, _c2 in _riff_chunks(raw, ds+4, ds+size):
                if f2 == b"avih":
                    avih = raw[d2:d2+s2]
                elif f2 == b"LIST" and raw[d2:d2+4] == b"strl":
                    stream = {}
                    for f3, d3, s3, _c3 in _riff_chunks(raw, d2+4, d2+s2):
                        stream[f3.decode("latin1")] = raw[d3:d3+s3]
                    streams.append(stream)
        elif fourcc == b"LIST" and raw[ds:ds+4] == b"movi":
            movi = (ds + 4, ds + size)
    if movi is None:
        raise ValueError("AVI has no movi list")
    return streams, movi, avih

def _avi_stream_kind(stream):
    strh = stream.get("strh", b"")
    return strh[:4].decode("latin1") if len(strh) >= 4 else "?"

def _avi_chunks_in_movi(raw, movi):
    return list(_riff_chunks(raw, movi[0], movi[1]))

def audio_extractor(a):
    raw = _b64(a)
    if raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        ch, rate, s = _wav_read(raw)
        return _out(_wav_write(ch, rate, s), "wav",
                    note="input was already WAV audio; re-written as 16-bit PCM")
    streams, movi, _avih = _avi_parse(raw)
    audio_idx = [i for i, st in enumerate(streams)
                 if _avi_stream_kind(st) == "auds"]
    if not audio_idx:
        raise ValueError("AVI has no audio stream")
    idx = audio_idx[0]
    strf = streams[idx].get("strf", b"")
    if len(strf) < 16:
        raise ValueError("AVI audio stream has no format")
    fmt_tag, ch, rate = struct.unpack("<HHI", strf[:8])
    bits = struct.unpack("<H", strf[14:16])[0]
    data = bytearray()
    for fourcc, ds, size, _cs in _avi_chunks_in_movi(raw, movi):
        if fourcc[:2] == b"%02d" % idx and fourcc[2:] in (b"wb", b"wc"):
            data += raw[ds:ds+size]
    if not data:
        raise ValueError("AVI audio stream has no audio chunks")
    if fmt_tag == 1:  # PCM
        if bits not in (8, 16, 24, 32):
            raise ValueError("unsupported PCM bit depth %d" % bits)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(ch)
            w.setsampwidth(bits // 8)
            w.setframerate(rate)
            w.writeframes(bytes(data))
        return _out(buf.getvalue(), "wav", channels=ch, sample_rate=rate,
                    duration_seconds=round(len(data) / (rate * ch * bits/8), 3))
    if fmt_tag == 0x55:
        return _out(bytes(data), "mp3", channels=ch, sample_rate=rate,
                    note="MP3 frames extracted unchanged")
    raise ValueError("AVI audio codec 0x%x not extractable here "
                     "(PCM and MP3 only)" % fmt_tag)

def _avi_rebuild(raw, drop_audio=False, frame_range=None):
    """Rebuild AVI keeping hdrl (minus dropped stream) + selected movi
    chunks. idx1 is dropped (players rebuild it); stated in results."""
    streams, movi, _avih = _avi_parse(raw)
    audio_idx = {i for i, st in enumerate(streams)
                 if _avi_stream_kind(st) == "auds"}
    # Rebuild hdrl by filtering top-level structure manually.
    out_chunks = []
    video_frames_seen = 0
    keep_movi = []
    for fourcc, ds, size, cs in _avi_chunks_in_movi(raw, movi):
        is_video = fourcc[2:] in (b"dc", b"db")
        stream_no = int(fourcc[:2]) if fourcc[:2].isdigit() else -1
        if drop_audio and stream_no in audio_idx:
            continue
        if frame_range is not None:
            # Keep chunks whose video-frame position is in range; audio
            # chunks between kept frames ride along.
            if is_video:
                keep = frame_range[0] <= video_frames_seen < frame_range[1]
                video_frames_seen += 1
                if not keep:
                    continue
            elif not (frame_range[0] <= video_frames_seen <= frame_range[1]):
                continue
        keep_movi.append(raw[cs:cs+8+size+(size & 1)])
    for fourcc, ds, size, cs in _riff_chunks(raw, 12, len(raw)):
        if fourcc == b"LIST" and raw[ds:ds+4] == b"hdrl":
            inner = [b"hdrl"]
            stream_no = -1
            for f2, d2, s2, c2 in _riff_chunks(raw, ds+4, ds+size):
                if f2 == b"LIST" and raw[d2:d2+4] == b"strl":
                    stream_no += 1
                    if drop_audio and stream_no in audio_idx:
                        continue
                if f2 == b"avih" and (drop_audio or frame_range):
                    avih = bytearray(raw[d2:d2+s2])
                    if drop_audio and len(avih) >= 32:
                        n = struct.unpack("<I", avih[24:28])[0]
                        struct.pack_into("<I", avih, 24,
                                         max(1, n - len(audio_idx)))
                    if frame_range and len(avih) >= 20:
                        struct.pack_into("<I", avih, 16,
                                         frame_range[1] - frame_range[0])
                    inner.append(b"avih" + struct.pack("<I", len(avih)) +
                                 bytes(avih) + (b"\0" if len(avih) & 1 else b""))
                    continue
                inner.append(raw[c2:c2+8+s2+(s2 & 1)])
            body = b"".join(inner)
            out_chunks.append(b"LIST" + struct.pack("<I", len(body)) + body +
                              (b"\0" if len(body) & 1 else b""))
        elif fourcc == b"LIST" and raw[ds:ds+4] == b"movi":
            body = b"movi" + b"".join(keep_movi)
            out_chunks.append(b"LIST" + struct.pack("<I", len(body)) + body +
                              (b"\0" if len(body) & 1 else b""))
        elif fourcc == b"idx1":
            continue
        else:
            out_chunks.append(raw[cs:cs+8+size+(size & 1)])
    body = b"AVI " + b"".join(out_chunks)
    return b"RIFF" + struct.pack("<I", len(body)) + body

def video_muter(a):
    raw = _b64(a)
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        raise ValueError("GIF has no audio track to mute")
    streams, _movi, _avih = _avi_parse(raw)
    if not any(_avi_stream_kind(st) == "auds" for st in streams):
        raise ValueError("AVI has no audio stream (already silent)")
    data = _avi_rebuild(raw, drop_audio=True)
    return _out(data, "avi", bytes_before=len(raw),
                note="audio stream removed; idx1 index dropped "
                     "(players rebuild it)")

def _mp4_boxes(raw, start, end, depth=0):
    pos = start
    while pos + 8 <= end and depth < 6:
        size = struct.unpack(">I", raw[pos:pos+4])[0]
        kind = raw[pos+4:pos+8]
        header = 8
        if size == 1:
            size = struct.unpack(">Q", raw[pos+8:pos+16])[0]
            header = 16
        elif size == 0:
            size = end - pos
        if size < header or pos + size > end:
            raise ValueError("bad MP4 box")
        yield kind, pos + header, pos + size
        pos += size

def video_atlas(a):
    raw = _b64(a)
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        frames, delays, w, h = _gif_decode(raw)
        return {"format": "gif", "width": w, "height": h,
                "frames": len(frames),
                "duration_seconds": round(sum(delays) / 100, 2),
                "fps": round(len(frames) / (sum(delays) / 100), 2)
                if sum(delays) else None}
    if raw[:4] == b"RIFF" and raw[8:12] == b"AVI ":
        streams, movi, avih = _avi_parse(raw)
        info = {"format": "avi", "streams": []}
        if avih and len(avih) >= 40:
            usec, total = struct.unpack("<I", avih[:4])[0], \
                struct.unpack("<I", avih[16:20])[0]
            info["width"], info["height"] = struct.unpack("<II", avih[32:40])
            info["total_frames"] = total
            info["fps"] = round(1e6 / usec, 2) if usec else None
            info["duration_seconds"] = round(total * usec / 1e6, 2) if usec else None
        for st in streams:
            kind = _avi_stream_kind(st)
            entry = {"kind": kind}
            strh = st.get("strh", b"")
            if len(strh) >= 36:
                scale, rate = struct.unpack("<II", strh[20:28])
                length = struct.unpack("<I", strh[32:36])[0]
                entry["rate"] = round(rate / scale, 2) if scale else None
                entry["length"] = length
            info["streams"].append(entry)
        info["movi_chunks"] = len(_avi_chunks_in_movi(raw, movi))
        return info
    if len(raw) > 12 and raw[4:8] == b"ftyp":
        info = {"format": "mp4", "brand": raw[8:12].decode("latin1"),
                "tracks": []}
        def walk(start, end, depth=0):
            for kind, ds, de in _mp4_boxes(raw, start, end, depth):
                if kind == b"mvhd" and de - ds >= 20:
                    ver = raw[ds]
                    if ver == 1:
                        ts, dur = struct.unpack(">IQ", raw[ds+20:ds+32])
                    else:
                        ts, dur = struct.unpack(">II", raw[ds+12:ds+20])
                    info["duration_seconds"] = round(dur / ts, 2) if ts else None
                elif kind == b"tkhd" and de - ds >= 8:
                    w, h = struct.unpack(">II", raw[de-8:de])
                    info["tracks"].append({"width": w >> 16, "height": h >> 16})
                elif kind in (b"moov", b"trak", b"mdia"):
                    walk(ds, de, depth + 1)
                elif kind == b"hdlr" and de - ds >= 12:
                    handler = raw[ds+8:ds+12].decode("latin1")
                    if info["tracks"]:
                        info["tracks"][-1]["handler"] = handler
        walk(0, len(raw))
        info["note"] = "container metadata only; MP4 frames are not decoded here"
        return info
    raise ValueError("video must be GIF, AVI or MP4 (metadata)")

def frame_extractor(a):
    raw = _b64(a)
    index = int(_num(a, "frame", 0))
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        frames, delays, w, h = _gif_decode(raw)
        if not 0 <= index < len(frames):
            raise ValueError("frame %d out of range (0..%d)"
                             % (index, len(frames) - 1))
        return _out(_png_encode(w, h, frames[index]), "png", width=w,
                    height=h, frame=index, frames=len(frames),
                    at_seconds=round(sum(delays[:index]) / 100, 2))
    streams, movi, _avih = _avi_parse(raw)
    vidx = [i for i, st in enumerate(streams)
            if _avi_stream_kind(st) == "vids"]
    if not vidx:
        raise ValueError("AVI has no video stream")
    strf = streams[vidx[0]].get("strf", b"")
    if len(strf) < 40:
        raise ValueError("AVI video stream has no format")
    w, h = struct.unpack("<ii", strf[4:12])
    bpp, comp = struct.unpack("<H", strf[14:16])[0], strf[16:20]
    if comp not in (b"\0\0\0\0", b"DIB ") or bpp not in (24, 32):
        raise ValueError("only uncompressed AVI frames can be extracted "
                         "(codec %r)" % comp)
    frames = [(ds, size) for fourcc, ds, size, _cs
              in _avi_chunks_in_movi(raw, movi)
              if fourcc[2:] in (b"dc", b"db")]
    if not 0 <= index < len(frames):
        raise ValueError("frame %d out of range (0..%d)"
                         % (index, len(frames) - 1))
    ds, size = frames[index]
    # Wrap raw DIB rows in a BMP header and reuse the BMP decoder.
    bmp = bytearray(54)
    bmp[0:2] = b"BM"
    struct.pack_into("<IHHI", bmp, 2, 54 + size, 0, 0, 54)
    struct.pack_into("<IiiHH", bmp, 14, 40, w, h, 1, bpp)
    bw, bh, px = _bmp_decode(bytes(bmp) + raw[ds:ds+size])
    return _out(_png_encode(bw, bh, px), "png", width=bw, height=bh,
                frame=index, frames=len(frames))

def video_trimmer(a):
    raw = _b64(a)
    start, end = _num(a, "start", 0), _num(a, "end", None)
    if start < 0 or (end is not None and end <= start):
        raise ValueError("need 0 <= start < end (seconds)")
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        frames, delays, w, h = _gif_decode(raw)
        keep_f, keep_d, t = [], [], 0.0
        for frame, delay in zip(frames, delays):
            dur = delay / 100
            if t + dur > start and (end is None or t < end):
                keep_f.append(frame)
                keep_d.append(delay)
            t += dur
        if not keep_f:
            raise ValueError("trim range contains no frames")
        return _out(_gif_encode(w, h, keep_f, keep_d), "gif", width=w,
                    height=h, frames=len(keep_f),
                    duration_seconds=round(sum(keep_d) / 100, 2))
    streams, movi, avih = _avi_parse(raw)
    if not avih or len(avih) < 20:
        raise ValueError("AVI missing header")
    usec = struct.unpack("<I", avih[:4])[0]
    if not usec:
        raise ValueError("AVI frame rate unknown")
    fps = 1e6 / usec
    total = sum(1 for f, _d, _s, _c in _avi_chunks_in_movi(raw, movi)
                if f[2:] in (b"dc", b"db"))
    f0 = int(start * fps)
    f1 = total if end is None else min(total, int(end * fps))
    if f0 >= total or f1 <= f0:
        raise ValueError("trim range contains no frames")
    data = _avi_rebuild(raw, frame_range=(f0, f1))
    return _out(data, "avi", frames=f1 - f0, fps=round(fps, 2),
                note="idx1 index dropped (players rebuild it)")

def video_to_gif(a):
    if a.get("frames"):
        imgs = _image_list(a, "frames")
        fps = _num(a, "fps", 10)
        if not 0.1 <= fps <= 50:
            raise ValueError("fps 0.1..50")
        w, h = imgs[0][0], imgs[0][1]
        frames = []
        for iw, ih, px, _f in imgs:
            frames.append(px if (iw, ih) == (w, h)
                          else _resize(iw, ih, px, w, h))
        delay = max(2, round(100 / fps))
        return _out(_gif_encode(w, h, frames, [delay] * len(frames)),
                    "gif", width=w, height=h, frames=len(frames), fps=fps)
    raw = _b64(a)
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        frames, delays, w, h = _gif_decode(raw)
        max_dim = int(_num(a, "max_dim", 0))
        if max_dim and max(w, h) > max_dim:
            scale = max_dim / max(w, h)
            nw, nh = max(1, round(w*scale)), max(1, round(h*scale))
            frames = [_resize(w, h, f, nw, nh) for f in frames]
            w, h = nw, nh
        return _out(_gif_encode(w, h, frames, delays), "gif", width=w,
                    height=h, frames=len(frames),
                    note="re-encoded (palette-quantised)")
    # AVI uncompressed frames.
    streams, movi, avih = _avi_parse(raw)
    vidx = [i for i, st in enumerate(streams)
            if _avi_stream_kind(st) == "vids"]
    if not vidx:
        raise ValueError("AVI has no video stream")
    strf = streams[vidx[0]].get("strf", b"")
    w, h = struct.unpack("<ii", strf[4:12])
    bpp, comp = struct.unpack("<H", strf[14:16])[0], strf[16:20]
    if comp not in (b"\0\0\0\0", b"DIB ") or bpp not in (24, 32):
        raise ValueError("only uncompressed AVI can become GIF here "
                         "(codec %r); or pass frames:[...] images" % comp)
    fps = 1e6 / struct.unpack("<I", avih[:4])[0] if avih else 10
    step = max(1, int(_num(a, "step", 1)))
    frames = []
    chunks = [(ds, size) for f, ds, size, _c in _avi_chunks_in_movi(raw, movi)
              if f[2:] in (b"dc", b"db")]
    for ds, size in chunks[::step][:MAX_FRAMES]:
        bmp = bytearray(54)
        bmp[0:2] = b"BM"
        struct.pack_into("<IHHI", bmp, 2, 54 + size, 0, 0, 54)
        struct.pack_into("<IiiHH", bmp, 14, 40, w, h, 1, bpp)
        _bw, _bh, px = _bmp_decode(bytes(bmp) + raw[ds:ds+size])
        frames.append(px)
    if not frames:
        raise ValueError("AVI has no video frames")
    delay = max(2, round(100 * step / fps))
    return _out(_gif_encode(abs(w), abs(h), frames, [delay] * len(frames)),
                "gif", width=abs(w), height=abs(h), frames=len(frames))

def _recording_check(a, kind):
    raw = _b64(a)
    if raw[:4] == b"\x1a\x45\xdf\xa3":
        fmt = "webm"
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        fmt = "wav"
        ch, rate, s = _wav_read(raw)
        return {"format": fmt, "bytes": len(raw), "channels": ch,
                "sample_rate": rate,
                "duration_seconds": round(len(s) / ch / rate, 2),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "note": "recorded in the browser; validated here, "
                        "not stored by the room"}
    elif len(raw) > 12 and raw[4:8] == b"ftyp":
        fmt = "mp4"
    elif raw[:4] == b"OggS":
        fmt = "ogg"
    else:
        raise ValueError("recording container not recognised "
                         "(webm/wav/mp4/ogg expected)")
    return {"format": fmt, "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "note": "%s recorded in the browser (device permission); "
                    "validated here, not stored by the room" % kind}

def voice_recorder(a):
    return _recording_check(a, "voice")

def screen_recorder(a):
    return _recording_check(a, "screen")

def auto_subtitle(a):
    segments = a.get("segments")
    if not isinstance(segments, list) or not segments or len(segments) > 2000:
        raise ValueError("segments required: [{start, end, text}] from the "
                         "browser speech recogniser (Toolbox button); "
                         "no speech model runs on the server")
    def fmt(t, sep):
        t = max(0.0, t)
        return "%02d:%02d:%02d%s%03d" % (int(t)//3600, int(t)//60 % 60,
                                         int(t) % 60, sep,
                                         round((t % 1) * 1000) % 1000)
    cues = []
    for seg in segments:
        if not isinstance(seg, dict):
            raise ValueError("each segment must be an object")
        start, end = _num(seg, "start"), _num(seg, "end")
        text = str(seg.get("text", "")).strip()
        if end <= start or not text:
            raise ValueError("segment needs end > start and text")
        cues.append((start, end, text[:500]))
    cues.sort()
    srt = "\n\n".join("%d\n%s --> %s\n%s" % (i+1, fmt(s, ","), fmt(e, ","), t)
                      for i, (s, e, t) in enumerate(cues))
    vtt = "WEBVTT\n\n" + "\n\n".join(
        "%s --> %s\n%s" % (fmt(s, "."), fmt(e, "."), t) for s, e, t in cues)
    return {"srt": srt, "vtt": vtt, "cues": len(cues),
            "note": "transcription by the browser's speech recogniser; "
                    "timed SRT/VTT built here"}

# ---------------- PDF ----------------
class _Pdf:
    """Minimal PDF reader/writer: classic xref + xref streams +
    object streams in, classic xref out. Objects keep their raw body
    bytes unless an operation rewrites them."""
    def __init__(self, raw):
        if not raw.startswith(b"%PDF-"):
            raise ValueError("not a PDF")
        self.raw = raw
        self.version = raw[5:8].decode("latin1")
        self.objects = {}   # num -> [gen, dict_bytes|body, stream|None]
        self.trailer = b""
        self._read_xrefs()
        self._expand_object_streams()
        m = re.search(rb"/Root\s+(\d+)\s+\d+\s+R", self.trailer)
        if not m:
            raise ValueError("PDF has no document catalog (/Root)")
        self.root = int(m.group(1))
        self.encrypted = b"/Encrypt" in self.trailer

    def _read_xrefs(self):
        m = re.search(rb"startxref\s+(\d+)\s+%%EOF", self.raw[-2048:])
        if not m:
            raise ValueError("PDF missing startxref")
        offset, seen = int(m.group(1)), set()
        while offset is not None and offset not in seen:
            seen.add(offset)
            offset = self._read_xref_at(offset)

    def _read_xref_at(self, offset):
        raw = self.raw
        if raw[offset:offset+4] == b"xref":
            pos = offset + 4
            while True:
                m = re.match(rb"\s*(\d+)\s+(\d+)\s*\n", raw[pos:pos+64])
                if raw[pos:pos+7].strip().startswith(b"trailer") or not m:
                    break
                first, count = int(m.group(1)), int(m.group(2))
                pos += m.end()
                for i in range(count):
                    line = raw[pos:pos+20]
                    pos += len(line.split(b"\n")[0]) + 1
                    em = re.match(rb"(\d{10})\s+(\d{5})\s+([nf])", line)
                    if em and em.group(3) == b"n":
                        num = first + i
                        if num not in self.objects:
                            self._read_object(num, int(em.group(1)),
                                              int(em.group(2)))
                if raw[pos:pos+16].strip().startswith(b"trailer"):
                    break
            tm = re.search(rb"trailer\s*(<<.*?>>)", raw[pos:pos+4096], re.S)
            if tm and not self.trailer:
                self.trailer = tm.group(1)
            prev = re.search(rb"/Prev\s+(\d+)", self.trailer)
            return int(prev.group(1)) if prev else None
        # xref stream object
        m = re.match(rb"(\d+)\s+(\d+)\s+obj\b", raw[offset:offset+64])
        if not m:
            raise ValueError("bad PDF xref offset")
        num = int(m.group(1))
        self._read_object(num, offset, int(m.group(2)))
        gen, body, stream = self.objects[num]
        if b"/Type/XRef" not in body.replace(b" ", b"") and \
                b"/XRef" not in body:
            raise ValueError("PDF xref stream not recognised")
        if not self.trailer:
            self.trailer = body
        w = [int(x) for x in re.search(rb"/W\s*\[([\d\s]+)\]", body)
             .group(1).split()]
        size = int(re.search(rb"/Size\s+(\d+)", body).group(1))
        index_m = re.search(rb"/Index\s*\[([\d\s]+)\]", body)
        index = [int(x) for x in index_m.group(1).split()] if index_m \
            else [0, size]
        data = _pdf_stream_decode(body, stream)
        entry_len = sum(w)
        pos = 0
        for i in range(0, len(index), 2):
            first, count = index[i], index[i+1]
            for j in range(count):
                entry = data[pos:pos+entry_len]
                pos += entry_len
                if len(entry) < entry_len:
                    break
                fields = []
                p = 0
                for width in w:
                    fields.append(int.from_bytes(entry[p:p+width], "big")
                                  if width else 0)
                    p += width
                typ = fields[0] if w[0] else 1
                if typ == 1 and (first + j) not in self.objects:
                    self._read_object(first + j, fields[1], fields[2])
                elif typ == 2:
                    self.objects.setdefault(first + j,
                                            [0, b"", ("objstm", fields[1],
                                                      fields[2])])
        prev = re.search(rb"/Prev\s+(\d+)", body)
        return int(prev.group(1)) if prev else None

    def _read_object(self, num, offset, gen):
        raw = self.raw
        m = re.match(rb"%d\s+\d+\s+obj\b" % num, raw[offset:offset+64])
        if not m:
            # Offset may point slightly off in repaired files: search near.
            found = raw.find(b"%d " % num, max(0, offset - 16), offset + 64)
            if found < 0:
                return
            offset = found
            m = re.match(rb"%d\s+\d+\s+obj\b" % num, raw[offset:offset+64])
            if not m:
                return
        start = offset + m.end()
        end = raw.find(b"endobj", start)
        if end < 0:
            return
        body = raw[start:end].strip()
        stream = None
        sm = re.search(rb"\bstream\r?\n", body)
        if sm:
            send = body.rfind(b"endstream")
            stream = body[sm.end():send]
            if stream.endswith(b"\r\n"):
                stream = stream[:-2]
            elif stream.endswith(b"\n"):
                stream = stream[:-1]
            body = body[:sm.start()].strip()
        self.objects[num] = [gen, body, stream]

    def _expand_object_streams(self):
        pending = {n: v for n, v in self.objects.items()
                   if isinstance(v[2], tuple)}
        for num, (_gen, _body, marker) in list(pending.items()):
            _tag, stm_num, index = marker
            host = self.objects.get(stm_num)
            if host is None or isinstance(host[2], tuple):
                continue
            data = _pdf_stream_decode(host[1], host[2])
            first = int(re.search(rb"/First\s+(\d+)", host[1]).group(1))
            header = data[:first].split()
            pairs = [(int(header[i]), int(header[i+1]))
                     for i in range(0, len(header) - 1, 2)]
            if index >= len(pairs):
                continue
            off = first + pairs[index][1]
            nxt = first + pairs[index+1][1] if index + 1 < len(pairs) \
                else len(data)
            self.objects[num] = [0, data[off:nxt].strip(), None]

    def pages(self):
        """[(obj_num, inherited_dict)] in document order."""
        root_body = self.objects[self.root][1]
        m = re.search(rb"/Pages\s+(\d+)\s+\d+\s+R", root_body)
        if not m:
            raise ValueError("PDF catalog has no /Pages")
        out = []
        def walk(num, inherited, depth):
            if depth > 32 or num not in self.objects:
                raise ValueError("bad PDF page tree")
            body = self.objects[num][1]
            merged = dict(inherited)
            for key in (b"MediaBox", b"CropBox", b"Rotate", b"Resources"):
                val = _pdf_dict_value(body, key)
                if val is not None:
                    merged[key] = val
            if re.search(rb"/Type\s*/Page(?![a-zA-Z])", body) or \
                    b"/Kids" not in body:
                out.append((num, merged))
                return
            kids = re.search(rb"/Kids\s*\[(.*?)\]", body, re.S)
            if not kids:
                raise ValueError("PDF page tree node without /Kids")
            for ref in re.findall(rb"(\d+)\s+\d+\s+R", kids.group(1)):
                walk(int(ref), merged, depth + 1)
            if len(out) > 2000:
                raise ValueError("too many PDF pages")
        walk(int(m.group(1)), {}, 0)
        if not out:
            raise ValueError("PDF has no pages")
        return out

    def write(self, drop=()):
        nums = sorted(n for n in self.objects if n not in drop)
        out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        offsets = {}
        for num in nums:
            gen, body, stream = self.objects[num]
            if isinstance(stream, tuple):
                continue
            offsets[num] = len(out)
            out += b"%d %d obj\n" % (num, gen)
            out += body
            if stream is not None:
                out += b"\nstream\n" + stream + b"\nendstream"
            out += b"\nendobj\n"
        xref_pos = len(out)
        size = (max(nums) + 1) if nums else 1
        out += b"xref\n0 %d\n" % size
        out += b"0000000000 65535 f \n"
        for num in range(1, size):
            if num in offsets:
                out += b"%010d %05d n \n" % (offsets[num],
                                             self.objects[num][0])
            else:
                out += b"0000000000 65535 f \n"
        out += (b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n"
                b"%%%%EOF\n" % (size, self.root, xref_pos))
        return bytes(out)

    def new_object(self, body, stream=None):
        num = max(self.objects, default=0) + 1
        self.objects[num] = [0, body, stream]
        return num

def _pdf_stream_decode(body, stream):
    if stream is None:
        raise ValueError("PDF object has no stream")
    if b"/FlateDecode" in body or b"/Fl" in body:
        try:
            return zlib.decompress(stream)
        except zlib.error as e:
            raise ValueError("bad PDF Flate stream: %s" % e)
    if b"/Filter" in body:
        raise ValueError("unsupported PDF stream filter")
    return stream

def _pdf_dict_value(body, key):
    """Raw value bytes for /Key in a dict body (ref, array, dict, name,
    number). Good enough for the keys these tools touch."""
    m = re.search(rb"/" + key + rb"(?![A-Za-z0-9])\s*", body)
    if not m:
        return None
    rest = body[m.end():]
    if rest.startswith(b"<<"):
        depth, i = 0, 0
        while i < len(rest) - 1:
            if rest[i:i+2] == b"<<":
                depth += 1; i += 2
            elif rest[i:i+2] == b">>":
                depth -= 1; i += 2
                if depth == 0:
                    return rest[:i]
            else:
                i += 1
        return rest
    if rest.startswith(b"["):
        depth, i = 0, 0
        while i < len(rest):
            if rest[i:i+1] == b"[":
                depth += 1
            elif rest[i:i+1] == b"]":
                depth -= 1
                if depth == 0:
                    return rest[:i+1]
            i += 1
        return rest
    m2 = re.match(rb"(\d+\s+\d+\s+R|/[A-Za-z0-9]+|-?[\d.]+|true|false)",
                  rest)
    return m2.group(1) if m2 else None

def _pdf_dict_set(body, key, value):
    """Set /Key value (bytes) in dict body; body must contain << >>."""
    existing = _pdf_dict_value(body, key)
    if existing is not None:
        m = re.search(rb"/" + key + rb"(?![A-Za-z0-9])\s*", body)
        return body[:m.end()] + value + body[m.end() + len(existing):]
    idx = body.rfind(b">>")
    if idx < 0:
        raise ValueError("PDF object is not a dictionary")
    return body[:idx] + b" /" + key + b" " + value + b" " + body[idx:]

def _pdf_dict_remove(body, key):
    existing = _pdf_dict_value(body, key)
    if existing is None:
        return body
    m = re.search(rb"/" + key + rb"(?![A-Za-z0-9])\s*", body)
    return body[:m.start()] + body[m.end() + len(existing):]

def _pdf_load(a):
    pdf = _Pdf(_b64(a))
    if pdf.encrypted:
        raise ValueError("encrypted PDF: unlock it first (no password "
                         "handling here)")
    return pdf

def _pdf_box(value, default=(0, 0, 612, 792)):
    if value:
        nums = [float(x) for x in re.findall(rb"-?[\d.]+", value)]
        if len(nums) == 4:
            return nums
    return list(default)

def pdf_preflight(a):
    raw = _b64(a)
    pdf = _Pdf(raw)
    issues = []
    if pdf.encrypted:
        issues.append("encrypted (password/permissions set)")
    pages_info = []
    try:
        pages = pdf.pages()
    except ValueError as e:
        pages = []
        issues.append(str(e))
    for num, inh in pages:
        box = _pdf_box(inh.get(b"MediaBox"))
        rot = inh.get(b"Rotate")
        pages_info.append({"page": len(pages_info) + 1,
                           "width_pt": round(box[2] - box[0], 1),
                           "height_pt": round(box[3] - box[1], 1),
                           "rotate": int(rot) if rot else 0})
    fonts = sorted({m.decode("latin1") for _g, body, _s
                    in pdf.objects.values() if isinstance(body, bytes)
                    for m in re.findall(rb"/BaseFont\s*/([A-Za-z0-9+\-]+)",
                                        body)})
    images = sum(1 for _g, body, _s in pdf.objects.values()
                 if isinstance(body, bytes) and
                 re.search(rb"/Subtype\s*/Image", body))
    if not fonts and pages:
        issues.append("no embedded font objects found (text may be outlines/images)")
    if b"/Metadata" in pdf.objects.get(pdf.root, [0, b""])[1]:
        issues.append("XMP metadata present")
    return {"version": pdf.version, "bytes": len(raw),
            "pages": len(pages_info), "page_sizes": pages_info[:50],
            "fonts": fonts, "images": images,
            "objects": len(pdf.objects), "encrypted": pdf.encrypted,
            "issues": issues,
            "note": "structural preflight; not a PDF/X validator"}

def pdf_organiser(a):
    pdf = _pdf_load(a)
    pages = pdf.pages()
    order = a.get("order")
    if not isinstance(order, list) or not order or len(order) > 2000:
        raise ValueError("order must be a list of 1-based page numbers, "
                         "e.g. [3,1,2] (repeats duplicate a page)")
    chosen = []
    for item in order:
        n = int(item)
        if not 1 <= n <= len(pages):
            raise ValueError("page %d out of range (1..%d)" % (n, len(pages)))
        chosen.append(n - 1)
    root_body = pdf.objects[pdf.root][1]
    pages_ref = int(re.search(rb"/Pages\s+(\d+)\s+\d+\s+R",
                              root_body).group(1))
    kids = []
    used = set()
    for idx in chosen:
        num, inh = pages[idx]
        if num in used:  # duplicate: clone the page object
            gen, body, stream = pdf.objects[num]
            num = pdf.new_object(body, stream)
        used.add(num)
        body = pdf.objects[num][1]
        for key in (b"MediaBox", b"Resources", b"Rotate", b"CropBox"):
            if _pdf_dict_value(body, key) is None and key in inh:
                body = _pdf_dict_set(body, key, inh[key])
        body = _pdf_dict_set(body, b"Parent", b"%d 0 R" % pages_ref)
        pdf.objects[num][1] = body
        kids.append(b"%d 0 R" % num)
    pages_body = pdf.objects[pages_ref][1]
    pages_body = _pdf_dict_set(pages_body, b"Kids",
                               b"[" + b" ".join(kids) + b"]")
    pages_body = _pdf_dict_set(pages_body, b"Count",
                               str(len(kids)).encode())
    pdf.objects[pages_ref][1] = pages_body
    return _out(pdf.write(), "pdf", pages=len(kids),
                order=[c + 1 for c in chosen])

def pdf_rotate_crop(a):
    pdf = _pdf_load(a)
    pages = pdf.pages()
    rotate = a.get("rotate")
    crop = a.get("cropbox")
    if rotate is None and crop is None:
        raise ValueError("pass rotate (0/90/180/270, added to current) "
                         "and/or cropbox [x0,y0,x1,y1] in points")
    if rotate is not None and int(rotate) % 90:
        raise ValueError("rotate must be a multiple of 90")
    sel = a.get("pages")
    targets = range(len(pages)) if not sel else [int(p) - 1 for p in sel]
    changed = 0
    for idx in targets:
        if not 0 <= idx < len(pages):
            raise ValueError("page out of range")
        num, inh = pages[idx]
        body = pdf.objects[num][1]
        if _pdf_dict_value(body, b"MediaBox") is None and b"MediaBox" in inh:
            body = _pdf_dict_set(body, b"MediaBox", inh[b"MediaBox"])
        if rotate is not None:
            cur = _pdf_dict_value(body, b"Rotate") or inh.get(b"Rotate") or b"0"
            body = _pdf_dict_set(body, b"Rotate",
                                 str((int(cur) + int(rotate)) % 360).encode())
        if crop is not None:
            if not isinstance(crop, list) or len(crop) != 4:
                raise ValueError("cropbox must be [x0,y0,x1,y1]")
            vals = [float(v) for v in crop]
            if vals[2] <= vals[0] or vals[3] <= vals[1]:
                raise ValueError("cropbox must have positive size")
            body = _pdf_dict_set(body, b"CropBox",
                                 ("[%g %g %g %g]" % tuple(vals)).encode())
        pdf.objects[num][1] = body
        changed += 1
    return _out(pdf.write(), "pdf", pages_changed=changed,
                pages=len(pages))

def pdf_page_numbers(a):
    pdf = _pdf_load(a)
    pages = pdf.pages()
    template = str(a.get("format", "{page}"))[:40]
    size = max(6, min(48, _num(a, "size", 11)))
    font = pdf.new_object(b"<< /Type /Font /Subtype /Type1 "
                          b"/BaseFont /Helvetica >>")
    for i, (num, inh) in enumerate(pages):
        body = pdf.objects[num][1]
        box = _pdf_box(_pdf_dict_value(body, b"CropBox") or
                       inh.get(b"CropBox") or inh.get(b"MediaBox"))
        label = template.replace("{page}", str(i + 1)) \
                        .replace("{pages}", str(len(pages)))
        esc = label.replace("\\", "\\\\").replace("(", "\\(") \
                   .replace(")", "\\)")
        text_w = len(label) * size * 0.55
        x = (box[0] + box[2]) / 2 - text_w / 2
        y = box[1] + 28
        content = ("BT /KRPN %g Tf 0 g %.1f %.1f Td (%s) Tj ET"
                   % (size, x, y, esc)).encode("latin1", "replace")
        cnum = pdf.new_object(
            b"<< /Length %d >>" % len(content), content)
        # Resources: inline a copy with our font added.
        res = _pdf_dict_value(body, b"Resources") or inh.get(b"Resources")
        if res and re.fullmatch(rb"\d+\s+\d+\s+R", res.strip()):
            res_body = pdf.objects[int(res.split()[0])][1]
        elif res and res.strip().startswith(b"<<"):
            res_body = res
        else:
            res_body = b"<< >>"
        fonts = _pdf_dict_value(res_body, b"Font")
        if fonts and fonts.strip().startswith(b"<<"):
            fonts = _pdf_dict_set(fonts, b"KRPN", b"%d 0 R" % font)
        elif fonts and re.fullmatch(rb"\d+\s+\d+\s+R", fonts.strip()):
            fbody = pdf.objects[int(fonts.split()[0])][1]
            fonts = _pdf_dict_set(fbody, b"KRPN", b"%d 0 R" % font)
        else:
            fonts = b"<< /KRPN %d 0 R >>" % font
        res_body = _pdf_dict_set(res_body, b"Font", fonts)
        body = _pdf_dict_set(body, b"Resources", res_body)
        contents = _pdf_dict_value(body, b"Contents")
        if contents is None:
            body = _pdf_dict_set(body, b"Contents", b"%d 0 R" % cnum)
        elif contents.strip().startswith(b"["):
            body = _pdf_dict_set(body, b"Contents",
                                 contents.rstrip()[:-1] +
                                 b" %d 0 R]" % cnum)
        else:
            body = _pdf_dict_set(body, b"Contents",
                                 b"[" + contents + b" %d 0 R]" % cnum)
        pdf.objects[num][1] = body
    return _out(pdf.write(), "pdf", pages=len(pages), format=template)

def pdf_compressor(a):
    raw = _b64(a)
    pdf = _pdf_load(a)
    # Reachability from catalog so orphaned objects can be dropped.
    reachable, stack = set(), [pdf.root]
    while stack:
        num = stack.pop()
        if num in reachable or num not in pdf.objects:
            continue
        reachable.add(num)
        body = pdf.objects[num][1]
        if isinstance(body, bytes):
            for ref in re.findall(rb"(\d+)\s+\d+\s+R", body):
                stack.append(int(ref))
    dropped = [n for n in pdf.objects if n not in reachable]
    recompressed = 0
    for num in reachable:
        gen, body, stream = pdf.objects[num]
        if stream is None or isinstance(stream, tuple):
            continue
        if b"/Filter" in body and b"/FlateDecode" not in body:
            continue
        try:
            plain = _pdf_stream_decode(body, stream)
        except ValueError:
            continue
        packed = zlib.compress(plain, 9)
        if len(packed) < len(stream):
            body = _pdf_dict_set(body, b"Filter", b"/FlateDecode")
            body = _pdf_dict_set(body, b"Length", str(len(packed)).encode())
            pdf.objects[num] = [gen, body, packed]
            recompressed += 1
    # Strip XMP metadata reference from catalog.
    root_body = pdf.objects[pdf.root][1]
    if _pdf_dict_value(root_body, b"Metadata") is not None:
        pdf.objects[pdf.root][1] = _pdf_dict_remove(root_body, b"Metadata")
    data = pdf.write(drop=set(dropped))
    return _out(data, "pdf", bytes_before=len(raw),
                saved_percent=round(100 * (1 - len(data) / len(raw)), 1),
                streams_recompressed=recompressed,
                orphaned_objects_dropped=len(dropped),
                note="Flate recompression + orphan/metadata removal; "
                     "images are not re-encoded")

def images_to_pdf(a):
    items = a.get("images")
    if not isinstance(items, list) or not items or len(items) > 50:
        raise ValueError("images must be a list of 1..50 base64 images "
                         "(JPEG/PNG/BMP/PPM/GIF)")
    fit = str(a.get("page", "image")).lower()  # image | a4 | letter
    page_sizes = {"a4": (595, 842), "letter": (612, 792)}
    objects = []  # (body, stream)
    def add(body, stream=None):
        objects.append((body, stream))
        return len(objects)  # 1-based object number (catalog added last fix)
    page_nums = []
    for item in items:
        raw = _b64({"input": item})
        if raw[:2] == b"\xff\xd8":
            w, h, comps = _jpeg_dims(raw)
            space = {1: b"/DeviceGray", 3: b"/DeviceRGB",
                     4: b"/DeviceCMYK"}.get(comps)
            if space is None:
                raise ValueError("unsupported JPEG component count")
            img = add(b"<< /Type /XObject /Subtype /Image /Width %d "
                      b"/Height %d /ColorSpace %s /BitsPerComponent 8 "
                      b"/Filter /DCTDecode /Length %d >>"
                      % (w, h, space, len(raw)), raw)
        else:
            w, h, px, _fmt = _decode_image(raw)
            rgb = bytearray()
            alpha = bytearray()
            has_alpha = False
            for i in range(w * h):
                rgb += px[i*4:i*4+3]
                alpha.append(px[i*4+3])
                if px[i*4+3] < 255:
                    has_alpha = True
            packed = zlib.compress(bytes(rgb), 9)
            body = (b"<< /Type /XObject /Subtype /Image /Width %d "
                    b"/Height %d /ColorSpace /DeviceRGB "
                    b"/BitsPerComponent 8 /Filter /FlateDecode "
                    b"/Length %d" % (w, h, len(packed)))
            if has_alpha:
                apacked = zlib.compress(bytes(alpha), 9)
                smask = add(b"<< /Type /XObject /Subtype /Image /Width %d "
                            b"/Height %d /ColorSpace /DeviceGray "
                            b"/BitsPerComponent 8 /Filter /FlateDecode "
                            b"/Length %d >>" % (w, h, len(apacked)), apacked)
                body += b" /SMask %d 0 R" % smask
            img = add(body + b" >>", packed)
        if fit in page_sizes:
            pw, ph = page_sizes[fit]
            scale = min(pw / w, ph / h)
            dw, dh = w * scale, h * scale
            x, y = (pw - dw) / 2, (ph - dh) / 2
        else:
            pw, ph, dw, dh, x, y = w, h, w, h, 0, 0
        content = ("q %g 0 0 %g %g %g cm /Im0 Do Q"
                   % (dw, dh, x, y)).encode()
        cnum = add(b"<< /Length %d >>" % len(content), content)
        page = add(b"<< /Type /Page /Parent PAGESREF /MediaBox [0 0 %g %g] "
                   b"/Resources << /XObject << /Im0 %d 0 R >> >> "
                   b"/Contents %d 0 R >>" % (pw, ph, img, cnum))
        page_nums.append(page)
    pages_num = add(b"<< /Type /Pages /Kids [%s] /Count %d >>"
                    % (b" ".join(b"%d 0 R" % p for p in page_nums),
                       len(page_nums)))
    catalog = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_num)
    # Fix page parent placeholders now that Pages number is known.
    objects = [(body.replace(b"PAGESREF", b"%d 0 R" % pages_num), stream)
               for body, stream in objects]
    pdf = _Pdf.__new__(_Pdf)
    pdf.objects = {i + 1: [0, body, stream]
                   for i, (body, stream) in enumerate(objects)}
    pdf.root = catalog
    data = pdf.write()
    return _out(data, "pdf", pages=len(page_nums), page=fit)

def _page_form_xobjects(pdf, pages):
    """Each source page as a Form XObject number (content+resources)."""
    forms = []
    for num, inh in pages:
        body = pdf.objects[num][1]
        box = _pdf_box(_pdf_dict_value(body, b"CropBox") or
                       inh.get(b"CropBox") or inh.get(b"MediaBox"))
        res = _pdf_dict_value(body, b"Resources") or inh.get(b"Resources") \
            or b"<< >>"
        contents = _pdf_dict_value(body, b"Contents")
        data = b""
        if contents:
            refs = re.findall(rb"(\d+)\s+\d+\s+R", contents)
            parts = []
            for ref in refs:
                cbody, cstream = pdf.objects[int(ref)][1], \
                    pdf.objects[int(ref)][2]
                parts.append(_pdf_stream_decode(cbody, cstream))
            data = b"\n".join(parts)
        packed = zlib.compress(data, 9)
        form = pdf.new_object(
            b"<< /Type /XObject /Subtype /Form /BBox [%g %g %g %g] "
            b"/Resources %s /Filter /FlateDecode /Length %d >>"
            % (box[0], box[1], box[2], box[3], res, len(packed)), packed)
        rot = _pdf_dict_value(body, b"Rotate") or inh.get(b"Rotate") or b"0"
        forms.append((form, box, int(rot) % 360))
    return forms

def _impose(pdf, sheets, sheet_w, sheet_h):
    """sheets: list of placements [(form, box, rot, x, y, w, h, flip)].
    Builds a new Pages tree; returns page count."""
    root_body = pdf.objects[pdf.root][1]
    pages_ref = int(re.search(rb"/Pages\s+(\d+)\s+\d+\s+R",
                              root_body).group(1))
    kids = []
    for placements in sheets:
        xobjs, ops = [], []
        for i, (form, box, rot, x, y, w, h, flip) in enumerate(placements):
            if form is None:
                continue
            name = "Fm%d" % i
            xobjs.append(b"/%s %d 0 R" % (name.encode(), form))
            bw, bh = box[2] - box[0], box[3] - box[1]
            if rot in (90, 270):
                bw, bh = bh, bw
            scale = min(w / bw, h / bh)
            # Matrix: translate to cell, optional 180 flip, scale,
            # then account for source rotation/box origin (common cases).
            if flip:
                m = (-scale, 0, 0, -scale, x + w, y + h)
            else:
                m = (scale, 0, 0, scale, x, y)
            ops.append(("q %g %g %g %g %g %g cm /%s Do Q"
                        % (m + (name,))).encode())
        content = b"\n".join(ops)
        cnum = pdf.new_object(b"<< /Length %d >>" % len(content), content)
        page = pdf.new_object(
            b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %g %g] "
            b"/Resources << /XObject << %s >> >> /Contents %d 0 R >>"
            % (pages_ref, sheet_w, sheet_h, b" ".join(xobjs), cnum))
        kids.append(page)
    pages_body = pdf.objects[pages_ref][1]
    pages_body = _pdf_dict_set(pages_body, b"Kids",
                               b"[" + b" ".join(b"%d 0 R" % k
                                                 for k in kids) + b"]")
    pages_body = _pdf_dict_set(pages_body, b"Count",
                               str(len(kids)).encode())
    pdf.objects[pages_ref][1] = pages_body
    return len(kids)

def print_imposer(a):
    pdf = _pdf_load(a)
    pages = pdf.pages()
    forms = _page_form_xobjects(pdf, pages)
    padded = list(forms)
    while len(padded) % 4:
        padded.append((None, [0, 0, 612, 792], 0))
    n = len(padded)
    order = []
    for i in range(n // 4):
        order += [n - 1 - 2*i, 2*i, 2*i + 1, n - 2 - 2*i]
    # Each sheet side holds two booklet pages.
    sheet_w, sheet_h = 842, 595  # A4 landscape
    sheets = []
    for i in range(0, n, 2):
        left, right = padded[order[i]], padded[order[i+1]]
        sheets.append([
            (left[0], left[1], left[2], 0, 0, sheet_w/2, sheet_h, False),
            (right[0], right[1], right[2], sheet_w/2, 0, sheet_w/2,
             sheet_h, False)])
    count = _impose(pdf, sheets, sheet_w, sheet_h)
    return _out(pdf.write(), "pdf", source_pages=len(pages),
                padded_to=n, sheet_sides=count,
                order=[o + 1 if o < len(pages) else None for o in order],
                note="saddle-stitch booklet imposition, 2-up A4 landscape; "
                     "print double-sided flip on short edge, fold, staple")

def zine_imposer(a):
    if not a.get("input"):
        # Layout plan for a page count (no PDF supplied).
        count = int(_num(a, "pages", 8))
        if count < 1 or count > 64:
            raise ValueError("pages 1..64")
        sheets = math.ceil(count / 8)
        return {"sheets": sheets, "pages": count,
                "layout_per_sheet": {"top_row_rotated_180": [5, 4, 3, 2],
                                     "bottom_row": [6, 7, 8, 1]},
                "note": "supply a PDF as input to get the imposed sheet; "
                        "this is the layout plan only"}
    pdf = _pdf_load(a)
    pages = pdf.pages()
    forms = _page_form_xobjects(pdf, pages)
    sheet_w, sheet_h = 842, 595
    cw, ch = sheet_w / 4, sheet_h / 2
    sheets = []
    for base in range(0, max(8, ((len(forms) + 7) // 8) * 8), 8):
        chunk = forms[base:base+8]
        while len(chunk) < 8:
            chunk.append((None, [0, 0, 612, 792], 0))
        # Mini-zine: top row upside down 5,4,3,2; bottom 6,7,8,1.
        layout = [(4, 0, 1, True), (3, 1, 1, True), (2, 2, 1, True),
                  (1, 3, 1, True), (5, 0, 0, False), (6, 1, 0, False),
                  (7, 2, 0, False), (0, 3, 0, False)]
        placements = []
        for page_i, col, row, flip in layout:
            form, box, rot = chunk[page_i]
            placements.append((form, box, rot, col * cw, row * ch,
                               cw, ch, flip))
        sheets.append(placements)
    count = _impose(pdf, sheets, sheet_w, sheet_h)
    return _out(pdf.write(), "pdf", source_pages=len(pages),
                sheets=count,
                note="8-page mini-zine per A4 landscape sheet; fold/cut "
                     "the centre slit")
