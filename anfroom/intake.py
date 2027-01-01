"""Drag-and-drop file intake: books, documents, archives, audio, images.

Stdlib only, original parsers (no new dependency, no copied code).
Files arrive as base64 chunks over the existing JSON API, so the
HTTP surface stays JSON-only (multipart/unknown routes still
refused, pinned by tests/test_import_security.py). Extracted text
and the original bytes are stored only in private, non-E2EE rooms:
audio plays, images/CBZ pages view, and every original downloads
back in ranged base64 chunks (offset/limit) with its content type,
all behind the same membership/boundary fence. An E2EE room stores
ciphertext only and this server never holds the room key, so
plaintext intake into one is refused honestly instead of leaking.
Public rooms are refused the same way workflow jobs are.

Every parser is bounded: file size, decompressed size, zip entry
count/ratio, XML entity refusal, extracted-text cap. DRM is
refused, never bypassed; a scanned PDF with no text layer fails
honestly (there is no OCR in this app to pretend with).
"""
import base64, hashlib, html, io, json, posixpath, re, struct, time
import urllib.parse, uuid, zipfile, zlib
from html.parser import HTMLParser
from xml.etree import ElementTree

MAX_FILE = 25 * 1024 * 1024
MAX_TEXT = 2_000_000
MAX_SECTIONS = 500
MAX_ZIP_ENTRIES = 2_000
MAX_UNCOMPRESSED = 64 * 1024 * 1024
CHUNK = 256 * 1024
SESSION_TTL = 3600
MAX_SESSIONS_PER_ACTOR = 8
MAX_INFLIGHT_BYTES = 100 * 1024 * 1024   # declared, per actor
MAX_FILES_PER_TARGET = 200
MAX_ROOM_BYTES = 512 * 1024 * 1024       # committed originals, per room
MAX_ROOM_TEXT = 100_000_000              # committed extracted chars, per room
MAX_GLOBAL_BYTES = 2 * 1024 * 1024 * 1024  # committed originals, all rooms
MAX_GLOBAL_TEXT = 400_000_000            # committed extracted chars, all rooms
MAX_PNG_TEXT = 64 * 1024                 # per PNG text chunk, decompressed
AUDIO_FORMATS = ("mp3", "m4a", "m4b", "ogg", "opus", "wav", "flac")
IMAGE_FORMATS = ("jpg", "png", "webp")
CONTENT_TYPES = {
    "mp3": "audio/mpeg", "m4a": "audio/mp4", "m4b": "audio/mp4",
    "ogg": "audio/ogg", "opus": "audio/opus", "wav": "audio/wav",
    "flac": "audio/flac", "jpg": "image/jpeg", "png": "image/png",
    "webp": "image/webp", "djvu": "image/vnd.djvu",
    "cbz": "application/vnd.comicbook+zip", "pdf": "application/pdf",
    "epub": "application/epub+zip", "zip": "application/zip",
    "txt": "text/plain; charset=utf-8",
    # html/md/docx/odt/mobi/rtf/fb2 download as octet-stream: an
    # original must never render as same-origin markup when opened.
}


def _content_type(fmt):
    return CONTENT_TYPES.get(fmt, "application/octet-stream")


def _original_label(fmt, kept, preview=False):
    """Honest labelling, shown before Attach and on the attached row."""
    if not kept:
        return ("Metadata only \u2014 original not kept, not "
                "playable/viewable")
    verb = "will be kept" if preview else "kept"
    if fmt in AUDIO_FORMATS:
        return f"Original {verb} \u2014 playable in this room"
    if fmt in IMAGE_FORMATS or fmt == "cbz":
        return f"Original {verb} \u2014 viewable in this room"
    if fmt == "djvu":
        return (f"Original {verb} \u2014 downloadable "
                "(no built-in DjVu viewer)")
    return f"Original {verb} \u2014 downloadable from this room"
_PARSE_CACHE = {}  # (session_id, sha256) -> parsed; bounded, preview->commit
FORMATS = ("pdf", "mobi", "azw3", "txt", "epub", "rtf", "fb2",
           "docx", "odt", "html", "md", "cbz", "djvu", "zip",
           "mp3", "m4a", "m4b", "ogg", "opus", "wav", "flac",
           "jpg", "png", "webp")
_EXT = {"." + f: f for f in FORMATS}
_EXT[".prc"] = "mobi"; _EXT[".azw"] = "mobi"; _EXT[".text"] = "txt"
_EXT[".jpeg"] = "jpg"; _EXT[".htm"] = "html"; _EXT[".markdown"] = "md"


class IntakeError(ValueError):
    pass


def _clean(text, limit=MAX_TEXT):
    # Lone surrogates (RTF/PDF/EPUB numeric refs) crash SQLite inserts;
    # valid pairs are combined by parsers, leftovers become U+FFFD.
    if text and any(0xD800 <= ord(c) <= 0xDFFF for c in text):
        text = text.encode("utf-16", "surrogatepass").decode(
            "utf-16", "replace")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:limit], len(text) > limit


def _meta(**kw):
    return {k: _clean(str(v), 500)[0] for k, v in kw.items() if v}


def _result(fmt, metadata, sections, cut=False):
    kept = [s for s in sections if s.get("text", "").strip()]
    cut = cut or len(kept) > MAX_SECTIONS
    sections = kept[:MAX_SECTIONS]
    full = "\n\n".join(
        (s["title"] + "\n" + s["text"]) if s.get("title") else s["text"]
        for s in sections)
    full, truncated = _clean(full)
    truncated = truncated or cut
    if not full:
        raise IntakeError(f"no readable text found in this {fmt.upper()} file")
    return {"format": fmt, "metadata": metadata,
            "sections": [{"title": _clean(s.get("title", ""), 300)[0],
                          "chars": len(s["text"])} for s in sections],
            "text": full, "chars": len(full), "truncated": truncated,
            "preview": full[:1200]}


PARKED = (".cbr", ".cb7", ".chm", ".xps", ".oxps", ".lit", ".pdb",
          ".doc", ".kfx", ".azw4")  # .fb2.zip is a ZIP of FB2: supported

def _magic_fmt(data, ext_fmt=None):
    """Strong magic bytes win over a wrong/missing extension (DOCX or
    CBZ named .zip, PDF named .txt). Aliases keep their label: an
    .azw3 stays azw3, an .m4a with an M4B brand stays m4a."""
    # Upload allowlist (five-hole audit): executable magic is refused
    # whatever the extension claims -- a disguised binary named .txt
    # or .pdf never reaches a parser or the originals store.
    if data[:2] == b"MZ" or data[:4] == b"\x7fELF" or data[:4] in (
            b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe",
            b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"):
        raise IntakeError(
            "executable file refused; uploads are an allowlist of "
            "book/document/audio/image formats, by content not name")
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise IntakeError("legacy/encrypted Office file (OLE) refused; "
                          "save as DOCX/ODT without a password")
    if data[:2] == b"PK":
        return _detect_zip_kind(data)
    if data[:5] == b"{\\rtf":
        return "rtf"
    if data[60:68] == b"BOOKMOBI":
        return ext_fmt if ext_fmt in ("mobi", "azw3") else "mobi"
    if data[:8] == b"AT&TFORM":
        return "djvu"
    if data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3",
                                          b"\xff\xf2"):
        return "mp3"
    if data[:4] == b"fLaC":
        return "flac"
    if data[:4] == b"OggS":
        if ext_fmt in ("ogg", "opus"):
            return ext_fmt
        return "opus" if b"OpusHead" in data[:4096] else "ogg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        if ext_fmt in ("m4a", "m4b"):
            return ext_fmt
        brand = data[8:12]
        return "m4b" if brand in (b"M4B ", b"M4P ") else "m4a"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    return None


def detect(filename, data):
    name = (filename or "").lower()
    for ext in PARKED:
        if name.endswith(ext):
            raise IntakeError(
                f"{ext} is not supported yet (parked); convert to "
                "EPUB/PDF/DOCX or drop the original supported format")
    ext_fmt = next((fmt for ext, fmt in _EXT.items()
                    if name.endswith(ext)), None)
    if not data:
        if ext_fmt:
            return ext_fmt
        raise IntakeError(
            "unsupported file type; drop PDF, MOBI/AZW3, EPUB, TXT, "
            "RTF, FB2, DOCX, ODT, HTML, Markdown, CBZ, DjVu, ZIP, "
            "MP3/M4A/M4B/OGG/Opus/WAV/FLAC or JPG/PNG/WebP")
    magic = _magic_fmt(bytes(data), ext_fmt)
    if magic:
        return magic
    if ext_fmt:
        return ext_fmt
    head = data[:4096].decode("utf-8", "replace").lstrip().lower()
    if head.startswith(("<!doctype html", "<html")):
        return "html"
    if "fictionbook" in head:
        return "fb2"
    # Extensionless plain text (share-sheet TXT/Markdown) reads as TXT.
    if "." not in name.rsplit("/", 1)[-1]:
        sample = bytes(data[:8192])
        printable = sum(1 for b in sample
                        if b in (9, 10, 13) or b >= 32)
        if sample and b"\x00" not in sample \
                and printable / len(sample) > 0.95:
            return "txt"
    raise IntakeError(
        "unsupported file type; drop PDF, MOBI/AZW3, EPUB, TXT, RTF, "
        "FB2, DOCX, ODT, HTML, Markdown, CBZ, DjVu, ZIP, "
        "MP3/M4A/M4B/OGG/Opus/WAV/FLAC or JPG/PNG/WebP")


def _detect_zip_kind(data):
    """PK magic is shared: classify by container contents."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        names = [i.filename for i in zf.infolist()]
    except zipfile.BadZipFile:
        return "zip"  # parser gives the honest corrupt error
    name_set = set(names)
    if "META-INF/container.xml" in name_set:
        return "epub"
    if "word/document.xml" in name_set:
        return "docx"
    if "content.xml" in name_set and "mimetype" in name_set:
        return "odt"
    docs = [n for n in names if not n.endswith("/")]
    imgs = [n for n in docs if n.lower().endswith(_IMG_EXT_SNIFF)]
    if docs and len(imgs) == len(docs):
        return "cbz"
    return "zip"



_IMG_EXT_SNIFF = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")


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
        sample = data[:4000]
        odd0 = sum(1 for i in range(1, len(sample), 2) if sample[i] == 0)
        even0 = sum(1 for i in range(0, len(sample), 2) if sample[i] == 0)
        half = max(1, len(sample) // 2)
        if len(sample) >= 4 and (odd0 > half * 0.6) != (even0 > half * 0.6):
            enc = "utf-16-le" if odd0 > even0 else "utf-16-be"
            try:
                text = data.decode(enc)
            except UnicodeDecodeError as e:
                raise IntakeError("corrupt text encoding") from e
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
_RTF_CTRL = re.compile(r"\\([a-zA-Z]+)(-?\d+)? ?|\\'(..)|\\(.)", re.S)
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
    info_depth = 0    # stack depth of the \info group, 0=outside
    high = None       # pending high surrogate from \uN
    buf = []
    i, n = 0, len(src)
    ucskip = 1        # fallback chars to skip after \uN
    pending_skip = 0
    while i < n:
        ch = src[i]
        if ch == "{":
            stack.append((skip, info_key, info_depth)); i += 1; continue
        if ch == "}":
            if info_key and buf:
                meta[info_key] = "".join(buf).strip(); buf = []
            if stack:
                skip, info_key, info_depth = stack.pop()
            i += 1; continue
        if ch == "\\":
            m = _RTF_CTRL.match(src, i)  # pos, never src[i:] (quadratic)
            if not m:
                i += 1; continue
            word, arg, hexv, sym = m.groups()
            i = m.end()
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
            if word == "info" and not skip:
                info_depth = len(stack); continue
            if word in ("title", "author") and not skip and info_depth \
                    and len(stack) >= info_depth:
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
                sink = buf if info_key else out
                if high is not None and 0xDC00 <= code <= 0xDFFF:
                    sink.append(chr(0x10000 + ((high - 0xD800) << 10)
                                    + code - 0xDC00)); high = None
                elif 0xD800 <= code <= 0xDBFF:
                    if high is not None:
                        sink.append("\ufffd")
                    high = code
                else:
                    if high is not None:
                        sink.append("\ufffd"); high = None
                    if 0 <= code <= 0x10FFFF and not 0xDC00 <= code <= 0xDFFF:
                        sink.append(chr(code))
                    elif 0xDC00 <= code <= 0xDFFF:
                        sink.append("\ufffd")
                pending_skip = ucskip
            continue
        if pending_skip and ch not in "{}":
            pending_skip -= 1; i += 1; continue
        if not skip and ch not in "\r\n":
            (buf if info_key else out).append(ch)
        i += 1
    if high is not None:
        out.append("\ufffd")
    text = "".join(out)
    paras = [p.strip() for p in text.split("\n\n") if p.strip()]
    return _result("rtf", _meta(**meta),
                   [{"title": "", "text": "\n\n".join(paras)}])


# --- XML helpers (FB2 / EPUB) ---------------------------------------
def _xml(data, what):
    # Whole-document scan: a windowed check is bypassed by padding a
    # comment before the DOCTYPE (probe: 70 KB pad expanded entities).
    low = data.lower()
    if b"<!doctype" in low or b"<!entity" in low:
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
    def walk(sec):
        stitle, paras = "", []
        for el in sec:
            ln = _local(el.tag)
            if ln == "title" and not stitle:
                stitle = " ".join(el.itertext()).strip()
            elif ln in ("p", "subtitle", "text-author", "v"):
                t = " ".join(el.itertext()).strip()
                if t and t != stitle:
                    paras.append(t)
            elif ln == "stanza":
                for v in el:
                    if _local(v.tag) == "v":
                        t = " ".join(v.itertext()).strip()
                        if t:
                            paras.append(t)
        if paras or stitle:
            sections.append({"title": stitle, "text": "\n\n".join(paras)})
        for el in sec:
            if _local(el.tag) == "section":
                walk(el)
    for body in root.iter():
        if _local(body.tag) != "body":
            continue
        for sec in body:
            if _local(sec.tag) == "section":
                walk(sec)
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
    body, truncated = _clean("".join(p.out))
    return p.title.strip(), body, truncated


def _zip_guarded(data, what, allow_encrypted=False):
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
        if i.flag_bits & 0x1 and not allow_encrypted:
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


_FONT_EXT = (".ttf", ".otf", ".woff", ".woff2", ".dfont", ".ttc")
_FONT_ALGO = ("http://www.idpf.org/2008/embedding",
              "http://ns.adobe.com/pdf/enc#RC")
def _epub_encryption_guard(zf):
    """Refuse real content encryption; font obfuscation (IDPF/Adobe
    embedding of font files only) is not DRM on the book text."""
    try:
        root = _xml(_zip_read(zf, "META-INF/encryption.xml", 1 << 20),
                    "EPUB encryption")
    except IntakeError as e:
        raise IntakeError("EPUB is DRM/encrypted; refused, "
                          "not bypassed") from e
    for el in root.iter():
        if _local(el.tag) != "EncryptedData":
            continue
        algo = uri = ""
        for sub in el.iter():
            if _local(sub.tag) == "EncryptionMethod":
                algo = sub.get("Algorithm", "")
            elif _local(sub.tag) == "CipherReference":
                uri = urllib.parse.unquote(sub.get("URI", ""))
        if algo in _FONT_ALGO and uri.lower().endswith(_FONT_EXT):
            continue
        raise IntakeError("EPUB is DRM/encrypted; refused, not bypassed")


def parse_epub(data):
    zf = _zip_guarded(data, "EPUB")
    names = {i.filename for i in zf.infolist()}
    if "META-INF/encryption.xml" in names:
        _epub_encryption_guard(zf)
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
    sections, budget, seen_paths = [], MAX_UNCOMPRESSED, set()
    cut = len(spine) > MAX_SECTIONS
    for idref in spine[:MAX_SECTIONS]:
        href = manifest.get(idref, "")
        href = urllib.parse.unquote(
            html.unescape(href).split("#")[0].split("?")[0])
        if not href:
            continue
        # Zip lookup only, never the filesystem: normalize ../ and ./
        # against the OPF folder, then require an exact entry name.
        path = posixpath.normpath(posixpath.join(base, href))
        if path not in names:
            path = posixpath.normpath(href)
        if path not in names or path in seen_paths:
            continue
        seen_paths.add(path)
        # Per-entry cap is the remaining total budget, so one large
        # chapter inside a legal book is split by the text cap in
        # _result (truncated flag), not refused outright.
        raw = _zip_read(zf, path, budget)
        budget -= len(raw)
        title, body, cut_body = _html_text(raw)
        cut = cut or cut_body
        if body:
            sections.append({"title": title, "text": body})
    if not sections:
        raise IntakeError("EPUB spine has no readable text")
    return _result("epub", _meta(**meta), sections, cut=cut)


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
    # /Encrypt counts only where it means encryption: the trailer
    # dict or an xref-stream dict. Book text mentioning it is fine.
    # (An /Encrypt hidden in a compressed object stream is missed;
    # such a file then usually fails honestly with no text layer.)
    for m in re.finditer(rb"trailer\s*<<(.*?)>>\s*startxref", data, re.S):
        if b"/Encrypt" in m.group(1):
            raise IntakeError("PDF is encrypted/DRM; refused, not bypassed")
    for m in re.finditer(rb"<<[^>]{0,2000}?/Type\s*/XRef\b[^>]{0,2000}?>>",
                         data, re.S):
        if b"/Encrypt" in m.group(0):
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
                rb"|\[(?:[^\[\]]|\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]+>)*\]\s*TJ"
                rb"|<([0-9A-Fa-f\s]+)>\s*Tj"
                rb"|(-?[\d.]+)\s+(-?[\d.]+)\s+T[dD]"
                rb"|\bT\*", raw):
            tok = tm.group(0)
            if tok.endswith(b"T*") or re.search(rb"T[dD]$", tok):
                chunks.append("\n"); continue
            parts = re.findall(
                rb"\((?:\\.|[^\\()])*\)|<([0-9A-Fa-f\s]+)>", tok)
            if parts:
                line = ""
                for whole in re.finditer(
                        rb"\((?:\\.|[^\\()])*\)|<([0-9A-Fa-f\s]+)>", tok):
                    if whole.group(1) is not None:
                        hexs = re.sub(rb"\s", b"", whole.group(1))
                        if len(hexs) % 2:
                            hexs += b"0"
                        line += _pdf_decode_text(bytes.fromhex(
                            hexs.decode()))
                    else:
                        line += _pdf_decode_text(
                            _pdf_string(whole.group(0)[1:-1]))
                chunks.append(line + " ")
            elif tm.group(1):
                hexs = re.sub(rb"\s", b"", tm.group(1))
                if len(hexs) % 2:
                    hexs += b"0"
                chunks.append(_pdf_decode_text(bytes.fromhex(
                    hexs.decode())) + " ")
        chunks.append("\n\n")
    text, cut = _clean("".join(chunks))
    if len(text) < 20:
        raise IntakeError("no text layer in this PDF (scanned image?); "
                          "OCR is not available in this app, so nothing "
                          "was attached rather than attaching blanks")
    if pages:
        meta["pages"] = str(pages)
    paras = [p.strip() for p in text.split("\n\n") if p.strip()]
    return _result("pdf", _meta(**meta),
                   [{"title": "", "text": "\n\n".join(paras)}], cut=cut)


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


def parse_mobi(data, fmt="mobi"):
    if len(data) < 78 or data[60:68] != b"BOOKMOBI":
        raise IntakeError("not a MOBI book")
    nrec = struct.unpack(">H", data[76:78])[0]
    if not nrec or 78 + nrec * 8 > len(data):
        raise IntakeError("corrupt MOBI record table")
    offsets = [struct.unpack(">I", data[78 + i * 8:82 + i * 8])[0]
               for i in range(nrec)]
    if any(o > len(data) for o in offsets) or \
            offsets != sorted(offsets):
        raise IntakeError("corrupt MOBI record offsets")
    offsets = offsets + [len(data)]
    def record(i):
        return data[offsets[i]:offsets[i + 1]]
    rec0 = record(0)
    if len(rec0) < 16:
        raise IntakeError("corrupt MOBI header")
    compression, _unused, text_len, rec_count = struct.unpack(
        ">HHIH", rec0[:10])
    encryption = struct.unpack(">H", rec0[12:14])[0]
    if encryption:
        raise IntakeError("MOBI/AZW3 is DRM/encrypted; refused, "
                          "not bypassed")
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
    title, body, cut = _html_text(raw)
    if title and "title" not in meta:
        meta["title"] = title
    if not body:
        raise IntakeError("no readable text in this MOBI")
    return _result(fmt, _meta(**meta), [{"title": "", "text": body}],
                   cut=cut)


# --- documents: DOCX / ODT / HTML / Markdown -------------------------
def _decode_text(data):
    for bom, enc in ((b"\xef\xbb\xbf", "utf-8-sig"),
                     (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(bom):
            return data.decode(enc, "replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252")


def _sections_from_blocks(blocks):
    """blocks: (is_heading, text) -> sections split at headings."""
    sections, title, paras = [], "", []
    for heading, text in blocks:
        text = text.strip()
        if not text:
            continue
        if heading:
            if paras or title:
                sections.append({"title": title,
                                 "text": "\n\n".join(paras)})
            title, paras = text, []
        else:
            paras.append(text)
    if paras or title:
        sections.append({"title": title, "text": "\n\n".join(paras)})
    return sections


def parse_docx(data):
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise IntakeError("legacy/encrypted Office file (OLE) refused; "
                          "save as DOCX without a password")
    zf = _zip_guarded(data, "DOCX")
    names = {i.filename for i in zf.infolist()}
    if "word/document.xml" not in names:
        raise IntakeError("not a DOCX file (no word/document.xml)")
    meta = {}
    if "docProps/core.xml" in names:
        core = _xml(_zip_read(zf, "docProps/core.xml", 1 << 20),
                    "DOCX core properties")
        for key, tag in (("title", "title"), ("author", "creator"),
                         ("language", "language")):
            val = _find_text(core, tag)
            if val:
                meta[key] = val
    if "docProps/app.xml" in names:
        app = _xml(_zip_read(zf, "docProps/app.xml", 1 << 20),
                   "DOCX app properties")
        for key, tag in (("pages", "Pages"), ("words", "Words")):
            val = _find_text(app, tag)
            if val.isdigit() and int(val) > 0:
                meta[key] = val
    root = _xml(_zip_read(zf, "word/document.xml"), "DOCX document")
    blocks = []
    for p in root.iter():
        if _local(p.tag) != "p":
            continue
        style, parts = "", []
        for el in p.iter():
            ln = _local(el.tag)
            if ln == "pStyle":
                style = el.get(
                    "{http://schemas.openxmlformats.org/wordprocessingml/"
                    "2006/main}val", "") or el.get("val", "")
            elif ln == "t" and el.text:
                parts.append(el.text)
            elif ln == "tab":
                parts.append("\t")
            elif ln in ("br", "cr"):
                parts.append("\n")
        text = "".join(parts).strip()
        if text:
            blocks.append((style.lower().startswith(
                ("heading", "title")), text))
    sections = _sections_from_blocks(blocks)
    if "word/footnotes.xml" in names:
        notes = _xml(_zip_read(zf, "word/footnotes.xml", 4 << 20),
                     "DOCX footnotes")
        texts = ["".join(t.text or "" for t in fn.iter()
                         if _local(t.tag) == "t").strip()
                 for fn in notes if _local(fn.tag) == "footnote"]
        texts = [t for t in texts if t]
        if texts:
            sections.append({"title": "Footnotes",
                             "text": "\n\n".join(texts)})
    if not sections:
        raise IntakeError("no readable text in this DOCX")
    return _result("docx", _meta(**meta), sections)


def parse_odt(data):
    zf = _zip_guarded(data, "ODT")
    names = {i.filename for i in zf.infolist()}
    if "content.xml" not in names:
        raise IntakeError("not an ODT file (no content.xml)")
    if "META-INF/manifest.xml" in names:
        manifest = _zip_read(zf, "META-INF/manifest.xml", 1 << 20)
        if b"encryption-data" in manifest.lower():
            raise IntakeError("ODT is encrypted/DRM; refused, "
                              "not bypassed")
    meta = {}
    if "meta.xml" in names:
        mroot = _xml(_zip_read(zf, "meta.xml", 1 << 20), "ODT metadata")
        for key, tag in (("title", "title"), ("author", "creator"),
                         ("pages", "page-count"), ("words", "word-count")):
            val = _find_text(mroot, tag)
            if val:
                meta[key] = val
    root = _xml(_zip_read(zf, "content.xml"), "ODT content")
    blocks = []
    for el in root.iter():
        ln = _local(el.tag)
        if ln in ("h", "p"):
            # Only top-level-ish blocks: nested p inside list items are
            # still their own block; itertext covers spans/links.
            text = " ".join("".join(el.itertext()).split())
            if text:
                blocks.append((ln == "h", text))
    sections = _sections_from_blocks(blocks)
    if not sections:
        raise IntakeError("no readable text in this ODT")
    return _result("odt", _meta(**meta), sections)


class _DocHTML(HTMLParser):
    BLOCK = {"p", "div", "section", "article", "li", "tr", "blockquote",
             "h3", "h4", "h5", "h6", "br", "pre", "td"}
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.meta, self.skip = [], {}, 0
        self._buf, self._heading, self._in_title = [], False, False
        self.title = ""
    def _flush(self):
        text = " ".join("".join(self._buf).split())
        if text:
            self.blocks.append((self._heading, text))
        self._buf = []
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            key = (a.get("name") or a.get("property") or "").lower()
            if key in ("author", "description", "og:title") \
                    and a.get("content"):
                self.meta.setdefault(
                    "title" if key == "og:title" else key,
                    a["content"].strip())
        if tag in ("script", "style", "nav", "noscript", "svg"):
            self.skip += 1
            return
        if tag == "title":
            self._in_title = True
        elif tag in ("h1", "h2"):
            self._flush(); self._heading = True
        elif tag in self.BLOCK:
            self._flush()
        elif tag == "img" and a.get("alt"):
            self._buf.append(" " + a["alt"] + " ")
    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "noscript", "svg"):
            if self.skip:
                self.skip -= 1
            return
        if tag == "title":
            self._in_title = False
        elif tag in ("h1", "h2"):
            self._flush(); self._heading = False
        elif tag in self.BLOCK:
            self._flush()
    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip:
            self._buf.append(data)


def parse_html(data):
    text = _decode_text(data)
    if "<" not in text:
        raise IntakeError("not an HTML file")
    p = _DocHTML()
    try:
        p.feed(text)
    except Exception:
        pass
    p._flush()
    sections = _sections_from_blocks(p.blocks)
    if not sections:
        raise IntakeError("no readable text in this HTML file")
    meta = dict(p.meta)
    if p.title.strip():
        meta.setdefault("title", p.title.strip())
    return _result("html", _meta(**meta), sections)


def parse_md(data):
    text = _decode_text(data)
    meta, blocks, para = {}, [], []
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for i, line in enumerate(lines[1:], 1):
            if line.strip() in ("---", "..."):
                lines = lines[i + 1:]
                break
            m = re.match(r"(title|author)\s*:\s*(.+)", line, re.I)
            if m:
                meta[m.group(1).lower()] = m.group(2).strip(" \"'")
    def flush():
        if para:
            blocks.append((False, " ".join(para))); para.clear()
    in_fence = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            flush(); in_fence = not in_fence; continue
        if in_fence:
            if stripped:
                blocks.append((False, stripped))
            continue
        m = re.match(r"#{1,2}\s+(.*)", stripped)
        if m:
            flush(); blocks.append((True, _md_inline(m.group(1))))
            if "title" not in meta and stripped.startswith("# "):
                meta["title"] = _md_inline(m.group(1))
            continue
        if not stripped or re.fullmatch(r"([-*_]\s*){3,}", stripped):
            flush(); continue
        stripped = re.sub(r"^>\s?", "", stripped)
        stripped = re.sub(r"^([-*+]|\d+[.)])\s+", "", stripped)
        para.append(_md_inline(stripped))
    flush()
    sections = _sections_from_blocks(blocks)
    if not sections:
        raise IntakeError("no readable text in this Markdown file")
    return _result("md", _meta(**meta), sections)


def _md_inline(text):
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"(\*\*|__|~~|`|\*)", "", text).strip()


# --- images / CBZ / DjVu ---------------------------------------------
def _image_dims(data):
    """(kind, width, height) from headers only, or (kind, 0, 0)."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return "png", w, h
    if data[:3] == b"\xff\xd8\xff":
        i = 2
        while i + 4 <= len(data):
            if data[i] != 0xFF:
                break
            marker, size = data[i + 1], struct.unpack(
                ">H", data[i + 2:i + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2) and size >= 7:
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return "jpg", w, h
            if size < 2:
                break
            i += 2 + size
        return "jpg", 0, 0
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 21:
        kind = data[12:16]
        if kind == b"VP8X" and len(data) >= 30:
            w = int.from_bytes(data[24:27], "little") + 1
            h = int.from_bytes(data[27:30], "little") + 1
            return "webp", w, h
        if kind == b"VP8L" and len(data) >= 25:
            bits = int.from_bytes(data[21:25], "little")
            return "webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if kind == b"VP8 " and len(data) >= 30:
            w = struct.unpack("<H", data[26:28])[0] & 0x3FFF
            h = struct.unpack("<H", data[28:30])[0] & 0x3FFF
            return "webp", w, h
        return "webp", 0, 0
    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        w, h = struct.unpack("<HH", data[6:10])
        return "gif", w, h
    return "", 0, 0


def _png_text(data):
    """PNG text metadata, hard-capped: decompressobj with an output
    cap (zlib.decompress(bufsize=) is not a cap -- a 29 KB PNG once
    expanded to 30M chars). Per-chunk, per-entry and total caps."""
    meta, i, total = {}, 8, 0
    while i + 12 <= len(data) and len(meta) < 32 \
            and total < 2 * MAX_PNG_TEXT:
        size = struct.unpack(">I", data[i:i + 4])[0]
        kind = data[i + 4:i + 8]
        body = data[i + 8:i + 8 + min(size, MAX_PNG_TEXT + 512)]
        key = value = None
        if kind == b"tEXt" and b"\x00" in body:
            k, v = body.split(b"\x00", 1)
            key, value = k, v[:MAX_PNG_TEXT].decode("latin1", "replace")
        elif kind == b"zTXt" and b"\x00" in body:
            k, rest = body.split(b"\x00", 1)
            if rest and rest[0] == 0:  # compression method 0 = zlib
                try:
                    raw = zlib.decompressobj().decompress(
                        rest[1:], MAX_PNG_TEXT)
                    key, value = k, raw.decode("latin1", "replace")
                except zlib.error:
                    pass
        elif kind == b"iTXt" and b"\x00" in body:
            k, rest = body.split(b"\x00", 1)
            # rest: compression flag, method, language\0, translated\0, text
            if len(rest) >= 2:
                parts = rest[2:].split(b"\x00", 2)
                if len(parts) == 3:
                    raw = parts[2]
                    if rest[0]:  # compressed iTXt: same output cap
                        try:
                            raw = zlib.decompressobj().decompress(
                                raw, MAX_PNG_TEXT)
                        except zlib.error:
                            raw = b""
                    key, value = k, raw[:MAX_PNG_TEXT].decode(
                        "utf-8", "replace")
        if key is not None and value:
            meta[key[:128].decode("latin1", "replace").lower()] = value
            total += len(value)
        if kind == b"IEND" or size > len(data):
            break
        i += 12 + size
    return meta


def _jpeg_exif(data):
    meta, i = {}, 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            break
        marker, size = data[i + 1], struct.unpack(
            ">H", data[i + 2:i + 4])[0]
        seg = data[i + 4:i + 2 + size]
        if marker == 0xE1 and seg[:6] == b"Exif\x00\x00":
            tiff = seg[6:]
            try:
                endian = "<" if tiff[:2] == b"II" else ">"
                ifd = struct.unpack(endian + "I", tiff[4:8])[0]
                count = struct.unpack(
                    endian + "H", tiff[ifd:ifd + 2])[0]
                tags = {0x010F: "make", 0x0110: "model",
                        0x0132: "datetime", 0x013B: "author",
                        0x010E: "description"}
                for n in range(min(count, 64)):
                    at = ifd + 2 + n * 12
                    tag, typ, num = struct.unpack(
                        endian + "HHI", tiff[at:at + 8])
                    if tag in tags and typ == 2 and num > 1:
                        raw = tiff[at + 8:at + 12] if num <= 4 else \
                            tiff[struct.unpack(
                                endian + "I", tiff[at + 8:at + 12])[0]:
                                struct.unpack(
                                    endian + "I",
                                    tiff[at + 8:at + 12])[0] + num]
                        val = raw.split(b"\x00")[0].decode(
                            "utf-8", "replace").strip()
                        if val:
                            meta[tags[tag]] = val
            except (struct.error, IndexError):
                pass
        if marker == 0xDA or size < 2:
            break
        i += 2 + size
    return meta


def parse_image(data, fmt):
    kind, w, h = _image_dims(data)
    if kind != fmt or not w or not h:
        raise IntakeError(f"corrupt or unsupported {fmt.upper()} image")
    meta = {"dimensions": f"{w}x{h}", "width": str(w), "height": str(h),
            "ocr": "not available in this app; no text was extracted "
                   "from the image itself"}
    if fmt == "png":
        for k, v in _png_text(data).items():
            meta.setdefault(
                {"title": "title", "author": "author",
                 "description": "description"}.get(k, k), v)
    elif fmt == "jpg":
        meta.update(_jpeg_exif(data))
    lines = [f"{fmt.upper()} image, {w} x {h} pixels."]
    for key in ("title", "author", "description", "make", "model",
                "datetime"):
        if meta.get(key):
            lines.append(f"{key.capitalize()}: {meta[key]}")
    lines.append("OCR is not available in this app, so no text was "
                 "extracted from the image itself; dimensions and "
                 "embedded metadata are the preview.")
    return _result(fmt, _meta(**meta),
                   [{"title": "", "text": "\n".join(lines)}])


_IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
def _cbz_pages(zf):
    pages = [i for i in zf.infolist()
             if not i.is_dir()
             and i.filename.lower().endswith(_IMG_EXT)
             and "__MACOSX" not in i.filename]
    def natural(name):
        return [int(t) if t.isdigit() else t.lower()
                for t in re.split(r"(\d+)", name)]
    pages.sort(key=lambda i: natural(i.filename))
    return pages


def parse_cbz(data):
    zf = _zip_guarded(data, "CBZ")
    pages = _cbz_pages(zf)
    if not pages:
        raise IntakeError("CBZ has no page images")
    lines, kinds, first = [], set(), ""
    for n, info in enumerate(pages[:MAX_SECTIONS], 1):
        with zf.open(info) as fh:
            head = fh.read(1 << 20)
        kind, w, h = _image_dims(head)
        kinds.add(kind or info.filename.rsplit(".", 1)[-1].lower())
        dims = f"{w}x{h}" if w and h else "unknown size"
        if n == 1:
            first = dims
        lines.append(f"Page {n}: {info.filename.rsplit('/', 1)[-1]} "
                      f"({dims}, {info.file_size} bytes)")
    meta = {"pages": str(len(pages)), "page_formats": ", ".join(
        sorted(kinds)), "first_page": first,
        "ocr": "not available; page inventory only"}
    text = (f"CBZ comic, {len(pages)} pages. OCR is not available "
            "in this app; the page inventory is the preview and the "
            "pages themselves view in the room.\n\n"
            + "\n".join(lines))
    return _result("cbz", _meta(**meta),
                   [{"title": "Pages", "text": text}],
                   cut=len(pages) > MAX_SECTIONS)


def parse_djvu(data):
    if data[:4] != b"AT&T" or data[4:8] != b"FORM":
        raise IntakeError("not a DjVu file")
    pages, texts, compressed_text = [], [], False
    def walk(start, end, depth=0):
        nonlocal compressed_text
        i = start
        while i + 8 <= end and depth < 8:
            cid = data[i:i + 4]
            size = struct.unpack(">I", data[i + 4:i + 8])[0]
            body = i + 8
            if body + size > len(data) + 1:
                break
            if cid == b"FORM":
                walk(body + 4, min(body + size, len(data)), depth + 1)
            elif cid == b"INFO" and size >= 4:
                w, h = struct.unpack(">HH", data[body:body + 4])
                dpi = struct.unpack(">H", data[body + 6:body + 8])[0] \
                    if size >= 8 else 0
                pages.append((w, h, dpi))
            elif cid == b"DIRM" and size >= 3:
                count = struct.unpack(">H", data[body + 1:body + 3])[0]
                pages.append(("dir", count, 0))
            elif cid == b"TXTa" and size >= 3:
                tlen = int.from_bytes(data[body:body + 3], "big")
                texts.append(data[body + 3:body + 3 + tlen].decode(
                    "utf-8", "replace"))
            elif cid == b"TXTz":
                compressed_text = True
            i = body + size + (size & 1)
    walk(4, len(data))  # AT&T magic, then FORM
    real = [p for p in pages if p[0] != "dir"]
    declared = next((p[1] for p in pages if p[0] == "dir"), 0)
    meta = {"pages": str(declared or len(real) or 1)}
    if real:
        meta["dimensions"] = f"{real[0][0]}x{real[0][1]}"
        if real[0][2]:
            meta["dpi"] = str(real[0][2])
    head = (f"DjVu document, {meta['pages']} page(s)"
            + (f", first page {meta['dimensions']}" if real else "")
            + ".")
    if texts and "".join(texts).strip():
        sections = [{"title": "", "text": head},
                    {"title": "Text layer",
                     "text": "\n\n".join(t.strip() for t in texts
                                          if t.strip())}]
    else:
        note = ("Its text layer is bzz-compressed (TXTz), which this "
                "app cannot decode yet, so no text was extracted."
                if compressed_text else
                "No plain text layer (TXTa) was found, so no text "
                "was extracted; OCR is not available.")
        sections = [{"title": "", "text": head + " " + note}]
    return _result("djvu", _meta(**meta), sections)


# --- audio -------------------------------------------------------------
def _duration(seconds):
    seconds = max(0, int(round(seconds)))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _audio_result(fmt, meta, chapters=None):
    lines = [f"{fmt.upper()} audio"
             + (f", {_duration(meta.pop('_seconds'))} long"
                if meta.get("_seconds") else "") + "."]
    for key in ("title", "artist", "album", "track", "year", "genre",
                "composer", "narrator"):
        if meta.get(key):
            lines.append(f"{key.capitalize()}: {meta[key]}")
    lines.append("Transcription is not available in this app; "
                 "metadata" + (" and chapters" if chapters else "")
                 + " are the preview.")
    sections = [{"title": "", "text": "\n".join(lines)}]
    if chapters:
        sections.append({"title": "Chapters", "text": "\n".join(
            f"{_duration(start)}  {title}" for start, title in chapters)})
        meta["chapters"] = str(len(chapters))
    return _result(fmt, _meta(**meta), sections)


def _id3_text(raw):
    if not raw:
        return ""
    enc, body = raw[0], raw[1:]
    codec = {0: "latin1", 1: "utf-16", 2: "utf-16-be",
             3: "utf-8"}.get(enc, "latin1")
    return body.decode(codec, "replace").strip("\x00 ").split("\x00")[0]


def parse_mp3(data):
    meta, audio_at = {}, 0
    if data[:3] == b"ID3" and len(data) >= 10:
        version = data[3]
        size = 0
        for b in data[6:10]:
            size = size * 128 + (b & 0x7F)
        audio_at = min(len(data), 10 + size)
        tags = {b"TIT2": "title", b"TPE1": "artist", b"TALB": "album",
                b"TRCK": "track", b"TYER": "year", b"TDRC": "year",
                b"TCON": "genre", b"TCOM": "composer"}
        i = 10
        while i + 10 <= audio_at:
            fid = data[i:i + 4]
            if not fid.strip(b"\x00"):
                break
            if version >= 4:
                fsize = 0
                for b in data[i + 4:i + 8]:
                    fsize = fsize * 128 + (b & 0x7F)
            else:
                fsize = struct.unpack(">I", data[i + 4:i + 8])[0]
            if fid in tags and 0 < fsize <= audio_at - i - 10:
                val = _id3_text(data[i + 10:i + 10 + fsize])
                if val:
                    meta[tags[fid]] = val
            if fsize <= 0:
                break
            i += 10 + fsize
    if not meta and len(data) >= 128 and data[-128:-125] == b"TAG":
        tail = data[-128:]
        for key, sl in (("title", slice(3, 33)), ("artist", slice(33, 63)),
                        ("album", slice(63, 93)), ("year", slice(93, 97))):
            val = tail[sl].split(b"\x00")[0].decode(
                "latin1", "replace").strip()
            if val:
                meta[key] = val
    # First MPEG audio frame: bitrate for a duration estimate.
    bitrates = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192,
                224, 256, 320, 0]
    rates = [44100, 48000, 32000, 0]
    for i in range(audio_at, min(len(data) - 4, audio_at + 65536)):
        if data[i] == 0xFF and data[i + 1] & 0xE0 == 0xE0 \
                and data[i + 1] & 0x18 == 0x18:  # MPEG-1
            br = bitrates[(data[i + 2] >> 4) & 0xF]
            rate = rates[(data[i + 2] >> 2) & 0x3]
            if br and rate:
                meta["_seconds"] = (len(data) - i) * 8 / (br * 1000)
                meta["bitrate"] = f"{br} kbps"
                meta["sample_rate"] = str(rate)
            break
    if not meta:
        raise IntakeError("not an MP3 file (no ID3 or MPEG audio frame)")
    return _audio_result("mp3", meta)


def _mp4_boxes(data, start, end, depth=0):
    i = start
    while i + 8 <= end and depth < 10:
        size = struct.unpack(">I", data[i:i + 4])[0]
        kind = data[i + 4:i + 8]
        header = 8
        if size == 1 and i + 16 <= end:
            size = struct.unpack(">Q", data[i + 8:i + 16])[0]
            header = 16
        elif size == 0:
            size = end - i
        if size < header or i + size > end + 8:
            break
        yield kind, i + header, min(i + size, end)
        i += size


def parse_mp4_audio(data, fmt):
    if len(data) < 12 or data[4:8] != b"ftyp":
        raise IntakeError(f"not an {fmt.upper()} file (no ftyp box)")
    brand = data[8:12].decode("latin1")
    meta = {"brand": brand.strip()}
    chapters = []
    def walk(start, end, depth=0):
        for kind, body, stop in _mp4_boxes(data, start, end, depth):
            if kind in (b"moov", b"udta", b"trak", b"mdia"):
                walk(body, stop, depth + 1)
            elif kind == b"meta":
                walk(body + 4, stop, depth + 1)
            elif kind == b"ilst":
                walk(body, stop, depth + 1)
            elif kind == b"mvhd" and stop - body >= 20:
                version = data[body]
                if version == 1 and stop - body >= 32:
                    scale, dur = struct.unpack(
                        ">IQ", data[body + 20:body + 32])
                else:
                    scale, dur = struct.unpack(
                        ">II", data[body + 12:body + 20])
                if scale:
                    meta["_seconds"] = dur / scale
            elif kind == b"chpl" and stop - body >= 9:
                count = struct.unpack(
                    ">I", data[body + 5:body + 9])[0]
                at = body + 9
                for _ in range(min(count, 1000)):
                    if at + 9 > stop:
                        break
                    start100ns = struct.unpack(
                        ">Q", data[at:at + 8])[0]
                    tlen = data[at + 8]
                    title = data[at + 9:at + 9 + tlen].decode(
                        "utf-8", "replace")
                    chapters.append((start100ns / 10_000_000, title))
                    at += 9 + tlen
            elif kind in (b"\xa9nam", b"\xa9ART", b"aART", b"\xa9alb",
                          b"\xa9day", b"\xa9gen", b"\xa9wrt", b"trkn",
                          b"\xa9cmt"):
                for sub, sbody, sstop in _mp4_boxes(data, body, stop):
                    if sub != b"data" or sstop - sbody < 8:
                        continue
                    raw = data[sbody + 8:sstop]
                    key = {b"\xa9nam": "title", b"\xa9ART": "artist",
                           b"aART": "artist", b"\xa9alb": "album",
                           b"\xa9day": "year", b"\xa9gen": "genre",
                           b"\xa9wrt": "composer",
                           b"\xa9cmt": "comment"}.get(kind)
                    if kind == b"trkn" and len(raw) >= 4:
                        num = struct.unpack(">H", raw[2:4])[0]
                        total = struct.unpack(">H", raw[4:6])[0] \
                            if len(raw) >= 6 else 0
                        meta["track"] = f"{num}/{total}" if total \
                            else str(num)
                    elif key:
                        val = raw.decode("utf-8", "replace").strip()
                        if val:
                            meta.setdefault(key, val)
    walk(0, len(data))
    if fmt == "m4b" and meta.get("artist") and "narrator" not in meta:
        pass  # artist stays artist; narrator only if tagged as such
    return _audio_result(fmt, meta, chapters or None)


def _vorbis_comments(raw, meta):
    try:
        if len(raw) < 4:
            return
        vlen = struct.unpack("<I", raw[:4])[0]
        at = 4 + vlen
        count = struct.unpack("<I", raw[at:at + 4])[0]
        at += 4
        keys = {"title": "title", "artist": "artist", "album": "album",
                "tracknumber": "track", "date": "year", "genre": "genre",
                "composer": "composer", "performer": "narrator"}
        for _ in range(min(count, 200)):
            if at + 4 > len(raw):
                break
            length = struct.unpack("<I", raw[at:at + 4])[0]
            at += 4
            item = raw[at:at + length].decode("utf-8", "replace")
            at += length
            if "=" in item:
                k, v = item.split("=", 1)
                if k.lower() in keys and v.strip():
                    meta.setdefault(keys[k.lower()], v.strip())
    except (struct.error, IndexError):
        pass


def parse_ogg(data, fmt):
    if data[:4] != b"OggS":
        raise IntakeError(f"not an {fmt.upper()} file (no Ogg pages)")
    meta, rate, last_granule, packets = {}, 0, 0, []
    for m in re.finditer(rb"OggS", data):
        at = m.start()
        if at + 27 > len(data) or data[at + 4] != 0:
            continue
        granule = struct.unpack("<q", data[at + 6:at + 14])[0]
        nseg = data[at + 26]
        segs = data[at + 27:at + 27 + nseg]
        if len(segs) < nseg:
            continue
        payload_at = at + 27 + nseg
        payload = data[payload_at:payload_at + sum(segs)]
        if granule > last_granule:
            last_granule = granule
        if len(packets) < 3 and payload:
            packets.append(payload)
    codec = ""
    for pkt in packets:
        if pkt[:7] == b"\x01vorbis" and len(pkt) >= 16:
            codec = "vorbis"
            rate = struct.unpack("<I", pkt[12:16])[0]
        elif pkt[:8] == b"OpusHead" and len(pkt) >= 16:
            codec = "opus"
            rate = 48000  # granule clock is always 48 kHz
            meta["sample_rate"] = str(struct.unpack(
                "<I", pkt[12:16])[0])
        elif pkt[:7] == b"\x03vorbis":
            _vorbis_comments(pkt[7:], meta)
        elif pkt[:8] == b"OpusTags":
            _vorbis_comments(pkt[8:], meta)
    if not codec:
        raise IntakeError("Ogg file with no Vorbis/Opus stream this "
                          "app can read")
    if fmt == "opus" and codec != "opus":
        raise IntakeError("not an Opus file (Ogg Vorbis stream)")
    meta["codec"] = codec
    if rate and last_granule > 0:
        meta["_seconds"] = last_granule / rate
    return _audio_result(fmt, meta)


def parse_wav(data):
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise IntakeError("not a WAV file")
    meta, rate, channels, bits, data_bytes = {}, 0, 0, 0, 0
    i = 12
    while i + 8 <= len(data):
        kind, size = data[i:i + 4], struct.unpack(
            "<I", data[i + 4:i + 8])[0]
        body = data[i + 8:i + 8 + size]
        if kind == b"fmt " and len(body) >= 16:
            _fmt, channels, rate, _br, _ba, bits = struct.unpack(
                "<HHIIHH", body[:16])
        elif kind == b"data":
            data_bytes = size
        elif kind == b"LIST" and body[:4] == b"INFO":
            j = 4
            keys = {b"INAM": "title", b"IART": "artist",
                    b"IPRD": "album", b"ICRD": "year", b"IGNR": "genre"}
            while j + 8 <= len(body):
                sub, ssize = body[j:j + 4], struct.unpack(
                    "<I", body[j + 4:j + 8])[0]
                if sub in keys:
                    val = body[j + 8:j + 8 + ssize].split(
                        b"\x00")[0].decode("utf-8", "replace").strip()
                    if val:
                        meta[keys[sub]] = val
                j += 8 + ssize + (ssize & 1)
        i += 8 + size + (size & 1)
    if not rate:
        raise IntakeError("corrupt WAV file (no fmt chunk)")
    meta.update({"sample_rate": str(rate), "channels": str(channels),
                 "bits": str(bits)})
    if data_bytes and channels and bits:
        meta["_seconds"] = data_bytes / (rate * channels * bits / 8)
    return _audio_result("wav", meta)


def parse_flac(data):
    if data[:4] != b"fLaC":
        raise IntakeError("not a FLAC file")
    meta, i = {}, 4
    while i + 4 <= len(data):
        last, kind = data[i] & 0x80, data[i] & 0x7F
        size = int.from_bytes(data[i + 1:i + 4], "big")
        body = data[i + 4:i + 4 + size]
        if kind == 0 and len(body) >= 18:  # STREAMINFO
            rate = int.from_bytes(body[10:13], "big") >> 4
            total = int.from_bytes(body[13:18], "big") & ((1 << 36) - 1)
            if rate:
                meta["sample_rate"] = str(rate)
                if total:
                    meta["_seconds"] = total / rate
        elif kind == 4:  # VORBIS_COMMENT
            _vorbis_comments(body, meta)
        i += 4 + size
        if last:
            break
    if "sample_rate" not in meta:
        raise IntakeError("corrupt FLAC file (no stream info)")
    return _audio_result("flac", meta)


# --- ZIP archive of documents ------------------------------------------
MAX_ARCHIVE_DOCS = 50
def parse_zip_archive(data, depth=0, budget=None):
    # Cumulative extracted-char budget across the whole archive
    # (nested included): past MAX_TEXT, items get a cap receipt
    # instead of being parsed/retained -- 50 docs x 2M chars once
    # held ~100M chars and parsed for tens of seconds.
    budget = budget if budget is not None else {"docs": 0, "chars": 0}
    zf = _zip_guarded(data, "ZIP archive", allow_encrypted=True)
    receipts, sections = [], []
    readable = 0
    capped = False
    for info in zf.infolist():
        name = info.filename
        if info.is_dir() or "__MACOSX" in name:
            continue
        base = name.replace("\\", "/").rsplit("/", 1)[-1]
        if name.startswith(("/", "\\")) or ".." in \
                name.replace("\\", "/").split("/") or \
                re.match(r"^[A-Za-z]:", name):
            receipts.append(f"{base}: refused (unsafe path)")
            continue
        if info.flag_bits & 0x1:
            receipts.append(f"{base}: refused (encrypted entry)")
            continue
        ext = ("." + base.rsplit(".", 1)[-1].lower()) if "." in base \
            else ""
        if ext not in _EXT and ext != ".zip":
            receipts.append(f"{base}: skipped (unsupported type)")
            continue
        if info.file_size > MAX_FILE:
            receipts.append(f"{base}: refused (over 25 MB per-file cap)")
            continue
        if budget["docs"] >= MAX_ARCHIVE_DOCS:
            receipts.append(f"{base}: skipped (archive document cap "
                            f"{MAX_ARCHIVE_DOCS} reached)")
            continue
        if budget["chars"] >= MAX_TEXT:
            capped = True
            receipts.append(f"{base}: skipped (archive text cap "
                            f"{MAX_TEXT} chars reached)")
            continue
        try:
            raw = _zip_read(zf, name, MAX_FILE)
            if ext == ".zip":
                if depth >= 1:
                    receipts.append(f"{base}: refused (nested archive "
                                    "too deep)")
                    continue
                budget["docs"] += 1
                inner = parse_zip_archive(raw, depth + 1, budget)
            else:
                budget["docs"] += 1
                inner = parse(base, raw)
        except IntakeError as e:
            receipts.append(f"{base}: refused ({e})")
            continue
        readable += 1
        if ext == ".zip":
            # Nested docs already charged the shared budget.
            retained, cut_here = inner["text"], inner["truncated"]
        else:
            remaining = MAX_TEXT - budget["chars"]
            retained = inner["text"][:remaining]
            cut_here = len(retained) < len(inner["text"])
            budget["chars"] += len(retained)
            capped = capped or cut_here
        receipts.append(
            f"{base}: attached ({inner['format'].upper()}, "
            f"{len(retained)} chars"
            + (", truncated (archive text cap)" if cut_here
               else ", truncated" if inner["truncated"] else "") + ")")
        sections.append({"title": base, "text": retained})
    if not readable:
        raise IntakeError(
            "ZIP archive has no readable supported documents"
            + ("; " + "; ".join(receipts[:10]) if receipts else ""))
    meta = {"items": str(len(receipts)), "readable": str(readable),
            "skipped": str(len(receipts) - readable)}
    all_sections = [{"title": "Archive contents",
                     "text": "\n".join(receipts)}] + sections
    return _result("zip", _meta(**meta), all_sections,
                   cut=capped or len(sections) >= MAX_SECTIONS)


PARSERS = {"txt": parse_txt, "rtf": parse_rtf, "fb2": parse_fb2,
           "epub": parse_epub, "pdf": parse_pdf, "mobi": parse_mobi,
           "azw3": lambda d: parse_mobi(d, "azw3"),
           "docx": parse_docx, "odt": parse_odt, "html": parse_html,
           "md": parse_md, "cbz": parse_cbz, "djvu": parse_djvu,
           "zip": parse_zip_archive, "mp3": parse_mp3,
           "m4a": lambda d: parse_mp4_audio(d, "m4a"),
           "m4b": lambda d: parse_mp4_audio(d, "m4b"),
           "ogg": lambda d: parse_ogg(d, "ogg"),
           "opus": lambda d: parse_ogg(d, "opus"),
           "wav": parse_wav, "flac": parse_flac,
           "jpg": lambda d: parse_image(d, "jpg"),
           "png": lambda d: parse_image(d, "png"),
           "webp": lambda d: parse_image(d, "webp")}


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
    CREATE TABLE IF NOT EXISTS intake_originals(
      file_id TEXT PRIMARY KEY, data BLOB);
    """)
    room.db.commit()


def _generation(rm):
    """Fence token: any boundary change mid-intake invalidates it."""
    return json.dumps([rm["id"], rm["visibility"], rm["e2ee"],
                       rm.get("key_version", 0), rm.get("key_pending", 0)])


def _str_arg(value, what, limit=255):
    if not isinstance(value, str) or not value.strip() \
            or len(value) > limit:
        raise ValueError(f"{what} must be a non-empty string")
    return value


def _int_arg(value, what):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{what} must be an integer")
    return value


def _purge_session(room, session_id):
    """Delete one session + its chunks + cached parse. Caller holds
    room.lock. Plaintext never outlives a fence failure."""
    room.db.execute("DELETE FROM intake_chunks WHERE session_id=?",
                    (session_id,))
    room.db.execute("DELETE FROM intake_sessions WHERE id=?",
                    (session_id,))
    room.db.commit()
    for key in [k for k in _PARSE_CACHE if k[0] == session_id]:
        del _PARSE_CACHE[key]


def _purge_room_staging(room, room_id):
    """Discard only uncommitted uploads after a boundary flip.
    Committed documents stay fenced by authorization, never erased
    as a side effect of access. Caller holds room.lock."""
    _ensure(room)
    sids = [r[0] for r in room.db.execute(
        "SELECT id FROM intake_sessions WHERE room_id=?", (room_id,))]
    for sid in sids:
        room.db.execute("DELETE FROM intake_chunks WHERE session_id=?",
                        (sid,))
        for key in [k for k in _PARSE_CACHE if k[0] == sid]:
            del _PARSE_CACHE[key]
    room.db.execute("DELETE FROM intake_sessions WHERE room_id=?",
                    (room_id,))
    room.db.commit()


def _target_room(room, actor, target_kind, target_id):
    """Resolve + authorize; returns the room row. Refuses E2EE/public
    and discards only temporary staging, not committed attachments."""
    _str_arg(target_kind, "target_kind", 32)
    _str_arg(target_id, "target_id")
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
    # Only an authorized member may trigger staging cleanup.
    # Every protected-room access refuses; committed data is retained.
    room._require_active(actor, rm)
    room._require_member(actor, rm, write=True)
    if rm["visibility"].startswith("public") or rm["e2ee"]:
        _purge_room_staging(room, rm["id"])
    room._require_not_public(rm, "file intake")
    if rm["e2ee"]:
        raise PermissionError(
            "encrypted room: extracted text is plaintext and this "
            "server never holds the room key, so intake is refused "
            "here rather than leaking plaintext; drop it in a "
            "private non-encrypted room instead")
    return rm


def _purge_expired(room):
    cutoff = int(time.time()) - SESSION_TTL
    sids = [r[0] for r in room.db.execute(
        "SELECT id FROM intake_sessions WHERE created<?", (cutoff,))]
    for sid in sids:
        _purge_session(room, sid)


def begin(room, actor, target_kind, target_id, filename, size):
    _str_arg(target_kind, "target_kind", 32)
    _str_arg(target_id, "target_id")
    _str_arg(filename, "filename")
    _int_arg(size, "size")
    with room.lock:
        _ensure(room)
        _purge_expired(room)
        filename = filename.replace("\\", "/").rsplit("/", 1)[-1]
        if not filename.strip():
            raise ValueError("filename required (max 255 chars)")
        from .core import _scan
        _scan(filename)  # secret-like name refused before any bytes land
        if "." in filename:
            detect(filename, b"")  # extension gate before bytes land
        # Extensionless (share-sheet) names are classified by magic
        # bytes at preview; parked/unsupported extensions refuse here.
        if size <= 0 or size > MAX_FILE:
            raise ValueError(f"file size must be 1..{MAX_FILE} bytes")
        rm = _target_room(room, actor, target_kind, target_id)
        count, declared = room.db.execute(
            "SELECT COUNT(*), COALESCE(SUM(size),0) FROM intake_sessions "
            "WHERE actor_id=?", (actor["id"],)).fetchone()
        if count >= MAX_SESSIONS_PER_ACTOR:
            raise ValueError(
                f"too many intake sessions in flight "
                f"(max {MAX_SESSIONS_PER_ACTOR}); finish or cancel one")
        if declared + size > MAX_INFLIGHT_BYTES:
            raise ValueError(
                "intake in-flight quota exceeded "
                f"(max {MAX_INFLIGHT_BYTES // (1024*1024)} MB declared); "
                "finish or cancel an upload first")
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
    """Load + actor/expiry check. Caller holds room.lock. Expiry
    purges; another actor's session is refused without touching it."""
    _str_arg(session_id, "session_id", 128)
    _ensure(room)
    row = room.db.execute("SELECT * FROM intake_sessions WHERE id=?",
                          (session_id,)).fetchone()
    if not row:
        raise ValueError("unknown or expired intake session")
    s = dict(row)
    if s["actor_id"] != actor["id"]:
        raise PermissionError("intake session belongs to another member")
    if s["created"] < int(time.time()) - SESSION_TTL:
        _purge_session(room, session_id)
        raise ValueError("intake session expired; drop the file again")
    return s


def _authorize_session(room, actor, s):
    """Re-run the full boundary fence for a session. On any failure
    the session and its plaintext chunks are purged immediately.
    Caller holds room.lock."""
    try:
        rm = _target_room(room, actor, s["target_kind"], s["target_id"])
        if rm["id"] != s["room_id"] or _generation(rm) != s["generation"]:
            raise PermissionError("room boundary changed during intake; "
                                  "drop the file again")
    except Exception:
        _purge_session(room, s["id"])
        raise
    return rm


def chunk(room, actor, session_id, idx, data_b64):
    _str_arg(session_id, "session_id", 128)
    _int_arg(idx, "idx")
    if not isinstance(data_b64, str):
        raise ValueError("chunk must be base64")
    with room.lock:
        _ensure(room)
        _purge_expired(room)
        s = _session(room, actor, session_id)
        # Every chunk re-authorizes: room, generation, membership.
        _authorize_session(room, actor, s)
        total = (s["size"] + CHUNK - 1) // CHUNK
        if not 0 <= idx < total:
            raise ValueError("chunk index out of range")
        try:
            raw = base64.b64decode(data_b64, validate=True)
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
    _str_arg(session_id, "session_id", 128)
    with room.lock:
        _session(room, actor, session_id)
        _purge_session(room, session_id)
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


def _stage(room, actor, session_id):
    """Authorize + assemble under the lock; parse happens outside it
    so a hostile file can never freeze every room. Returns
    (session, data, sha256)."""
    with room.lock:
        _ensure(room)
        _purge_expired(room)
        s = _session(room, actor, session_id)
        _authorize_session(room, actor, s)
        data = _assemble(room, s)
        return s, data, hashlib.sha256(data).hexdigest()


def _parse_staged(room, s, data, sha):
    cached = _PARSE_CACHE.get((s["id"], sha))
    if cached is not None:
        return cached
    parsed = parse(s["filename"], data)  # outside room.lock
    # A fence purge during the unlocked parse must not be undone by
    # re-caching plaintext for the dead session.
    with room.lock:
        alive = room.db.execute(
            "SELECT 1 FROM intake_sessions WHERE id=?",
            (s["id"],)).fetchone()
        if alive:
            if len(_PARSE_CACHE) >= 4:
                _PARSE_CACHE.clear()
            _PARSE_CACHE[(s["id"], sha)] = parsed
    return parsed


def _restage(room, actor, session_id, sha):
    """Re-authorize after the unlocked parse; fence failure purges."""
    with room.lock:
        s = _session(room, actor, session_id)
        rm = _authorize_session(room, actor, s)
        data = _assemble(room, s)
        if hashlib.sha256(data).hexdigest() != sha:
            _purge_session(room, session_id)
            raise ValueError("file changed during intake; drop it again")
        return s, rm


def preview(room, actor, session_id):
    """Parse without storing; the user sees metadata/text first."""
    _str_arg(session_id, "session_id", 128)
    s, data, sha = _stage(room, actor, session_id)
    try:
        parsed = _parse_staged(room, s, data, sha)
    except IntakeError:
        with room.lock:
            _purge_session(room, session_id)
        raise
    _restage(room, actor, session_id, sha)
    return {"filename": s["filename"], "size": s["size"], "sha256": sha,
            "has_original": True,
            "content_type": _content_type(parsed["format"]),
            "original_label": _original_label(
                parsed["format"], True, preview=True),
            **{k: parsed[k] for k in
               ("format", "metadata", "sections", "chars",
                "truncated", "preview")}}


def commit(room, actor, session_id, sha256_expected=""):
    _str_arg(session_id, "session_id", 128)
    if sha256_expected is None:
        sha256_expected = ""
    if not isinstance(sha256_expected, str):
        raise ValueError("sha256 must be a string")
    s, data, sha = _stage(room, actor, session_id)
    if sha256_expected and sha256_expected != sha:
        raise ValueError("file changed since preview; preview again")
    try:
        parsed = _parse_staged(room, s, data, sha)
    except IntakeError:
        with room.lock:
            _purge_session(room, session_id)
        raise
    with room.lock:
        s2 = _session(room, actor, session_id)
        rm = _authorize_session(room, actor, s2)
        data2 = _assemble(room, s2)
        if hashlib.sha256(data2).hexdigest() != sha:
            _purge_session(room, session_id)
            raise ValueError("file changed during intake; drop it again")
        s = s2
        existing = room.db.execute(
            "SELECT id FROM intake_files WHERE room_id=? AND "
            "target_kind=? AND target_id=? AND sha256=?",
            (rm["id"], s["target_kind"], s["target_id"], sha)).fetchone()
        if existing:
            # Backfill the original for a pre-originals attachment;
            # its size already counts against every quota.
            room.db.execute(
                "INSERT OR IGNORE INTO intake_originals VALUES(?,?)",
                (existing[0], data2))
            room.db.commit()
            _purge_session(room, session_id)
            return {"file_id": existing[0], "duplicate": True,
                    "filename": s["filename"], "format": parsed["format"],
                    "chars": parsed["chars"], "has_original": True,
                    "content_type": _content_type(parsed["format"]),
                    "original_label": _original_label(
                        parsed["format"], True)}
        files, room_bytes, room_text, global_bytes, global_text = \
            room.db.execute(
            "SELECT (SELECT COUNT(*) FROM intake_files WHERE room_id=? "
            "AND target_kind=? AND target_id=?), "
            "COALESCE(SUM(size),0), COALESCE(SUM(chars),0), "
            "(SELECT COALESCE(SUM(size),0) FROM intake_files), "
            "(SELECT COALESCE(SUM(chars),0) FROM intake_files) "
            "FROM intake_files WHERE room_id=?",
            (rm["id"], s["target_kind"], s["target_id"], rm["id"])).fetchone()
        if files >= MAX_FILES_PER_TARGET:
            raise ValueError(
                f"attachment quota for this target reached "
                f"(max {MAX_FILES_PER_TARGET} files); delete one first")
        if room_bytes + s["size"] > MAX_ROOM_BYTES \
                or room_text + parsed["chars"] > MAX_ROOM_TEXT:
            raise ValueError(
                "room attachment storage quota reached; "
                "delete an attachment first")
        if global_bytes + s["size"] > MAX_GLOBAL_BYTES \
                or global_text + parsed["chars"] > MAX_GLOBAL_TEXT:
            raise ValueError(
                "attachment storage quota across all rooms reached; "
                "delete an attachment first")
        fid = uuid.uuid4().hex[:16]
        room.db.execute(
            "INSERT INTO intake_files VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (fid, rm["id"], s["target_kind"], s["target_id"], s["filename"],
             parsed["format"], sha, s["size"],
             json.dumps(parsed["metadata"]), json.dumps(parsed["sections"]),
             parsed["text"], parsed["chars"], 1 if parsed["truncated"] else 0,
             actor["id"], int(time.time())))
        room.db.execute("INSERT INTO intake_originals VALUES(?,?)",
                        (fid, data2))
        room.db.commit()
        _purge_session(room, session_id)
        from .core import _scan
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
                "truncated": parsed["truncated"], "has_original": True,
                "content_type": _content_type(parsed["format"]),
                "original_label": _original_label(
                    parsed["format"], True)}


def list_files(room, actor, target_kind, target_id, limit=100, offset=0):
    _int_arg(limit, "limit")
    _int_arg(offset, "offset")
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    with room.lock:
        _ensure(room)
        rm = _target_room(room, actor, target_kind, target_id)
        tid = rm["id"] if target_kind == "room" else target_id
        rows = room.db.execute(
            "SELECT id,filename,format,sha256,size,metadata,sections,"
            "chars,truncated,created_by,created,"
            "EXISTS(SELECT 1 FROM intake_originals o "
            "WHERE o.file_id=intake_files.id) AS has_original "
            "FROM intake_files "
            "WHERE room_id=? AND target_kind=? AND target_id=? "
            "ORDER BY created DESC, id DESC LIMIT ? OFFSET ?",
            (rm["id"], target_kind, tid, limit, offset)).fetchall()
        return [{**dict(r), "metadata": json.loads(r["metadata"]),
                 "sections": json.loads(r["sections"]),
                 "truncated": bool(r["truncated"]),
                 "has_original": bool(r["has_original"]),
                 "content_type": _content_type(r["format"]),
                 "original_label": _original_label(
                     r["format"], bool(r["has_original"]))}
                for r in rows]


def get_file(room, actor, file_id, offset=0, limit=20000):
    _str_arg(file_id, "file_id", 128)
    _int_arg(offset, "offset")
    _int_arg(limit, "limit")
    with room.lock:
        _ensure(room)
        row = room.db.execute("SELECT * FROM intake_files WHERE id=?",
                              (file_id,)).fetchone()
        if not row:
            raise ValueError("unknown intake file")
        f = dict(row)
        _target_room(room, actor, f["target_kind"], f["target_id"])
        kept = bool(room.db.execute(
            "SELECT 1 FROM intake_originals WHERE file_id=?",
            (file_id,)).fetchone())
        offset = max(0, offset)
        limit = max(1, min(limit, 100_000))
        return {"file_id": f["id"], "filename": f["filename"],
                "format": f["format"], "metadata": json.loads(f["metadata"]),
                "sections": json.loads(f["sections"]),
                "chars": f["chars"], "truncated": bool(f["truncated"]),
                "has_original": kept,
                "content_type": _content_type(f["format"]),
                "original_label": _original_label(f["format"], kept),
                "size": f["size"],
                "offset": offset,
                "text": f["text"][offset:offset + limit],
                "more": offset + limit < len(f["text"])}


def delete_file(room, actor, file_id):
    """Unattach: creator or owner, still a write member of the room.
    Frees the target/room storage quota."""
    _str_arg(file_id, "file_id", 128)
    with room.lock:
        _ensure(room)
        row = room.db.execute("SELECT * FROM intake_files WHERE id=?",
                              (file_id,)).fetchone()
        if not row:
            raise ValueError("unknown intake file")
        f = dict(row)
        _target_room(room, actor, f["target_kind"], f["target_id"])
        if f["created_by"] != actor["id"] and actor["role"] != "owner":
            raise PermissionError(
                "only the member who attached it (or the owner) "
                "can delete this attachment")
        room.db.execute("DELETE FROM intake_originals WHERE file_id=?",
                        (file_id,))
        room.db.execute("DELETE FROM intake_files WHERE id=?", (file_id,))
        room.db.commit()
        room._audit(actor["id"], "intake_delete", f["filename"])
        return {"ok": True, "file_id": file_id}


def _file_row(room, actor, file_id):
    """Load + authorize one attachment. Caller holds room.lock.
    A protected-room boundary refuses access without deleting it."""
    _ensure(room)
    row = room.db.execute("SELECT * FROM intake_files WHERE id=?",
                          (file_id,)).fetchone()
    if not row:
        raise ValueError("unknown intake file")
    f = dict(row)
    _target_room(room, actor, f["target_kind"], f["target_id"])
    return f


def download_original(room, actor, file_id, offset=0, limit=CHUNK):
    """Ranged original download: base64 chunk at offset/limit with
    content type, mirroring the chunked upload so the HTTP surface
    stays JSON-only and no token rides a URL. Same fence as read."""
    _str_arg(file_id, "file_id", 128)
    _int_arg(offset, "offset")
    _int_arg(limit, "limit")
    offset = max(0, offset)
    limit = max(1, min(limit, 4 * CHUNK))
    with room.lock:
        f = _file_row(room, actor, file_id)
        row = room.db.execute(
            "SELECT length(data), substr(data, ?, ?) "
            "FROM intake_originals WHERE file_id=?",
            (offset + 1, limit, file_id)).fetchone()
        if not row:
            raise ValueError(
                "metadata only \u2014 the original was not kept for "
                "this attachment (attached before originals were "
                "stored); drop the file again to keep it")
        size, data = row[0], bytes(row[1] or b"")
        return {"file_id": f["id"], "filename": f["filename"],
                "format": f["format"],
                "content_type": _content_type(f["format"]),
                "size": size, "offset": offset,
                "data": base64.b64encode(data).decode(),
                "more": offset + len(data) < size}


def cbz_page(room, actor, file_id, page=0, offset=0, limit=CHUNK):
    """One CBZ page image, ranged base64 like download_original.
    Content type comes from the page's magic bytes, never its name,
    so a misnamed page cannot render as markup."""
    _str_arg(file_id, "file_id", 128)
    _int_arg(page, "page")
    _int_arg(offset, "offset")
    _int_arg(limit, "limit")
    offset = max(0, offset)
    limit = max(1, min(limit, 4 * CHUNK))
    with room.lock:
        f = _file_row(room, actor, file_id)
        if f["format"] != "cbz":
            raise ValueError("not a CBZ attachment")
        row = room.db.execute(
            "SELECT data FROM intake_originals WHERE file_id=?",
            (file_id,)).fetchone()
        if not row:
            raise ValueError(
                "metadata only \u2014 the original was not kept for "
                "this attachment; drop the file again to view pages")
        data = bytes(row[0])
    zf = _zip_guarded(data, "CBZ")
    pages = _cbz_pages(zf)
    if not 0 <= page < len(pages):
        raise ValueError("page out of range")
    info = pages[page]
    raw = _zip_read(zf, info.filename, MAX_FILE)
    kind, w, h = _image_dims(raw)
    ctype = {"jpg": "image/jpeg", "png": "image/png",
             "webp": "image/webp", "gif": "image/gif",
             "bmp": "image/bmp"}.get(kind)
    if not ctype or not w or not h:
        raise ValueError("page image is corrupt or unsupported")
    chunk = raw[offset:offset + limit]
    with room.lock:
        _file_row(room, actor, file_id)  # fence held through extraction
    return {"file_id": f["id"], "page": page, "pages": len(pages),
            "filename": info.filename.rsplit("/", 1)[-1],
            "content_type": ctype, "size": len(raw), "offset": offset,
            "data": base64.b64encode(chunk).decode(),
            "more": offset + len(chunk) < len(raw)}
