"""Local-first toolbox: original pure-stdlib tools, honest catalogue.

Inspired by the delphitools study (ideas only, no code copied).
Every one of the 92 catalogued tools is listed with a truthful status:
``functioning`` tools actually run here; the rest are labelled
``manual`` (planner/reference only, does not do the job) or
``not_built`` with the reason, never dressed up as features.
No network, no uploads: inputs are bounded and processed in-process.
"""
import ast, base64, binascii, colorsys, difflib, hashlib, html, json
import math, operator, re, secrets, string, struct, unicodedata, uuid
import wave, io
from datetime import datetime, timedelta, timezone
from .toolbox_engines import (  # the 36 media/PDF/QR tools, real engines
    audio_atlas, audio_extractor, audio_normaliser, audio_trimmer,
    auto_subtitle, artwork_enhancer, background_remover, frame_extractor,
    graph_calculator, image_clipper, image_compressor, image_converter,
    image_de_skewer, image_splitter, image_stitcher, image_tracer,
    images_to_pdf, palette_extractor, pdf_compressor, pdf_organiser,
    pdf_page_numbers, pdf_preflight, pdf_rotate_crop, pixel_picker,
    print_imposer, qr_generator, screen_recorder, seamless_scroll_generator,
    substrata, video_atlas, video_muter, video_to_gif, video_trimmer,
    voice_recorder, watermarker, zine_imposer)

MAX_TEXT = 200_000
MAX_BYTES = 2_000_000

# (name, category) — the full 92-tool census from the study.
_CENSUS = [
 ("Audio Atlas","Audio & Video"),("Audio Extractor","Audio & Video"),
 ("Audio Normaliser","Audio & Video"),("Audio Trimmer","Audio & Video"),
 ("Auto Subtitle","Audio & Video"),("Frame Extractor","Audio & Video"),
 ("Screen Recorder","Audio & Video"),("Subtitle Converter","Audio & Video"),
 ("Subtitle Studio","Audio & Video"),("Timecode Calculator","Audio & Video"),
 ("Video Atlas","Audio & Video"),("Video Muter","Audio & Video"),
 ("Video to GIF","Audio & Video"),("Video Trimmer","Audio & Video"),
 ("Voice Recorder","Audio & Video"),("Waveform Generator","Audio & Video"),
 ("Algebra Calculator","Calculators"),("Base Converter","Calculators"),
 ("Encoding Tools","Calculators"),("Graph Calculator","Calculators"),
 ("Scientific Calculator","Calculators"),("Time Calculator","Calculators"),
 ("Unit Converter","Calculators"),
 ("Colour Atlas","Colour"),("Colour Blindness Simulator","Colour"),
 ("Colour Converter","Colour"),("Contrast Checker","Colour"),
 ("Gradient Generator","Colour"),("Harmony Generator","Colour"),
 ("Palette Collection","Colour"),("Palette Extractor","Colour"),
 ("Palette Generator","Colour"),("Pixel Picker","Colour"),
 ("Tailwind Shade Generator","Colour"),
 ("Cron Builder","Dev Tools"),("HTTP Status","Dev Tools"),
 ("JSON Formatter","Dev Tools"),("JWT Decoder","Dev Tools"),
 ("Meta Tag Generator","Dev Tools"),("Regex Tester","Dev Tools"),
 ("Request Builder","Dev Tools"),("Tailwind Cheat Sheet","Dev Tools"),
 ("UUID Generator","Dev Tools"),
 ("Artwork Enhancer","Images & Assets"),("Background Remover","Images & Assets"),
 ("Base64 Image Encoder","Images & Assets"),("Favicon Generator","Images & Assets"),
 ("Image Clipper","Images & Assets"),("Image Compressor","Images & Assets"),
 ("Image Converter","Images & Assets"),("Image De-skewer","Images & Assets"),
 ("Image Splitter","Images & Assets"),("Image Stitcher","Images & Assets"),
 ("Image Tracer","Images & Assets"),("Metadata Stripper","Images & Assets"),
 ("Paste Image","Images & Assets"),("Placeholder Generator","Images & Assets"),
 ("Substrata","Images & Assets"),("SVG Optimiser","Images & Assets"),
 ("Barcode Generator","Other Tools"),("Cipher Decoder","Other Tools"),
 ("Password Generator","Other Tools"),("QR Generator","Other Tools"),
 ("Text Scratchpad","Other Tools"),
 ("Images to PDF","PDF"),("PDF Compressor","PDF"),("PDF Organiser","PDF"),
 ("PDF Page Numbers","PDF"),("PDF Preflight","PDF"),("PDF Rotate & Crop","PDF"),
 ("Print Imposer","Print & Production"),("Zine Imposer","Print & Production"),
 ("Matte Generator","Social Media"),("Seamless Scroll Generator","Social Media"),
 ("Social Media Cropper","Social Media"),("Watermarker","Social Media"),
 ("Braille Converter","Turbo-nerd"),("IPA Transcription","Turbo-nerd"),
 ("Morse Code","Turbo-nerd"),("NATO Phonetic","Turbo-nerd"),
 ("Shavian Transliterator","Turbo-nerd"),
 ("Document Converter","Typography & Text"),("Font File Explorer","Typography & Text"),
 ("Glyph Browser","Typography & Text"),("Large Type","Typography & Text"),
 ("Line Height Calculator","Typography & Text"),("Paper Sizes","Typography & Text"),
 ("PX to REM","Typography & Text"),("Text Diff","Typography & Text"),
 ("Text Editor","Typography & Text"),("Typography Calculator","Typography & Text"),
 ("Word Counter","Typography & Text"),
]

def _slug(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")

def _text(args, key="input"):
    v = args.get(key, "")
    if not isinstance(v, str):
        raise ValueError(key + " must be text")
    if len(v) > MAX_TEXT:
        raise ValueError("input too large (max %d chars)" % MAX_TEXT)
    return v

def _num(args, key, default=None):
    v = args.get(key, default)
    try:
        return float(v)
    except (TypeError, ValueError):
        raise ValueError(key + " must be a number")

# ---------- colour ----------
def _rgb(s):
    s = str(s).strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{3}", s):
        s = "".join(c * 2 for c in s)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", s):
        raise ValueError("colour must be #rgb or #rrggbb")
    return tuple(int(s[i:i+2], 16) for i in (0, 2, 4))

def _hex(rgb):
    return "#" + "".join("%02x" % max(0, min(255, round(c))) for c in rgb)

def _lum(rgb):
    def f(c):
        c /= 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (f(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b

def colour_converter(a):
    r, g, b = _rgb(_text(a) or a.get("colour", ""))
    h, l, s = colorsys.rgb_to_hls(r/255, g/255, b/255)
    hh, ss, vv = colorsys.rgb_to_hsv(r/255, g/255, b/255)
    return {"hex": _hex((r, g, b)), "rgb": [r, g, b],
            "hsl": [round(h*360, 1), round(s*100, 1), round(l*100, 1)],
            "hsv": [round(hh*360, 1), round(ss*100, 1), round(vv*100, 1)],
            "css": "rgb(%d %d %d)" % (r, g, b)}

def contrast_checker(a):
    fg, bg = _rgb(a.get("fg", "")), _rgb(a.get("bg", ""))
    l1, l2 = sorted((_lum(fg), _lum(bg)), reverse=True)
    ratio = (l1 + 0.05) / (l2 + 0.05)
    return {"ratio": round(ratio, 2), "aa_normal": ratio >= 4.5,
            "aa_large": ratio >= 3.0, "aaa_normal": ratio >= 7.0,
            "aaa_large": ratio >= 4.5, "fg": _hex(fg), "bg": _hex(bg)}

def _hsl_hex(h, s, l):
    r, g, b = colorsys.hls_to_rgb((h % 360)/360, l, s)
    return _hex((r*255, g*255, b*255))

def palette_generator(a):
    r, g, b = _rgb(_text(a) or a.get("colour", "#336699"))
    h, l, s = colorsys.rgb_to_hls(r/255, g/255, b/255)
    base = h * 360
    return {"base": _hex((r, g, b)),
            "complementary": _hsl_hex(base+180, s, l),
            "analogous": [_hsl_hex(base-30, s, l), _hsl_hex(base+30, s, l)],
            "triadic": [_hsl_hex(base+120, s, l), _hsl_hex(base+240, s, l)],
            "shades": [_hsl_hex(base, s, x) for x in (0.15, 0.3, 0.45, 0.6, 0.75, 0.9)]}

def harmony_generator(a):
    return palette_generator(a)

def gradient_generator(a):
    c1, c2 = _rgb(a.get("from", "#000000")), _rgb(a.get("to", "#ffffff"))
    steps = max(2, min(32, int(_num(a, "steps", 5))))
    stops = [_hex(tuple(c1[i] + (c2[i]-c1[i]) * t/(steps-1) for i in range(3)))
             for t in range(steps)]
    return {"stops": stops,
            "css": "linear-gradient(90deg, %s)" % ", ".join(stops)}

_BLIND = {  # Machado-style simulation matrices (approx, labelled as such)
 "protanopia": (0.567,0.433,0, 0.558,0.442,0, 0,0.242,0.758),
 "deuteranopia": (0.625,0.375,0, 0.7,0.3,0, 0,0.3,0.7),
 "tritanopia": (0.95,0.05,0, 0,0.433,0.567, 0,0.475,0.525),
 "achromatopsia": (0.299,0.587,0.114,)*3}
def colour_blindness_simulator(a):
    rgb = _rgb(_text(a) or a.get("colour", ""))
    out = {}
    for name, m in _BLIND.items():
        out[name] = _hex(tuple(sum(m[i*3+j]*rgb[j] for j in range(3))
                               for i in range(3)))
    return {"original": _hex(rgb), "simulated": out,
            "note": "approximation matrix, not a medical model"}

def tailwind_shade_generator(a):
    r, g, b = _rgb(_text(a) or a.get("colour", ""))
    h, l, s = colorsys.rgb_to_hls(r/255, g/255, b/255)
    steps = {50:0.97,100:0.93,200:0.86,300:0.76,400:0.65,500:0.54,
             600:0.45,700:0.37,800:0.29,900:0.22,950:0.14}
    return {str(k): _hsl_hex(h*360, s, v) for k, v in steps.items()}

def colour_atlas(a):
    conv = colour_converter(a)
    conv["shades"] = tailwind_shade_generator(a)
    conv["on_white"] = contrast_checker({"fg": conv["hex"], "bg": "#ffffff"})
    conv["on_black"] = contrast_checker({"fg": conv["hex"], "bg": "#000000"})
    return conv

# ---------- calculators / dev ----------
_UNITS = {  # to base: metre, gram, second, litre, byte
 "mm":("m",0.001),"cm":("m",0.01),"m":("m",1),"km":("m",1000),
 "in":("m",0.0254),"ft":("m",0.3048),"yd":("m",0.9144),"mi":("m",1609.344),
 "g":("g",1),"kg":("g",1000),"oz":("g",28.349523125),"lb":("g",453.59237),
 "s":("s",1),"min":("s",60),"h":("s",3600),"day":("s",86400),
 "ml":("l",0.001),"l":("l",1),"gal_us":("l",3.785411784),
 "b":("byte",1),"kb":("byte",1000),"mb":("byte",1e6),"gb":("byte",1e9),
 "kib":("byte",1024),"mib":("byte",1024**2),"gib":("byte",1024**3)}
def unit_converter(a):
    v, src, dst = _num(a, "value"), str(a.get("from","")).lower(), str(a.get("to","")).lower()
    if src in ("c","f","k") and dst in ("c","f","k"):
        c = v if src=="c" else (v-32)*5/9 if src=="f" else v-273.15
        out = c if dst=="c" else c*9/5+32 if dst=="f" else c+273.15
        return {"value": v, "from": src, "to": dst, "result": round(out, 6)}
    if src not in _UNITS or dst not in _UNITS or _UNITS[src][0] != _UNITS[dst][0]:
        raise ValueError("incompatible or unknown units")
    return {"value": v, "from": src, "to": dst,
            "result": v * _UNITS[src][1] / _UNITS[dst][1]}

def base_converter(a):
    s, src = _text(a).strip(), int(_num(a, "from_base", 10))
    if not 2 <= src <= 36:
        raise ValueError("base must be 2..36")
    n = int(s, src)
    def fmt(b):
        if n == 0: return "0"
        digs, x = "0123456789abcdefghijklmnopqrstuvwxyz", abs(n)
        out = ""
        while x: out, x = digs[x % b] + out, x // b
        return ("-" if n < 0 else "") + out
    return {"decimal": n, "binary": fmt(2), "octal": fmt(8),
            "hex": fmt(16), "base36": fmt(36)}

def encoding_tools(a):
    s, mode = _text(a), str(a.get("mode", "b64encode"))
    raw = s.encode()
    if mode == "b64encode": return {"result": base64.b64encode(raw).decode()}
    if mode == "b64decode":
        return {"result": base64.b64decode(s, validate=True).decode()}
    if mode == "hexencode": return {"result": raw.hex()}
    if mode == "hexdecode": return {"result": bytes.fromhex(s).decode()}
    if mode == "urlencode":
        from urllib.parse import quote
        return {"result": quote(s, safe="")}
    if mode == "urldecode":
        from urllib.parse import unquote
        return {"result": unquote(s)}
    if mode == "hash":
        return {h: getattr(hashlib, h)(raw).hexdigest()
                for h in ("md5", "sha1", "sha256", "sha512")}
    raise ValueError("unknown mode")

_OPS = {ast.Add:operator.add, ast.Sub:operator.sub, ast.Mult:operator.mul,
        ast.Div:operator.truediv, ast.FloorDiv:operator.floordiv,
        ast.Mod:operator.mod, ast.Pow:operator.pow, ast.USub:operator.neg,
        ast.UAdd:operator.pos}
_FUNCS = {k: getattr(math, k) for k in
          ("sqrt","sin","cos","tan","log","log10","exp","floor","ceil")}
_FUNCS.update({"pi": math.pi, "e": math.e, "abs": abs})
def _eval(node, env=None):
    if isinstance(node, ast.Expression): return _eval(node.body, env)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.Name) and env and node.id in env:
        return env[node.id]
    if isinstance(node, ast.Name) and node.id in _FUNCS and isinstance(_FUNCS[node.id], float):
        return _FUNCS[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        l, r = _eval(node.left, env), _eval(node.right, env)
        if isinstance(node.op, ast.Pow) and abs(r) > 1000:
            raise ValueError("exponent too large")
        return _OPS[type(node.op)](l, r)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand, env))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id in _FUNCS and callable(_FUNCS[node.func.id]):
        return _FUNCS[node.func.id](*[_eval(x, env) for x in node.args])
    raise ValueError("unsupported expression")
def scientific_calculator(a):
    expr = _text(a)
    if len(expr) > 500: raise ValueError("expression too long")
    return {"expression": expr, "result": _eval(ast.parse(expr, mode="eval"))}
def algebra_calculator(a):
    # Solve ax + b = c, or evaluate an expression in x at a given x.
    if a.get("a") is not None:
        av, bv, cv = _num(a,"a"), _num(a,"b",0), _num(a,"c",0)
        if av == 0: raise ValueError("a must be non-zero")
        return {"equation": "%sx + %s = %s" % (av, bv, cv), "x": (cv-bv)/av}
    expr = _text(a).replace("^", "**")
    x = _num(a, "x", 0)
    return {"expression": expr, "x": x,
            "result": _eval(ast.parse(expr, mode="eval"), {"x": x})}

def time_calculator(a):
    secs = _num(a, "seconds", 0) + _num(a, "minutes", 0)*60 + _num(a, "hours", 0)*3600
    sign = "-" if secs < 0 else ""
    total = secs; secs = abs(secs)
    return {"total_seconds": total, "hms": "%s%d:%02d:%05.2f" % (
        sign, secs//3600, (secs % 3600)//60, secs % 60),
        "days": total/86400}
def timecode_calculator(a):
    fps = _num(a, "fps", 25)
    if fps <= 0: raise ValueError("fps must be positive")
    if a.get("frames") is not None:
        secs = _num(a, "frames") / fps
        return {"frames": _num(a,"frames"), "fps": fps, "seconds": secs,
                "timecode": time_calculator({"seconds": secs})["hms"]}
    secs = _num(a, "seconds")
    return {"seconds": secs, "fps": fps, "frames": round(secs*fps)}

def json_formatter(a):
    data = json.loads(_text(a))
    indent = max(0, min(8, int(_num(a, "indent", 2))))
    return {"formatted": json.dumps(data, indent=indent or None,
            sort_keys=bool(a.get("sort_keys")), ensure_ascii=False),
            "minified": json.dumps(data, separators=(",", ":"), ensure_ascii=False)}

def jwt_decoder(a):
    parts = _text(a).strip().split(".")
    if len(parts) != 3: raise ValueError("JWT must have 3 parts")
    def dec(p):
        return json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))
    return {"header": dec(parts[0]), "payload": dec(parts[1]),
            "signature_verified": False,
            "note": "decoded only — signature NOT verified, do not trust claims"}

_HTTP = {200:"OK",201:"Created",204:"No Content",301:"Moved Permanently",
 302:"Found",304:"Not Modified",400:"Bad Request",401:"Unauthorized",
 403:"Forbidden",404:"Not Found",405:"Method Not Allowed",408:"Request Timeout",
 409:"Conflict",410:"Gone",413:"Payload Too Large",418:"I'm a teapot",
 422:"Unprocessable Entity",429:"Too Many Requests",500:"Internal Server Error",
 502:"Bad Gateway",503:"Service Unavailable",504:"Gateway Timeout"}
def http_status(a):
    code = int(_num(a, "code", _text(a) or 0))
    if code not in _HTTP: raise ValueError("unknown / unlisted status code")
    return {"code": code, "meaning": _HTTP[code],
            "class": "%dxx" % (code//100)}

def regex_tester(a):
    pat, s = str(a.get("pattern", "")), _text(a)
    if len(pat) > 500 or len(s) > 20000:
        raise ValueError("pattern/input too large for safe testing")
    if re.search(r"\(\?[^)]*\)\s*[+*]|\([^)]*[+*][^)]*\)\s*[+*]", pat):
        raise ValueError("nested quantifiers refused (catastrophic backtracking risk)")
    flags = re.I if a.get("ignore_case") else 0
    ms = list(re.finditer(pat, s, flags))[:100]
    return {"matches": [{"match": m.group(0), "start": m.start(),
            "end": m.end(), "groups": list(m.groups())} for m in ms],
            "count": len(ms)}

def uuid_generator(a):
    n = max(1, min(100, int(_num(a, "count", 1))))
    return {"uuids": [str(uuid.uuid4()) for _ in range(n)]}

def meta_tag_generator(a):
    t, d, u = (html.escape(str(a.get(k, "")), quote=True)
               for k in ("title", "description", "url"))
    tags = ['<title>%s</title>' % t,
            '<meta name="description" content="%s">' % d,
            '<meta property="og:title" content="%s">' % t,
            '<meta property="og:description" content="%s">' % d]
    if u: tags.append('<meta property="og:url" content="%s">' % u)
    return {"tags": "\n".join(tags)}

_CRON_FIELDS = ("minute", "hour", "day-of-month", "month", "day-of-week")
def cron_builder(a):
    expr = _text(a).strip() or str(a.get("expression", "")).strip()
    parts = expr.split()
    if len(parts) != 5: raise ValueError("cron needs 5 fields")
    limits = [(0,59),(0,23),(1,31),(1,12),(0,7)]
    sets = []
    for part, (lo, hi) in zip(parts, limits):
        vals = set()
        for chunk in part.split(","):
            step = 1
            if "/" in chunk:
                chunk, st = chunk.split("/", 1); step = int(st)
                if step <= 0: raise ValueError("bad step")
            if chunk == "*": rng = range(lo, hi+1)
            elif "-" in chunk:
                x, y = chunk.split("-", 1); rng = range(int(x), int(y)+1)
            else: rng = [int(chunk)]
            for v in rng:
                if not lo <= v <= hi: raise ValueError("cron value out of range")
            vals.update(list(rng)[::step])
        sets.append(vals)
    # next run (UTC), brute force minute steps, bounded to ~1 year
    t = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(minutes=1)
    for _ in range(527040):
        dow = (t.weekday() + 1) % 7
        dom = t.day in sets[2]
        dow_ok = dow in sets[4] or (dow == 0 and 7 in sets[4])
        # Standard cron: both day fields restricted -> either matches.
        day_ok = (dom or dow_ok) if (not parts[2].startswith("*")
                                     and not parts[4].startswith("*")) else (dom and dow_ok)
        if t.minute in sets[0] and t.hour in sets[1] and day_ok \
                and t.month in sets[3]:
            return {"expression": expr, "fields": dict(zip(_CRON_FIELDS, parts)),
                    "next_run_utc": t.isoformat()}
        t += timedelta(minutes=1)
    raise ValueError("no run within a year")

# ---------- text / typography ----------
def word_counter(a):
    s = _text(a)
    words = re.findall(r"\S+", s)
    sentences = [x for x in re.split(r"[.!?]+", s) if x.strip()]
    return {"words": len(words), "characters": len(s),
            "characters_no_spaces": len(re.sub(r"\s", "", s)),
            "sentences": len(sentences), "paragraphs": len([p for p in s.split("\n\n") if p.strip()]),
            "reading_minutes": round(len(words)/200, 2) if words else 0,
            "longest_word": max(words, key=len) if words else ""}
def text_scratchpad(a):
    out = word_counter(a); out["text"] = _text(a); return out
def text_editor(a):
    s, mode = _text(a), str(a.get("mode", "trim"))
    fn = {"upper": str.upper, "lower": str.lower, "title": str.title,
          "trim": lambda x: "\n".join(l.strip() for l in x.splitlines()).strip(),
          "dedupe_lines": lambda x: "\n".join(dict.fromkeys(x.splitlines())),
          "sort_lines": lambda x: "\n".join(sorted(x.splitlines())),
          "reverse": lambda x: x[::-1]}.get(mode)
    if not fn: raise ValueError("unknown mode")
    return {"result": fn(s)}
def large_type(a):
    s = _text(a)
    return {"text": s, "display_px": max(24, min(240, int(_num(a, "px", 96))))}
def text_diff(a):
    x, y = _text(a), _text(a, "other")
    diff = list(difflib.unified_diff(x.splitlines(), y.splitlines(),
                                     lineterm="", n=3))
    return {"identical": x == y, "diff": "\n".join(diff[:500]),
            "similarity": round(difflib.SequenceMatcher(None, x, y).ratio(), 4)}
def line_height_calculator(a):
    fs = _num(a, "font_px", 16)
    return {"font_px": fs, "recommended_px": round(fs*1.5, 2),
            "tight_px": round(fs*1.25, 2), "loose_px": round(fs*1.75, 2),
            "unitless": 1.5}
def px_to_rem(a):
    base = _num(a, "base_px", 16)
    if base <= 0: raise ValueError("base must be positive")
    if a.get("rem") is not None:
        return {"rem": _num(a,"rem"), "px": _num(a,"rem")*base}
    px = _num(a, "px", _text(a) or 16)
    return {"px": px, "rem": px/base, "css": "%grem" % (px/base)}
_PAPER = {"A3":(297,420),"A4":(210,297),"A5":(148,210),"A6":(105,148),
          "Letter":(215.9,279.4),"Legal":(215.9,355.6),"Tabloid":(279.4,431.8)}
def paper_sizes(a):
    name = str(a.get("size", _text(a) or "A4"))
    match = next((k for k in _PAPER if k.lower() == name.lower()), None)
    if not match: raise ValueError("unknown paper size; known: " + ", ".join(_PAPER))
    w, h = _PAPER[match]
    return {"size": match, "mm": [w, h],
            "inches": [round(w/25.4, 3), round(h/25.4, 3)],
            "px_300dpi": [round(w/25.4*300), round(h/25.4*300)]}
def typography_calculator(a):
    base, ratio = _num(a, "base_px", 16), _num(a, "ratio", 1.25)
    steps = {n: round(base * ratio**i, 2) for i, n in
             enumerate(("small","body","h4","h3","h2","h1"), start=-1)}
    return {"base_px": base, "ratio": ratio, "scale_px": steps}
def glyph_browser(a):
    start = int(_num(a, "start", 0x20)); count = max(1, min(256, int(_num(a, "count", 64))))
    out = []
    for cp in range(start, start+count):
        ch = chr(cp)
        try: name = unicodedata.name(ch)
        except ValueError: name = "(unnamed)"
        out.append({"char": ch, "codepoint": "U+%04X" % cp, "name": name})
    return {"glyphs": out}
def document_converter(a):
    s, mode = _text(a), str(a.get("mode", "md_to_html"))
    if mode == "html_to_text":
        txt = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", s, flags=re.S|re.I)
        txt = re.sub(r"<br\s*/?>|</p>|</div>|</li>", "\n", txt, flags=re.I)
        return {"result": html.unescape(re.sub(r"<[^>]+>", "", txt)).strip()}
    if mode == "md_to_html":
        out = []
        for line in s.splitlines():
            esc = html.escape(line)
            esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
            esc = re.sub(r"\*(.+?)\*", r"<em>\1</em>", esc)
            m = re.match(r"(#{1,6})\s+(.*)", esc)
            if m: out.append("<h%d>%s</h%d>" % (len(m.group(1)), m.group(2), len(m.group(1))))
            elif esc.strip(): out.append("<p>%s</p>" % esc)
        return {"result": "\n".join(out),
                "note": "headings/paragraphs/bold/italic only — not full Markdown"}
    raise ValueError("unknown mode")

# ---------- other / turbo-nerd ----------
def password_generator(a):
    n = max(8, min(128, int(_num(a, "length", 20))))
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*()-_=+"
    pw = "".join(secrets.choice(alphabet) for _ in range(n))
    return {"password": pw, "length": n,
            "entropy_bits": round(n * math.log2(len(alphabet)), 1)}
_NATO = dict(zip(string.ascii_uppercase,
  "Alfa Bravo Charlie Delta Echo Foxtrot Golf Hotel India Juliett Kilo Lima "
  "Mike November Oscar Papa Quebec Romeo Sierra Tango Uniform Victor Whiskey "
  "Xray Yankee Zulu".split()))
def nato_phonetic(a):
    return {"result": " ".join(_NATO.get(c.upper(), c) for c in _text(a) if not c.isspace())}
_MORSE = dict(zip(string.ascii_uppercase+"0123456789",
  ".- -... -.-. -.. . ..-. --. .... .. .--- -.- .-.. -- -. --- .--. --.- "
  ".-. ... - ..- ...- .-- -..- -.-- --.. ----- .---- ..--- ...-- ....- "
  "..... -.... --... ---.. ----.".split()))
def morse_code(a):
    s = _text(a)
    if set(s) <= set(".-/ "):
        rev = {v: k for k, v in _MORSE.items()}
        return {"result": "".join(" " if w == "/" else rev.get(w, "?")
                                  for w in s.split())}
    return {"result": " / ".join(" ".join(_MORSE.get(c.upper(), "?") for c in w)
                                 for w in s.split())}
_BRAILLE = dict(zip(string.ascii_lowercase,
  "⠁⠃⠉⠙⠑⠋⠛⠓⠊⠚⠅⠇⠍⠝⠕⠏⠟⠗⠎⠞⠥⠧⠺⠭⠽⠵"))
def braille_converter(a):
    s = _text(a)
    rev = {v: k for k, v in _BRAILLE.items()}
    if any(c in rev for c in s):
        return {"result": "".join(rev.get(c, c) for c in s),
                "note": "grade-1 (uncontracted) only"}
    return {"result": "".join(_BRAILLE.get(c.lower(), c) for c in s),
            "note": "grade-1 (uncontracted) only"}
def cipher_decoder(a):
    s, mode = _text(a), str(a.get("mode", "rot13"))
    if mode == "rot13":
        return {"result": s.translate(str.maketrans(
            string.ascii_letters,
            string.ascii_lowercase[13:]+string.ascii_lowercase[:13]+
            string.ascii_uppercase[13:]+string.ascii_uppercase[:13]))}
    if mode == "atbash":
        return {"result": s.translate(str.maketrans(
            string.ascii_letters,
            string.ascii_lowercase[::-1]+string.ascii_uppercase[::-1]))}
    if mode == "caesar":
        shift = int(_num(a, "shift", 3)) % 26
        return {"result": "".join(
            chr((ord(c)-base+shift) % 26+base) if c.isalpha() else c
            for c in s for base in [65 if c.isupper() else 97])}
    raise ValueError("unknown mode")

# ---------- subtitles / audio ----------
_TS = re.compile(r"(?:(\d+):)?(\d\d):(\d\d)[,.](\d{1,3})")
def _ts_ms(m):
    return (((int(m.group(1) or 0))*60+int(m.group(2)))*60+int(m.group(3)))*1000 \
        + int(m.group(4).ljust(3, "0"))
def _fmt_ts(ms, sep):
    ms = max(0, int(ms))
    return "%02d:%02d:%02d%s%03d" % (ms//3600000, ms//60000 % 60,
                                     ms//1000 % 60, sep, ms % 1000)
def subtitle_converter(a):
    s = _text(a); shift = int(_num(a, "shift_ms", 0))
    to = str(a.get("to", "vtt")).lower()
    sep = "." if to == "vtt" else ","
    body = _TS.sub(lambda m: _fmt_ts(_ts_ms(m)+shift, sep), s)
    body = re.sub(r"^WEBVTT\s*\n", "", body)
    if to == "vtt": body = "WEBVTT\n\n" + body.lstrip()
    return {"result": body, "shift_ms": shift, "format": to}
def subtitle_studio(a):
    s = _text(a)
    cues = _TS.findall(s)
    return {"cues": len(cues)//2, "converted": subtitle_converter(a)["result"],
            "note": "convert + shift here; no auto-captioning (needs local ears)"}
def waveform_generator(a):
    raw = base64.b64decode(_text(a), validate=True)
    if len(raw) > MAX_BYTES: raise ValueError("audio too large")
    with wave.open(io.BytesIO(raw)) as w:
        frames, width, ch = w.getnframes(), w.getsampwidth(), w.getnchannels()
        data = w.readframes(frames)
    if width != 2: raise ValueError("16-bit WAV only")
    samples = struct.unpack("<%dh" % (len(data)//2), data)
    frames_n = len(samples)//ch if ch else 0
    buckets = max(1, min(512, int(_num(a, "buckets", 100))))
    peaks = []
    for i in range(buckets):
        seg = samples[(i*frames_n//buckets)*ch:((i+1)*frames_n//buckets)*ch] or (0,)
        peaks.append(round(max(abs(x) for x in seg)/32768, 4))
    return {"peaks": peaks, "frames": frames, "channels": ch}

# ---------- images / social / barcode ----------
def _b64_bytes(a):
    raw = base64.b64decode(_text(a), validate=True)
    if len(raw) > MAX_BYTES: raise ValueError("file too large")
    return raw
def metadata_stripper(a):
    raw = _b64_bytes(a)
    if raw[:2] == b"\xff\xd8":  # JPEG: drop APPn + COM segments
        out, i = bytearray(raw[:2]), 2
        while i + 4 <= len(raw) and raw[i] == 0xFF and raw[i+1] != 0xDA:
            marker, ln = raw[i+1], struct.unpack(">H", raw[i+2:i+4])[0]
            if not (0xE0 <= marker <= 0xEF or marker == 0xFE):
                out += raw[i:i+2+ln]
            i += 2 + ln
        out += raw[i:]
        return {"format": "jpeg", "bytes_before": len(raw),
                "bytes_after": len(out), "data_b64": base64.b64encode(bytes(out)).decode()}
    if raw[:8] == b"\x89PNG\r\n\x1a\n":  # PNG: keep critical chunks only
        keep, out, i = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS"}, bytearray(raw[:8]), 8
        while i + 8 <= len(raw):
            ln = struct.unpack(">I", raw[i:i+4])[0]
            if raw[i+4:i+8] in keep: out += raw[i:i+12+ln]
            i += 12 + ln
        return {"format": "png", "bytes_before": len(raw),
                "bytes_after": len(out), "data_b64": base64.b64encode(bytes(out)).decode()}
    raise ValueError("JPEG or PNG only")
def base64_image_encoder(a):
    raw = _b64_bytes(a)
    kind = "png" if raw[:8] == b"\x89PNG\r\n\x1a\n" else \
           "jpeg" if raw[:2] == b"\xff\xd8" else \
           "gif" if raw[:6] in (b"GIF87a", b"GIF89a") else None
    if not kind: raise ValueError("PNG/JPEG/GIF only")
    return {"data_uri": "data:image/%s;base64,%s" % (kind, base64.b64encode(raw).decode()),
            "bytes": len(raw)}
def placeholder_generator(a):
    w = max(1, min(4000, int(_num(a, "width", 600))))
    h = max(1, min(4000, int(_num(a, "height", 400))))
    bg = _hex(_rgb(a.get("bg", "#cccccc")))
    label = html.escape(str(a.get("label", "%dx%d" % (w, h))))
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d">'
           '<rect width="100%%" height="100%%" fill="%s"/>'
           '<text x="50%%" y="50%%" font-family="sans-serif" font-size="24" '
           'text-anchor="middle" fill="#333">%s</text></svg>' % (w, h, bg, label))
    return {"svg": svg, "data_uri": "data:image/svg+xml;base64," +
            base64.b64encode(svg.encode()).decode()}
def favicon_generator(a):
    letter = html.escape((str(a.get("letter", "K"))[:1] or "K"))
    bg = _hex(_rgb(a.get("bg", "#14532d")))
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
           '<rect width="64" height="64" rx="12" fill="%s"/>'
           '<text x="32" y="44" font-family="sans-serif" font-size="36" '
           'text-anchor="middle" fill="#fff">%s</text></svg>' % (bg, letter))
    return {"svg": svg, "note": "SVG favicon; raster sizes need an image encoder"}
def svg_optimiser(a):
    s = _text(a)
    if "<svg" not in s: raise ValueError("not an SVG")
    out = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    out = re.sub(r">\s+<", "><", out).strip()
    return {"result": out, "bytes_before": len(s), "bytes_after": len(out)}
_CODE39 = {"0":"nnnwwnwnn","1":"wnnwnnnnw","2":"nnwwnnnnw","3":"wnwwnnnnn",
 "4":"nnnwwnnnw","5":"wnnwwnnnn","6":"nnwwwnnnn","7":"nnnwnnwnw","8":"wnnwnnwnn",
 "9":"nnwwnnwnn","A":"wnnnnwnnw","B":"nnwnnwnnw","C":"wnwnnwnnn","D":"nnnnwwnnw",
 "E":"wnnnwwnnn","F":"nnwnwwnnn","G":"nnnnnwwnw","H":"wnnnnwwnn","I":"nnwnnwwnn",
 "J":"nnnnwwwnn","K":"wnnnnnnww","L":"nnwnnnnww","M":"wnwnnnnwn","N":"nnnnwnnww",
 "O":"wnnnwnnwn","P":"nnwnwnnwn","Q":"nnnnnnwww","R":"wnnnnnwwn","S":"nnwnnnwwn",
 "T":"nnnnwnwwn","U":"wwnnnnnnw","V":"nwwnnnnnw","W":"wwwnnnnnn","X":"nwnnwnnnw",
 "Y":"wwnnwnnnn","Z":"nwwnwnnnn","-":"nwnnnnwnw",".":"wwnnnnwnn"," ":"nwwnnnwnn",
 "*":"nwnnwnwnn"}
def barcode_generator(a):
    s = (_text(a) or "HELLO").upper()
    if any(c not in _CODE39 for c in s):
        raise ValueError("Code 39 charset: A-Z 0-9 - . space")
    x, bars = 10, []
    for c in "*" + s + "*":
        for j, w in enumerate(_CODE39[c]):
            bw = 3 if w == "w" else 1
            if j % 2 == 0:
                bars.append('<rect x="%d" y="0" width="%d" height="60" fill="#000"/>' % (x, bw))
            x += bw
        x += 1
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="60">%s</svg>'
           % (x + 10, "".join(bars)))
    return {"svg": svg, "symbology": "Code 39", "value": s}
_SOCIAL = {"square":(1080,1080),"portrait":(1080,1350),"story":(1080,1920),
           "landscape":(1200,630),"wide":(1920,1080)}
def social_media_cropper(a):
    w, h = _num(a, "width"), _num(a, "height")
    name = str(a.get("preset", "square")).lower()
    if name not in _SOCIAL: raise ValueError("preset: " + ", ".join(_SOCIAL))
    tw, th = _SOCIAL[name]; scale = max(tw/w, th/h)
    cw, ch = tw/scale, th/scale
    return {"preset": name, "target": [tw, th],
            "crop": {"x": round((w-cw)/2, 1), "y": round((h-ch)/2, 1),
                     "width": round(cw, 1), "height": round(ch, 1)},
            "note": "crop rectangle computed; pixels are not re-encoded here"}
def matte_generator(a):
    w, h = int(_num(a, "width", 1080)), int(_num(a, "height", 1080))
    pad = int(_num(a, "pad", 80)); bg = _hex(_rgb(a.get("bg", "#ffffff")))
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d">'
           '<rect width="100%%" height="100%%" fill="%s"/>'
           '<rect x="%d" y="%d" width="%d" height="%d" fill="none" '
           'stroke="#999" stroke-dasharray="6"/></svg>'
           % (w, h, bg, pad, pad, w-2*pad, h-2*pad))
    return {"svg": svg, "inner": [w-2*pad, h-2*pad]}

_CENSUS_SLUGS = {_slug(n) for n, _c in _CENSUS}
_FUNCTIONS = {name: fn for name, fn in list(globals().items())
              if callable(fn) and name in _CENSUS_SLUGS}

_PARTIAL = {
 "Subtitle Studio": "functioning for convert/shift/inspect; auto-caption not included",
 "Social Media Cropper": "functioning crop-rectangle maths; pixels not re-encoded",
 "Favicon Generator": "functioning SVG favicon; raster sizes not generated",
 "Document Converter": "functioning headings/paragraphs/bold/italic + HTML-to-text; not full Markdown/EPUB",
 "Braille Converter": "functioning grade-1 only",
 "Colour Blindness Simulator": "functioning approximation matrix, not medical",
 "JWT Decoder": "functioning decode only; signature NOT verified",
 "Audio Atlas": "functioning on WAV (stats + spectrum bands)",
 "Audio Extractor": "functioning: AVI PCM/MP3 audio track out; WAV re-written",
 "Audio Normaliser": "functioning on WAV (peak/RMS, clip-capped)",
 "Audio Trimmer": "functioning on WAV",
 "Auto Subtitle": "functioning: browser speech recogniser + timed SRT/VTT built here; no server speech model",
 "Frame Extractor": "functioning: GIF or uncompressed AVI frame to PNG",
 "Screen Recorder": "functioning in browser (getDisplayMedia); server validates the recording",
 "Video Atlas": "functioning: GIF/AVI analysis, MP4 container metadata",
 "Video Muter": "functioning: removes AVI audio stream",
 "Video to GIF": "functioning: image frames or uncompressed AVI to animated GIF",
 "Video Trimmer": "functioning: GIF or AVI trim",
 "Voice Recorder": "functioning in browser (microphone); server validates the recording",
 "Graph Calculator": "functioning: sampled plot as SVG + points",
 "Palette Extractor": "functioning on PNG/BMP/PPM/GIF pixels",
 "Pixel Picker": "functioning on PNG/BMP/PPM/GIF pixels",
 "Artwork Enhancer": "functioning classic autocontrast/contrast/unsharp; no AI model",
 "Background Remover": "functioning border flood-fill for solid backgrounds; no segmentation model",
 "Image Clipper": "functioning crop to PNG (PNG/BMP/PPM/GIF in)",
 "Image Compressor": "functioning PNG re-encode + optional scale/colour reduction",
 "Image Converter": "functioning PNG/BMP/PPM/GIF conversion; JPEG pixels not decoded",
 "Image De-skewer": "functioning rotate; auto estimate via projection profile",
 "Image Splitter": "functioning grid tiles as PNGs",
 "Image Stitcher": "functioning horizontal/vertical join to PNG",
 "Image Tracer": "functioning exact run-length SVG trace, not curve fitting",
 "Substrata": "functioning alpha layer compositor (base + overlays)",
 "QR Generator": "functioning byte-mode QR v1-10 L/M/Q/H as SVG",
 "Images to PDF": "functioning JPEG/PNG/BMP/PPM/GIF pages into PDF",
 "PDF Compressor": "functioning Flate recompression + orphan/metadata removal; images not re-encoded",
 "PDF Organiser": "functioning reorder/duplicate/drop pages",
 "PDF Page Numbers": "functioning stamped page numbers",
 "PDF Preflight": "functioning structural report; not a PDF/X validator",
 "PDF Rotate & Crop": "functioning rotate + crop box",
 "Print Imposer": "functioning saddle-stitch booklet 2-up imposition",
 "Zine Imposer": "functioning 8-page mini-zine sheet imposition",
 "Seamless Scroll Generator": "functioning edge-crossfade tileable PNG + CSS",
 "Watermarker": "functioning text watermark burned into PNG",
}
# Honest status for every non-functioning tool.
_MANUAL = {
 "Palette Collection": "reference list only — use Palette Generator to make one",
 "Tailwind Cheat Sheet": "reference only — no lookup table shipped",
 "Request Builder": "planner only — sends nothing (no network from toolbox)",
 "IPA Transcription": "manual only — needs a pronunciation dictionary",
 "Shavian Transliterator": "manual only — alphabet mapping not shipped",
 "Font File Explorer": "manual only — font parsing not shipped",
 "Paste Image": "manual only — browser clipboard step, nothing stored",
}
_NOT_BUILT = {}

def catalog():
    tools = []
    for name, cat in _CENSUS:
        slug = _slug(name)
        if slug in _FUNCTIONS:
            status = "functioning"
            note = _PARTIAL.get(name, "runs locally in Kevo Room")
        elif name in _MANUAL:
            status, note = "manual", _MANUAL[name]
        else:
            status, note = "not_built", _NOT_BUILT.get(name, "not built")
        tools.append({"name": name, "slug": slug, "category": cat,
                      "status": status, "note": note})
    counts = {"functioning": 0, "manual": 0, "not_built": 0}
    for t in tools: counts[t["status"]] = counts.get(t["status"], 0) + 1
    return {"total": len(tools), "counts": counts, "tools": tools,
            "honesty": "functioning = does the job; manual = planner/reference "
                       "only; not_built = labelled, never presented as a feature"}

def run(tool, args=None):
    args = args or {}
    if not isinstance(args, dict):
        raise ValueError("args must be an object")
    slug = _slug(str(tool))
    fn = _FUNCTIONS.get(slug)
    if fn is None:
        entry = next((t for t in catalog()["tools"] if t["slug"] == slug), None)
        if entry:
            raise ValueError("%s is %s: %s" % (entry["name"], entry["status"],
                                               entry["note"]))
        raise ValueError("unknown tool")
    try:
        return {"tool": slug, "status": "functioning", "result": fn(args)}
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError,
            wave.Error, struct.error, ZeroDivisionError) as e:
        raise ValueError("bad input: %s" % e)
