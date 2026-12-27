"""Drag-and-drop file intake: PDF, MOBI, TXT, EPUB, RTF, FB2.

Stdlib only, original parsers (no new dependency, no copied code).
Files arrive as base64 chunks over the existing JSON API, so the
HTTP surface stays JSON-only (multipart/unknown routes still
refused, pinned by tests/test_import_security.py). Extracted text
is stored only in private, non-E2EE rooms: an E2EE room stores
ciphertext only and this server never holds the room key, so
plaintext intake into one is refused honestly instead of leaking.
Public rooms are refused the same way workflow jobs are.

Every parser is bounded: file size, decompressed size, zip entry
count/ratio, XML entity refusal, extracted-text cap. DRM is
refused, never bypassed; a scanned PDF with no text layer fails
honestly (there is no OCR in this app to pretend with).
"""
import base64, hashlib, html, io, json, re, struct, time, uuid
import zipfile, zlib
from html.parser import HTMLParser
from xml.etree import ElementTree

MAX_FILE = 25 * 1024 * 1024
MAX_TEXT = 2_000_000
MAX_SECTIONS = 500
MAX_ZIP_ENTRIES = 2_000
MAX_UNCOMPRESSED = 64 * 1024 * 1024
CHUNK = 256 * 1024
SESSION_TTL = 3600
FORMATS = ("pdf", "mobi", "txt", "epub", "rtf", "fb2")
_EXT = {"." + f: f for f in FORMATS}
_EXT[".prc"] = "mobi"; _EXT[".azw"] = "mobi"; _EXT[".text"] = "txt"


class IntakeError(ValueError):
    pass


def _clean(text, limit=MAX_TEXT):
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text or "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:limit], len(text) > limit


def _meta(**kw):
    return {k: str(v)[:500] for k, v in kw.items() if v}


def _result(fmt, metadata, sections):
    sections = [s for s in sections if s.get("text", "").strip()][:MAX_SECTIONS]
    full = "\n\n".join(
        (s["title"] + "\n" + s["text"]) if s.get("title") else s["text"]
        for s in sections)
    full, truncated = _clean(full)
    if not full:
        raise IntakeError(f"no readable text found in this {fmt.upper()} file")
    return {"format": fmt, "metadata": metadata,
            "sections": [{"title": s.get("title", "")[:300],
                          "chars": len(s["text"])} for s in sections],
            "text": full, "chars": len(full), "truncated": truncated,
            "preview": full[:1200]}


def detect(filename, data):
    name = (filename or "").lower()
    for ext, fmt in _EXT.items():
        if name.endswith(ext):
            return fmt
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:2] == b"PK":
        return "epub"
    if data[:5] == b"{\\rtf":
        return "rtf"
    if b"BOOKMOBI" in data[60:68]:
        return "mobi"
    raise IntakeError("unsupported file type; drop PDF, MOBI, TXT, "
                      "EPUB, RTF or FB2")


# --- TXT -------------------------------------------------------------
def parse_txt(data):
    for bom, enc in ((b"\xef\xbb\xbf", "utf-8-sig"),
                     (b"\xff\xfe\x00\x00", "utf-32"),
                     (b"\x00\x00\xfe\xff", "utf-32"),
                     (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(bom):
            try:
                text = data.decode(enc)
            except UnicodeDecodeError as e:
                raise IntakeError("corrupt text encoding") from e
            break
    else:
        try:
            text = data.decode("utf-8"); enc = "utf-8"
        except UnicodeDecodeError:
            text = data.decode("cp1252"); enc = "cp1252 (legacy)"
    if "\x00" in text:
        raise IntakeError("this looks like a binary file, not text")
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    title = ""
    if len(paras) > 1 and len(paras[0]) < 90 and "\n" not in paras[0]:
        title, paras = paras[0], paras[1:]
    sections = [{"title": title, "text": "\n\n".join(paras)}]
    return _result("txt", _meta(encoding=enc), sections)


# --- RTF -------------------------------------------------------------
_SKIP_DEST = {"fonttbl", "colortbl", "stylesheet", "listtable",
              "listoverridetable", "rsidtbl", "generator", "themedata",
              "colorschememapping", "latentstyles", "datastore",
              "xmlnstbl", "wgrffmtfilter", "filetbl", "revtbl",
              "bkmkstart", "bkmkend", "pict", "object", "header",
              "footer", "footnote", "annotation", "field"}
def parse_rtf(data):
    try:
        src = data.decode("cp1252")
    except UnicodeDecodeError as e:
        raise IntakeError("corrupt RTF") from e
    if not src.lstrip().startswith("{\\rtf"):
        raise IntakeError("not an RTF file")
    out, meta, stack = [], {}, []
    skip = 0          # group depth at which skipping started, 0=off
    info_key = None   # capturing \title / \author inside \info
    buf = []
    i, n = 0, len(src)
    ucskip = 1        # fallback chars to skip after \uN
    pending_skip = 0
    while i < n:
        ch = src[i]
        if ch == "{":
            stack.append((skip, info_key)); i += 1; continue
        if ch == "}":
            if info_key and buf:
                meta[info_key] = "".join(buf).strip(); buf = []
            if stack:
                skip, info_key = stack.pop()
            i += 1; continue
        if ch == "\\":
            m = re.match(r"\\([a-zA-Z]+)(-?\d+)? ?|\\'(..)|\\(.)", src[i:], re.S)
            if not m:
                i += 1; continue
            word, arg, hexv, sym = m.groups()
            i += m.end()
            if hexv is not None:
                if not skip:
                    c = bytes([int(hexv, 16)]).decode("cp1252", "replace")
                    (buf if info_key else out).append(c)
                continue
            if sym is not None:
                if sym == "*" and not skip:
                    skip = len(stack) + 1
                elif not skip and sym in "\\{}":
                    (buf if info_key else out).append(sym)
                elif not skip and sym == "~":
                    (buf if info_key else out).append(" ")
                continue
            if word in _SKIP_DEST and not skip:
                skip = len(stack) + 1; continue
            if word == "info":
                continue
            if word in ("title", "author") and not skip:
                info_key = word; buf = []; continue
            if skip:
                continue
            if word == "par" or word == "line":
                out.append("\n\n" if word == "par" else "\n")
            elif word == "tab":
                out.append("\t")
            elif word == "uc":
                ucskip = int(arg or 1)
            elif word == "u":
                code = int(arg or 0)
                if code < 0:
                    code += 65536
                try:
                    (buf if info_key else out).append(chr(code))
                except ValueError:
                    pass
                pending_skip = ucskip
            continue
        if pending_skip and ch not in "{}":
            pending_skip -= 1; i += 1; continue
        if not skip and ch not in "\r\n":
            (buf if info_key else out).append(ch)
        i += 1
    text = "".join(out)
    paras = [p.strip() for p in text.split("\n\n") if p.strip()]
    return _result("rtf", _meta(**meta),
                   [{"title": "", "text": "\n\n".join(paras)}])


# --- XML helpers (FB2 / EPUB) ---------------------------------------
def _xml(data, what):
    head = data[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in data[:65536].lower():
        raise IntakeError(f"{what} with DOCTYPE/entities refused (XXE guard)")
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError as e:
        raise IntakeError(f"corrupt {what}: not well-formed XML") from e


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _find_text(root, name):
    for el in root.iter():
        if _local(el.tag) == name and el.text and el.text.strip():
            return el.text.strip()
    return ""


def parse_fb2(data):
    root = _xml(data, "FB2")
    if _local(root.tag) != "FictionBook":
        raise IntakeError("not an FB2 book")
    title = _find_text(root, "book-title")
    authors = []
    for el in root.iter():
        if _local(el.tag) == "author":
            parts = [_find_text(el, p) for p in
                     ("first-name", "middle-name", "last-name")]
            name = " ".join(p for p in parts if p)
            if name:
                authors.append(name)
    sections = []
    for body in root.iter():
        if _local(body.tag) != "body":
            continue
        for sec in body:
            if _local(sec.tag) != "section":
                continue
            stitle, paras = "", []
            for el in sec.iter():
                ln = _local(el.tag)
                if ln == "title" and not stitle:
                    stitle = " ".join(el.itertext()).strip()
                elif ln in ("p", "subtitle", "text-author", "v"):
                    t = " ".join(el.itertext()).strip()
                    if t and t != stitle:
                        paras.append(t)
            if paras or stitle:
                sections.append({"title": stitle,
                                 "text": "\n\n".join(paras)})
    if not sections:  # flat body without sections
        paras = [" ".join(el.itertext()).strip() for el in root.iter()
                 if _local(el.tag) == "p"]
        sections = [{"title": "", "text": "\n\n".join(p for p in paras if p)}]
    return _result("fb2", _meta(title=title, author=", ".join(authors)),
                   sections)


class _TextHTML(HTMLParser):
    BLOCK = {"p", "div", "section", "article", "li", "tr", "blockquote",
             "h1", "h2", "h3", "h4", "h5", "h6", "br"}
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.title = [], 0, ""
        self._in_title = False
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head", "nav"):
            if tag == "head":
                self._in_title = True
            self.skip += 1
        if tag in self.BLOCK:
            self.out.append("\n\n")
    def handle_endtag(self, tag):
        if tag in ("script", "style", "head", "nav") and self.skip:
            self.skip -= 1
            if tag == "head":
                self._in_title = False
        if tag in self.BLOCK:
            self.out.append("\n\n")
    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip:
            self.out.append(data)


def _html_text(raw):
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
    text = re.sub(r"<\?xml[^>]*\?>", "", text)
    text = re.sub(r"<!DOCTYPE[^>]*>", "", text, flags=re.I)
    p = _TextHTML()
    try:
        p.feed(text)
    except Exception:
        pass
    body, _ = _clean("".join(p.out))
    return p.title.strip(), body


def _zip_guarded(data, what):
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise IntakeError(f"corrupt {what}: not a readable zip") from e
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        raise IntakeError(f"{what} has too many entries (zip-bomb guard)")
    total = sum(i.file_size for i in infos)
    if total > MAX_UNCOMPRESSED:
        raise IntakeError(f"{what} expands too large (zip-bomb guard)")
    for i in infos:
        if i.compress_size and i.file_size / max(1, i.compress_size) > 200 \
                and i.file_size > 1024 * 1024:
            raise IntakeError(f"{what} entry {i.filename[:60]} expands "
                              "suspiciously (zip-bomb guard)")
        if i.flag_bits & 0x1:
            raise IntakeError(f"{what} is encrypted/DRM; refused, not bypassed")
    return zf


def _zip_read(zf, name, cap=MAX_UNCOMPRESSED):
    try:
        with zf.open(name) as fh:
            raw = fh.read(cap + 1)
    except (KeyError, RuntimeError, zipfile.BadZipFile) as e:
        raise IntakeError(f"corrupt archive entry {name[:60]}") from e
    if len(raw) > cap:
        raise IntakeError("archive entry expands too large (zip-bomb guard)")
    return raw


def parse_epub(data):
    zf = _zip_guarded(data, "EPUB")
    names = {i.filename for i in zf.infolist()}
    if "META-INF/encryption.xml" in names:
        raise IntakeError("EPUB is DRM/encrypted; refused, not bypassed")
    if "META-INF/container.xml" not in names:
        raise IntakeError("not an EPUB (no container.xml)")
    container = _xml(_zip_read(zf, "META-INF/container.xml", 1 << 20),
                     "EPUB container")
    opf_path = ""
    for el in container.iter():
        if _local(el.tag) == "rootfile":
            opf_path = el.get("full-path", ""); break
    if not opf_path or opf_path not in names:
        raise IntakeError("EPUB package document missing")
    opf = _xml(_zip_read(zf, opf_path, 4 << 20), "EPUB package")
    meta = {}
    manifest, spine = {}, []
    base = opf_path.rsplit("/", 1)[0] + "/" if "/" in opf_path else ""
    for el in opf.iter():
        ln = _local(el.tag)
        if ln in ("title", "creator", "language", "publisher") \
                and el.text and el.text.strip():
            key = "author" if ln == "creator" else ln
            meta.setdefault(key, el.text.strip())
        elif ln == "item":
            manifest[el.get("id", "")] = el.get("href", "")
        elif ln == "itemref":
            spine.append(el.get("idref", ""))
    sections, budget = [], MAX_UNCOMPRESSED
    for idref in spine[:MAX_SECTIONS]:
        href = manifest.get(idref, "")
        href = html.unescape(href).split("#")[0]
        path = (base + href).replace("/./", "/")
        # Never touch the filesystem; the name is only a zip lookup,
        # and traversal spellings simply miss.
        if path not in names:
            path = href
        if path not in names:
            continue
        raw = _zip_read(zf, path, min(budget, 8 << 20))
        budget -= len(raw)
        if budget < 0:
            raise IntakeError("EPUB expands too large (zip-bomb guard)")
        title, body = _html_text(raw)
        if body:
            sections.append({"title": title, "text": body})
    if not sections:
        raise IntakeError("EPUB spine has no readable text")
    return _result("epub", _meta(**meta), sections)


# --- PDF -------------------------------------------------------------
def _pdf_string(raw):
    out, i = bytearray(), 0
    while i < len(raw):
        c = raw[i]
        if c == 0x5C and i + 1 < len(raw):  # backslash escape
            nxt = raw[i + 1]
            simple = {ord("n"): 10, ord("r"): 13, ord("t"): 9,
                      ord("("): 40, ord(")"): 41, ord("\\"): 92}
            if nxt in simple:
                out.append(simple[nxt]); i += 2
            elif 48 <= nxt <= 55:
                j, val = i + 1, 0
                while j < len(raw) and j < i + 4 and 48 <= raw[j] <= 55:
                    val = val * 8 + raw[j] - 48; j += 1
                out.append(val & 0xFF); i = j
            elif nxt in (10, 13):
                i += 2
            else:
                out.append(nxt); i += 2
        else:
            out.append(c); i += 1
    return bytes(out)


def _pdf_decode_text(raw):
    if raw[:2] in (b"\xfe\xff", b"\xff\xfe"):
        return raw.decode("utf-16", "replace")
    return raw.decode("cp1252", "replace")


def parse_pdf(data):
    if not data.startswith(b"%PDF-"):
        raise IntakeError("not a PDF file")
    if b"/Encrypt" in data:
        raise IntakeError("PDF is encrypted/DRM; refused, not bypassed")
    meta = {}
    for key in (b"Title", b"Author"):
        m = re.search(rb"/" + key + rb"\s*\((?:\\.|[^\\()])*\)", data)
        if m:
            inner = m.group(0)[m.group(0).index(b"(") + 1:-1]
            meta[key.decode().lower()] = _pdf_decode_text(_pdf_string(inner))
    pages = len(re.findall(rb"/Type\s*/Page[^s]", data)) or \
        len(re.findall(rb"/Type\s*/Page\b", data))
    chunks, budget = [], MAX_UNCOMPRESSED
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        raw = m.group(1).rstrip(b"\r\n")
        head = data[max(0, m.start() - 400):m.start()]
        if b"/FlateDecode" in head:
            try:
                d = zlib.decompressobj()
                raw = d.decompress(raw, budget + 1)
            except zlib.error:
                continue
            if len(raw) > budget:
                raise IntakeError("PDF stream expands too large "
                                  "(decompression guard)")
            budget -= len(raw)
        if b"Tj" not in raw and b"TJ" not in raw and b"'" not in raw:
            continue
        for tm in re.finditer(
                rb"\((?:\\.|[^\\()])*\)\s*(?:Tj|'|\")"
                rb"|\[(?:[^\[\]]|\((?:\\.|[^\\()])*\))*\]\s*TJ"
                rb"|<([0-9A-Fa-f\s]+)>\s*Tj"
                rb"|(-?[\d.]+)\s+(-?[\d.]+)\s+T[dD]"
                rb"|\bT\*", raw):
            tok = tm.group(0)
            if tok.endswith(b"T*") or re.search(rb"T[dD]$", tok):
                chunks.append("\n"); continue
            parts = re.findall(rb"\((?:\\.|[^\\()])*\)", tok)
            if parts:
                line = "".join(_pdf_decode_text(_pdf_string(p[1:-1]))
                               for p in parts)
                chunks.append(line + " ")
            elif tm.group(1):
                hexs = re.sub(rb"\s", b"", tm.group(1))
                if len(hexs) % 2:
                    hexs += b"0"
                chunks.append(_pdf_decode_text(bytes.fromhex(
                    hexs.decode())) + " ")
        chunks.append("\n\n")
    text, _ = _clean("".join(chunks))
    if len(text) < 20:
        raise IntakeError("no text layer in this PDF (scanned image?); "
                          "OCR is not available in this app, so nothing "
                          "was attached rather than attaching blanks")
    if pages:
        meta["pages"] = str(pages)
    paras = [p.strip() for p in text.split("\n\n") if p.strip()]
    return _result("pdf", _meta(**meta),
                   [{"title": "", "text": "\n\n".join(paras)}])


# --- MOBI ------------------------------------------------------------
def _palmdoc(data):
    out = bytearray()
    i = 0
    while i < len(data):
        c = data[i]; i += 1
        if c == 0:
            out.append(0)
        elif c <= 8:
            out += data[i:i + c]; i += c
        elif c <= 0x7F:
            out.append(c)
        elif c <= 0xBF:
            if i >= len(data):
                break
            pair = (c << 8) | data[i]; i += 1
            dist, length = (pair >> 3) & 0x7FF, (pair & 7) + 3
            if dist == 0 or dist > len(out):
                raise IntakeError("corrupt MOBI compression")
            for _ in range(length):
                out.append(out[-dist])
        else:
            out.append(32); out.append(c ^ 0x80)
        if len(out) > MAX_UNCOMPRESSED:
            raise IntakeError("MOBI expands too large (decompression guard)")
    return bytes(out)


def parse_mobi(data):
    if len(data) < 78 or data[60:68] != b"BOOKMOBI":
        raise IntakeError("not a MOBI book")
    nrec = struct.unpack(">H", data[76:78])[0]
    if not nrec or 78 + nrec * 8 > len(data):
        raise IntakeError("corrupt MOBI record table")
    offsets = [struct.unpack(">I", data[78 + i * 8:82 + i * 8])[0]
               for i in range(nrec)] + [len(data)]
    def record(i):
        return data[offsets[i]:offsets[i + 1]]
    rec0 = record(0)
    if len(rec0) < 16:
        raise IntakeError("corrupt MOBI header")
    compression, _unused, text_len, rec_count = struct.unpack(
        ">HHIH", rec0[:10])
    encryption = struct.unpack(">H", rec0[12:14])[0]
    if encryption:
        raise IntakeError("MOBI is DRM/encrypted; refused, not bypassed")
    if compression not in (1, 2):
        raise IntakeError("MOBI uses HUFF/CDIC compression, which this "
                          "app cannot read yet; nothing was attached")
    if text_len > MAX_UNCOMPRESSED:
        raise IntakeError("MOBI expands too large (decompression guard)")
    meta, encoding = {}, "cp1252"
    if len(rec0) >= 16 + 4 and rec0[16:20] == b"MOBI":
        mobi_len = struct.unpack(">I", rec0[20:24])[0]
        if len(rec0) >= 36:
            enc = struct.unpack(">I", rec0[28:32])[0]
            encoding = "utf-8" if enc == 65001 else "cp1252"
        exth_at = 16 + mobi_len
        if rec0[exth_at:exth_at + 4] == b"EXTH":
            count = struct.unpack(">I", rec0[exth_at + 8:exth_at + 12])[0]
            pos = exth_at + 12
            for _ in range(min(count, 200)):
                if pos + 8 > len(rec0):
                    break
                typ, length = struct.unpack(">II", rec0[pos:pos + 8])
                if length < 8 or pos + length > len(rec0):
                    break
                val = rec0[pos + 8:pos + length].decode(
                    encoding, "replace").strip("\x00 ")
                if typ == 100 and val:
                    meta["author"] = val
                elif typ == 503 and val:
                    meta["title"] = val
                pos += length
    # Trailing-entry flags can append bytes per record; the common
    # case (flags 0) is exact, and text_len trims any overrun.
    raw = bytearray()
    for i in range(1, min(rec_count, nrec - 1) + 1):
        chunk = record(i)
        raw += _palmdoc(chunk) if compression == 2 else chunk
        if len(raw) > MAX_UNCOMPRESSED:
            raise IntakeError("MOBI expands too large (decompression guard)")
    raw = bytes(raw[:text_len]) if text_len else bytes(raw)
    title, body = _html_text(raw)
    if title and "title" not in meta:
        meta["title"] = title
    if not body:
        raise IntakeError("no readable text in this MOBI")
    return _result("mobi", _meta(**meta), [{"title": "", "text": body}])


PARSERS = {"txt": parse_txt, "rtf": parse_rtf, "fb2": parse_fb2,
           "epub": parse_epub, "pdf": parse_pdf, "mobi": parse_mobi}


def parse(filename, data):
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise IntakeError("empty file")
    if len(data) > MAX_FILE:
        raise IntakeError(f"file too large (max {MAX_FILE // (1024*1024)} MB)")
    fmt = detect(filename, bytes(data))
    try:
        return PARSERS[fmt](bytes(data))
    except IntakeError:
        raise
    except Exception as e:  # malformed fuzz: honest error, never a crash
        raise IntakeError(f"corrupt {fmt.upper()} file: {type(e).__name__}") from e


# --- storage / room boundary -----------------------------------------
def _ensure(room):
    room.db.executescript("""
    CREATE TABLE IF NOT EXISTS intake_files(
      id TEXT PRIMARY KEY, room_id TEXT, target_kind TEXT, target_id TEXT,
      filename TEXT, format TEXT, sha256 TEXT, size INTEGER,
      metadata TEXT, sections TEXT, text TEXT, chars INTEGER,
      truncated INTEGER, created_by TEXT, created INTEGER,
      UNIQUE(room_id, target_kind, target_id, sha256));
    CREATE TABLE IF NOT EXISTS intake_sessions(
      id TEXT PRIMARY KEY, actor_id TEXT, room_id TEXT, target_kind TEXT,
      target_id TEXT, filename TEXT, size INTEGER, generation TEXT,
      created INTEGER);
    CREATE TABLE IF NOT EXISTS intake_chunks(
      session_id TEXT, idx INTEGER, data BLOB,
      PRIMARY KEY(session_id, idx));
    """)
    room.db.commit()


def _generation(rm):
    """Fence token: any boundary change mid-intake invalidates it."""
    return json.dumps([rm["id"], rm["visibility"], rm["e2ee"],
                       rm.get("key_version", 0), rm.get("key_pending", 0)])


def _target_room(room, actor, target_kind, target_id):
    """Resolve + authorize; returns the room row. Refuses E2EE/public."""
    if target_kind == "room":
        rm = room._room(target_id)
    elif target_kind == "task":
        row = room.db.execute("SELECT * FROM tasks WHERE id=?",
                              (target_id,)).fetchone()
        if not row:
            raise ValueError("unknown task/errand")
        rm = room._room(row["room_id"])
    elif target_kind == "workflow":
        from .workflow_files import _ensure as _wf_ensure
        _wf_ensure(room)
        row = room.db.execute("SELECT * FROM wf_jobs WHERE id=?",
                              (target_id,)).fetchone()
        if not row:
            raise ValueError("unknown workflow job")
        rm = room._room(row["room_id"])
    else:
        raise ValueError("target must be room, task or workflow")
    room._require_not_public(rm, "file intake")
    if rm["e2ee"]:
        raise PermissionError(
            "encrypted room: extracted text is plaintext and this "
            "server never holds the room key, so intake is refused "
            "here rather than leaking plaintext; drop it in a "
            "private non-encrypted room instead")
    room._require_active(actor, rm)
    room._require_member(actor, rm, write=True)
    return rm


def begin(room, actor, target_kind, target_id, filename, size):
    with room.lock:
        _ensure(room)
        room.db.execute("DELETE FROM intake_chunks WHERE session_id IN "
                        "(SELECT id FROM intake_sessions WHERE created<?)",
                        (int(time.time()) - SESSION_TTL,))
        room.db.execute("DELETE FROM intake_sessions WHERE created<?",
                        (int(time.time()) - SESSION_TTL,))
        if not isinstance(filename, str) or not filename.strip() \
                or len(filename) > 255:
            raise ValueError("filename required (max 255 chars)")
        filename = filename.replace("\\", "/").rsplit("/", 1)[-1]
        detect(filename, b"")  # extension gate before any bytes land
        if not isinstance(size, int) or size <= 0 or size > MAX_FILE:
            raise ValueError(f"file size must be 1..{MAX_FILE} bytes")
        rm = _target_room(room, actor, target_kind, target_id)
        sid = uuid.uuid4().hex
        room.db.execute(
            "INSERT INTO intake_sessions VALUES(?,?,?,?,?,?,?,?,?)",
            (sid, actor["id"], rm["id"], target_kind,
             target_id if target_kind != "room" else rm["id"],
             filename, size, _generation(rm), int(time.time())))
        room.db.commit()
        return {"session_id": sid, "chunk_size": CHUNK,
                "chunks": (size + CHUNK - 1) // CHUNK}


def _session(room, actor, session_id):
    _ensure(room)
    row = room.db.execute("SELECT * FROM intake_sessions WHERE id=?",
                          (session_id,)).fetchone()
    if not row:
        raise ValueError("unknown or expired intake session")
    s = dict(row)
    if s["actor_id"] != actor["id"]:
        raise PermissionError("intake session belongs to another member")
    if s["created"] < int(time.time()) - SESSION_TTL:
        raise ValueError("intake session expired; drop the file again")
    return s


def chunk(room, actor, session_id, idx, data_b64):
    with room.lock:
        s = _session(room, actor, session_id)
        total = (s["size"] + CHUNK - 1) // CHUNK
        if not isinstance(idx, int) or not 0 <= idx < total:
            raise ValueError("chunk index out of range")
        try:
            raw = base64.b64decode(data_b64 or "", validate=True)
        except Exception as e:
            raise ValueError("chunk must be base64") from e
        want = min(CHUNK, s["size"] - idx * CHUNK)
        if len(raw) != want:
            raise ValueError(f"chunk must be exactly {want} bytes")
        room.db.execute("INSERT OR REPLACE INTO intake_chunks VALUES(?,?,?)",
                        (session_id, idx, raw))
        room.db.commit()
        got = room.db.execute(
            "SELECT COUNT(*) FROM intake_chunks WHERE session_id=?",
            (session_id,)).fetchone()[0]
        return {"received": got, "chunks": total}


def cancel(room, actor, session_id):
    with room.lock:
        _session(room, actor, session_id)
        room.db.execute("DELETE FROM intake_chunks WHERE session_id=?",
                        (session_id,))
        room.db.execute("DELETE FROM intake_sessions WHERE id=?",
                        (session_id,))
        room.db.commit()
        return {"ok": True}


def _assemble(room, s):
    rows = room.db.execute(
        "SELECT idx,data FROM intake_chunks WHERE session_id=? ORDER BY idx",
        (s["id"],)).fetchall()
    total = (s["size"] + CHUNK - 1) // CHUNK
    if len(rows) != total or [r[0] for r in rows] != list(range(total)):
        raise ValueError("file incomplete; retry the missing chunks")
    data = b"".join(bytes(r[1]) for r in rows)
    if len(data) != s["size"]:
        raise ValueError("file size mismatch")
    return data


def preview(room, actor, session_id):
    """Parse without storing; the user sees metadata/text first."""
    with room.lock:
        s = _session(room, actor, session_id)
        rm = _target_room(room, actor, s["target_kind"], s["target_id"])
        if _generation(rm) != s["generation"]:
            raise PermissionError("room boundary changed during intake; "
                                  "drop the file again")
        data = _assemble(room, s)
        parsed = parse(s["filename"], data)
        return {"filename": s["filename"], "size": s["size"],
                "sha256": hashlib.sha256(data).hexdigest(),
                **{k: parsed[k] for k in
                   ("format", "metadata", "sections", "chars",
                    "truncated", "preview")}}


def commit(room, actor, session_id, sha256_expected=""):
    with room.lock:
        s = _session(room, actor, session_id)
        rm = _target_room(room, actor, s["target_kind"], s["target_id"])
        if _generation(rm) != s["generation"]:
            raise PermissionError("room boundary changed during intake; "
                                  "drop the file again")
        data = _assemble(room, s)
        sha = hashlib.sha256(data).hexdigest()
        if sha256_expected and sha256_expected != sha:
            raise ValueError("file changed since preview; preview again")
        parsed = parse(s["filename"], data)
        from .core import _scan
        _scan(s["filename"])
        existing = room.db.execute(
            "SELECT id FROM intake_files WHERE room_id=? AND "
            "target_kind=? AND target_id=? AND sha256=?",
            (rm["id"], s["target_kind"], s["target_id"], sha)).fetchone()
        if existing:
            cancel(room, actor, session_id)
            return {"file_id": existing[0], "duplicate": True,
                    "filename": s["filename"], "format": parsed["format"],
                    "chars": parsed["chars"]}
        fid = uuid.uuid4().hex[:16]
        room.db.execute(
            "INSERT INTO intake_files VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (fid, rm["id"], s["target_kind"], s["target_id"], s["filename"],
             parsed["format"], sha, s["size"],
             json.dumps(parsed["metadata"]), json.dumps(parsed["sections"]),
             parsed["text"], parsed["chars"], 1 if parsed["truncated"] else 0,
             actor["id"], int(time.time())))
        room.db.commit()
        cancel(room, actor, session_id)
        title = parsed["metadata"].get("title") or s["filename"]
        try:
            _scan(title)
        except ValueError:
            title = s["filename"]  # secret-like title never reaches the room
        room.post_message(
            actor, rm["id"],
            f"Attached {parsed['format'].upper()} file: {title} "
            f"({s['filename']}, {parsed['chars']} chars extracted, "
            f"intake {fid})", kind="note")
        room._audit(actor["id"], "intake_commit", s["filename"])
        return {"file_id": fid, "duplicate": False,
                "filename": s["filename"], "format": parsed["format"],
                "metadata": parsed["metadata"], "chars": parsed["chars"],
                "truncated": parsed["truncated"]}


def list_files(room, actor, target_kind, target_id):
    with room.lock:
        _ensure(room)
        rm = _target_room(room, actor, target_kind, target_id)
        tid = rm["id"] if target_kind == "room" else target_id
        rows = room.db.execute(
            "SELECT id,filename,format,sha256,size,metadata,sections,"
            "chars,truncated,created_by,created FROM intake_files "
            "WHERE room_id=? AND target_kind=? AND target_id=? "
            "ORDER BY created DESC LIMIT 100",
            (rm["id"], target_kind, tid)).fetchall()
        return [{**dict(r), "metadata": json.loads(r["metadata"]),
                 "sections": json.loads(r["sections"]),
                 "truncated": bool(r["truncated"])} for r in rows]


def get_file(room, actor, file_id, offset=0, limit=20000):
    with room.lock:
        _ensure(room)
        row = room.db.execute("SELECT * FROM intake_files WHERE id=?",
                              (file_id,)).fetchone()
        if not row:
            raise ValueError("unknown intake file")
        f = dict(row)
        _target_room(room, actor, f["target_kind"], f["target_id"])
        offset = max(0, int(offset or 0))
        limit = max(1, min(int(limit or 20000), 100_000))
        return {"file_id": f["id"], "filename": f["filename"],
                "format": f["format"], "metadata": json.loads(f["metadata"]),
                "sections": json.loads(f["sections"]),
                "chars": f["chars"], "truncated": bool(f["truncated"]),
                "offset": offset,
                "text": f["text"][offset:offset + limit],
                "more": offset + limit < len(f["text"])}
