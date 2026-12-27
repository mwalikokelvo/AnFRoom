"""Drag-drop intake: parsers, guards, room boundary, journey.
Synthetic fixtures only, generated in-test."""
import base64, os, unittest

from kevoroom import Room
from kevoroom import intake as intake_mod
from kevoroom.intake import (IntakeError, MAX_FILE, begin, cancel,
                             cbz_page, chunk, commit, delete_file,
                             download_original, get_file, list_files,
                             parse, preview)
from kevoroom.prompting import GATE_TEMPLATE as GATE
from kevoroom.server import STATIC, dispatch

import io, struct, zipfile, zlib
def make_pdf(text="Hello intake world, this is a synthetic PDF page.", title="Synthetic PDF", encrypt=False, compress=True):
    content=f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    stream=zlib.compress(content) if compress else content
    filt=b"/Filter /FlateDecode " if compress else b""
    objs=[b"<< /Type /Catalog /Pages 2 0 R >>",
          b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
          b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
          b"<< "+filt+b"/Length "+str(len(stream)).encode()+b" >>\nstream\n"+stream+b"\nendstream",
          b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
          b"<< /Title ("+title.encode()+b") /Author (Fixture Author) >>"]
    if encrypt: objs.append(b"<< /Filter /Standard /V 1 >>")
    out=b"%PDF-1.4\n"; offs=[]
    for i,o in enumerate(objs,1):
        offs.append(len(out)); out+=f"{i} 0 obj\n".encode()+o+b"\nendobj\n"
    xref=len(out); out+=f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n".encode()
    for o in offs: out+=f"{o:010d} 00000 n \n".encode()
    enc=b" /Encrypt 7 0 R" if encrypt else b""
    out+=b"trailer\n<< /Size "+str(len(objs)+1).encode()+b" /Root 1 0 R /Info 6 0 R"+enc+b" >>\nstartxref\n"+str(xref).encode()+b"\n%%EOF"
    return out
def make_epub(title="Synthetic EPUB", bomb=False, drm=False, script=False, font_drm=False):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype","application/epub+zip")
        z.writestr("META-INF/container.xml",'<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf"/></rootfiles></container>')
        if drm: z.writestr("META-INF/encryption.xml",'<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" xmlns:enc="http://www.w3.org/2001/04/xmlenc#"><enc:EncryptedData><enc:EncryptionMethod Algorithm="http://www.w3.org/2009/xmlenc11#aes256-gcm"/><enc:CipherData><enc:CipherReference URI="OEBPS/c1.xhtml"/></enc:CipherData></enc:EncryptedData></encryption>')
        if font_drm: z.writestr("META-INF/encryption.xml",'<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" xmlns:enc="http://www.w3.org/2001/04/xmlenc#"><enc:EncryptedData><enc:EncryptionMethod Algorithm="http://www.idpf.org/2008/embedding"/><enc:CipherData><enc:CipherReference URI="OEBPS/fonts/book.otf"/></enc:CipherData></enc:EncryptedData></encryption>')
        z.writestr("OEBPS/content.opf",f'''<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{title}</dc:title><dc:creator>Fixture Author</dc:creator><dc:language>en</dc:language></metadata><manifest><item id="c1" href="c1.xhtml"/><item id="c2" href="c2.xhtml"/></manifest><spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>''')
        evil="<script>alert(1)</script>" if script else ""
        z.writestr("OEBPS/c1.xhtml",f"<html><head><title>Chapter One</title></head><body>{evil}<h1>Chapter One</h1><p>Unicode café — naïve façade.</p></body></html>")
        z.writestr("OEBPS/c2.xhtml","<html><head><title>Chapter Two</title></head><body><p>Second chapter body text here.</p></body></html>")
        if bomb: z.writestr("OEBPS/big.bin", b"\x00"*(5*1024*1024))
    return buf.getvalue()
def make_mobi(text="<html><body><h1>Synthetic MOBI</h1><p>Mobi body text with café unicode.</p></body></html>", compression=2, encryption=0):
    raw=text.encode("utf-8")
    if compression==2:
        # PalmDOC literal-run encoding: control byte n (1..8) copies n bytes
        enc=bytearray()
        for i in range(0,len(raw),8):
            part=raw[i:i+8]; enc.append(len(part)); enc+=part
        rec1=bytes(enc)
    elif compression==1:
        rec1=raw
    else:
        rec1=raw
    exth_records=b""
    for typ,val in ((100,b"Fixture Author"),(503,b"Synthetic MOBI")):
        exth_records+=struct.pack(">II",typ,8+len(val))+val
    exth=b"EXTH"+struct.pack(">II",12+len(exth_records),2)+exth_records
    mobi_len=232
    mobi=bytearray(mobi_len)
    mobi[0:4]=b"MOBI"; struct.pack_into(">I",mobi,4,mobi_len)
    struct.pack_into(">I",mobi,12,65001)  # encoding at rec0 offset 28 = mobi+12
    rec0=struct.pack(">HHIHHH",compression,0,len(raw),1,4096,encryption)+b"\x00\x00"+bytes(mobi)+exth
    header=bytearray(78)
    header[0:len(b"SyntheticMOBI")]=b"SyntheticMOBI"
    header[60:68]=b"BOOKMOBI"
    struct.pack_into(">H",header,76,2)
    table_off=78; rec0_off=78+16; rec1_off=rec0_off+len(rec0)
    table=struct.pack(">IBBH",rec0_off,0,0,0)+struct.pack(">IBBH",rec1_off,0,0,1)
    return bytes(header)+table+rec0+rec1
FB2='''<?xml version="1.0" encoding="utf-8"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><description><title-info><author><first-name>Fixture</first-name><last-name>Author</last-name></author><book-title>Synthetic FB2</book-title></title-info></description><body><section><title><p>Chapter One</p></title><p>FB2 body café text.</p></section><section><title><p>Chapter Two</p></title><p>More FB2 text.</p></section></body></FictionBook>'''
RTF=r"""{\rtf1\ansi\deff0{\fonttbl{\f0 Times;}}{\info{\title Synthetic RTF}{\author Fixture Author}}\f0\fs24 Chapter One\par Caf\'e9 body text with \u8212? dash.\par Second paragraph here.\par}"""


def upload(room, actor, kind, target, name, data):
    s = begin(room, actor, kind, target, name, len(data))
    step = s["chunk_size"]
    for i in range(s["chunks"]):
        chunk(room, actor, s["session_id"], i,
              base64.b64encode(data[i*step:(i+1)*step]).decode())
    return s["session_id"]


class Parsers(unittest.TestCase):
    def test_every_format_metadata_sections_unicode(self):
        cases = [
            ("a.pdf", make_pdf(), "Synthetic PDF", "Hello intake"),
            ("a.epub", make_epub(script=True), "Synthetic EPUB", "café"),
            ("a.mobi", make_mobi(), "Synthetic MOBI", "café"),
            ("a.mobi", make_mobi(compression=1), "Synthetic MOBI", "Mobi body"),
            ("a.fb2", FB2.encode(), "Synthetic FB2", "café"),
            ("a.rtf", RTF.encode(), "Synthetic RTF", "Café"),
            ("a.txt", "Title\n\nCafé body text here.".encode(), "", "Café"),
            ("a.txt", "UTF16 café body text".encode("utf-16"), "", "café"),
            ("a.txt", b"Legacy caf\xe9 body text here", "", "café"),
        ]
        for name, data, title, needle in cases:
            r = parse(name, data)
            self.assertIn(needle, r["text"], name)
            self.assertTrue(r["sections"], name)
            if title:
                self.assertEqual(r["metadata"]["title"], title, name)
        epub = parse("a.epub", make_epub(script=True))
        self.assertNotIn("alert", epub["text"])  # script stripped
        self.assertEqual([s["title"] for s in epub["sections"]],
                         ["Chapter One", "Chapter Two"])

    def test_refusals_are_honest(self):
        cases = [
            ("a.pdf", make_pdf(encrypt=True), "DRM"),
            ("a.pdf", make_pdf(text=""), "no text layer"),
            ("a.epub", make_epub(drm=True), "DRM"),
            ("a.epub", make_epub(bomb=True), "zip-bomb"),
            ("a.mobi", make_mobi(encryption=2), "DRM"),
            ("a.mobi", make_mobi(compression=17480), "HUFF"),
            ("a.fb2", b'<?xml version="1.0"?><!DOCTYPE x '
                      b'[<!ENTITY e "boom">]><FictionBook/>', "XXE"),
            ("a.txt", b"\x00\x01binary", "binary"),
            ("a.xyz", b"hello world", "unsupported"),
            ("a.epub", b"PK garbage", "corrupt"),
            ("a.pdf", b"not a pdf at all", "not a PDF"),
            ("a.mobi", b"garbage", "not a MOBI"),
            ("a.rtf", b"plain text", "not an RTF"),
            ("a.fb2", b"<html></html>", "not an FB2"),
        ]
        for name, data, needle in cases:
            with self.assertRaises(IntakeError, msg=name) as cm:
                parse(name, data)
            self.assertIn(needle, str(cm.exception), name)

    def test_malformed_fuzz_never_crashes(self):
        import random
        rng = random.Random(27)
        for name in ("a.pdf", "a.mobi", "a.epub", "a.fb2", "a.rtf", "a.txt"):
            for _ in range(60):
                data = bytes(rng.randrange(256)
                             for _ in range(rng.randrange(1, 400)))
                try:
                    parse(name, data)
                except IntakeError:
                    pass


class Journey(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("owner", "owner")
        self.owner, self.token = self.r.auth(k["token"]), k["token"]
        o = self.r.register_agent("outsider", "builder", ["read", "post"])
        self.outsider = self.r.auth(o["token"])
        self.r.create_room(self.owner, "ops")

    def test_drop_preview_attach_retrieve_room_task_workflow(self):
        data = make_epub()
        sid = upload(self.r, self.owner, "room", "ops", "book.epub", data)
        pv = preview(self.r, self.owner, sid)
        self.assertEqual(pv["metadata"]["title"], "Synthetic EPUB")
        self.assertIn("café", pv["preview"])
        out = commit(self.r, self.owner, sid, pv["sha256"])
        self.assertFalse(out["duplicate"])
        rows = list_files(self.r, self.owner, "room", "ops")
        self.assertEqual(len(rows), 1)
        got = get_file(self.r, self.owner, out["file_id"])
        self.assertIn("Second chapter", got["text"])
        # Room got a summary message.
        bodies = [m["body"] for m in self.r.list_messages(self.owner, "ops")]
        self.assertTrue(any("Attached EPUB" in b for b in bodies))
        # Duplicate: same bytes, same target -> no second copy.
        sid2 = upload(self.r, self.owner, "room", "ops", "book.epub", data)
        out2 = commit(self.r, self.owner, sid2)
        self.assertTrue(out2["duplicate"])
        self.assertEqual(len(list_files(self.r, self.owner, "room", "ops")), 1)
        # Task / errand target.
        task = self.r.create_task(self.owner, "ops", "Read the book", gate=GATE)
        sid3 = upload(self.r, self.owner, "task", task["task_id"],
                      "note.txt", b"Errand note body text here.")
        commit(self.r, self.owner, sid3)
        self.assertEqual(
            len(list_files(self.r, self.owner, "task", task["task_id"])), 1)
        # Workflow target.
        os.environ["KEVOROOM_WORKFLOWS_DIR"] = self._tmp()
        wf = dispatch(self.r, self.token, "workflow_start",
                      {"room": "ops", "title": "Summarise book",
                       "outcome": "summary", "required": [],
                       "provided": {}, "stages": None})
        sid4 = upload(self.r, self.owner, "workflow", wf["workflow_id"],
                      "book.mobi", make_mobi())
        commit(self.r, self.owner, sid4)
        self.assertEqual(len(list_files(
            self.r, self.owner, "workflow", wf["workflow_id"])), 1)

    def _tmp(self):
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d, True))
        return d

    def test_encrypted_and_public_rooms_refuse_plaintext(self):
        self.r.create_room(self.owner, "vault", e2ee=True)
        with self.assertRaises(PermissionError) as cm:
            begin(self.r, self.owner, "room", "vault", "a.txt", 10)
        self.assertIn("encrypted room", str(cm.exception))
        self.r.create_room(self.owner, "plaza", visibility="public-read")
        with self.assertRaises(PermissionError):
            begin(self.r, self.owner, "room", "plaza", "a.txt", 10)

    def test_boundary_change_mid_intake_fences_commit(self):
        sid = upload(self.r, self.owner, "room", "ops", "a.txt",
                     b"Fence test body text here.")
        self.r.db.execute("UPDATE rooms SET e2ee=1 WHERE name='ops'")
        self.r.db.commit()
        with self.assertRaises(PermissionError):
            commit(self.r, self.owner, sid)

    def test_non_member_and_other_actor_session_refused(self):
        with self.assertRaises(PermissionError):
            begin(self.r, self.outsider, "room", "ops", "a.txt", 10)
        sid = upload(self.r, self.owner, "room", "ops", "a.txt",
                     b"Owner only body text here.")
        with self.assertRaises(PermissionError):
            preview(self.r, self.outsider, sid)
        with self.assertRaises(PermissionError):
            list_files(self.r, self.outsider, "room", "ops")

    def test_cancel_retry_chunks_and_size_gate(self):
        with self.assertRaises(ValueError):
            begin(self.r, self.owner, "room", "ops", "a.txt", MAX_FILE + 1)
        with self.assertRaises(ValueError):
            begin(self.r, self.owner, "room", "ops", "a.exe", 10)
        data = b"Retry body text here, chunked."
        s = begin(self.r, self.owner, "room", "ops", "a.txt", len(data))
        with self.assertRaises(ValueError):  # incomplete commit
            commit(self.r, self.owner, s["session_id"])
        chunk(self.r, self.owner, s["session_id"], 0,
              base64.b64encode(data).decode())
        chunk(self.r, self.owner, s["session_id"], 0,  # retry replaces
              base64.b64encode(data).decode())
        cancel(self.r, self.owner, s["session_id"])
        with self.assertRaises(ValueError):
            preview(self.r, self.owner, s["session_id"])

    def test_dispatch_and_deferred_js_guards(self):
        out = dispatch(self.r, self.token, "file_intake_list",
                       {"target_kind": "room", "target_id": "ops"})
        self.assertEqual(out, [])
        js = (STATIC / "intake.js").read_text()
        self.assertIn('window.addEventListener(name, (e) => e.preventDefault())', js)
        self.assertIn("textContent", js)
        self.assertNotIn("innerHTML", js)
        self.assertIn("kevoIntakeShared", js)
        index = (STATIC / "index.html").read_text()
        self.assertIn('<script src="/intake.js" defer></script>', index)


class ReviewRegressions(unittest.TestCase):
    """One regression per fresh-review probe (PR #168 fix round)."""
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("owner", "owner")
        self.owner, self.token = self.r.auth(k["token"]), k["token"]
        m = self.r.register_agent("member", "builder", ["read", "post"])
        self.member, self.member_id = self.r.auth(m["token"]), m["agent_id"]
        self.r.create_room(self.owner, "ops")
        self.r.add_member(self.owner, "ops", self.member_id)

    def rows(self, table):
        return self.r.db.execute(
            f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    # 1: chunk re-authorizes; fence failure purges session+plaintext
    def test_chunk_fence_e2ee_public_member_removal_purges(self):
        data = b"Fence chunk body text here."
        for flip in ("e2ee", "public", "member"):
            sid = begin(self.r, self.member, "room", "ops", "a.txt",
                        len(data))["session_id"]
            chunk(self.r, self.member, sid, 0,
                  base64.b64encode(data).decode())
            if flip == "e2ee":
                self.r.db.execute("UPDATE rooms SET e2ee=1 WHERE name='ops'")
            elif flip == "public":
                self.r.db.execute(
                    "UPDATE rooms SET visibility='public-read' "
                    "WHERE name='ops'")
            else:
                self.r.db.execute(
                    "DELETE FROM members WHERE agent_id=?",
                    (self.member_id,))
            self.r.db.commit()
            with self.assertRaises(PermissionError, msg=flip):
                chunk(self.r, self.member, sid, 0,
                      base64.b64encode(data).decode())
            self.assertEqual(self.rows("intake_sessions"), 0, flip)
            self.assertEqual(self.rows("intake_chunks"), 0, flip)
            # restore for next flip
            self.r.db.execute(
                "UPDATE rooms SET e2ee=0, visibility='private' "
                "WHERE name='ops'")
            self.r.db.commit()
            self.r.add_member(self.owner, "ops", self.member_id)

    def test_preview_commit_fence_purges(self):
        sid = upload(self.r, self.owner, "room", "ops", "a.txt",
                     b"Preview fence body text here.")
        self.r.db.execute("UPDATE rooms SET e2ee=1 WHERE name='ops'")
        self.r.db.commit()
        with self.assertRaises(PermissionError):
            preview(self.r, self.owner, sid)
        self.assertEqual(self.rows("intake_sessions"), 0)
        self.assertEqual(self.rows("intake_chunks"), 0)

    def test_e2ee_flip_after_commit_preserves_plaintext_but_refuses_read(self):
        data = b"Committed then sealed body text."
        sid = upload(self.r, self.owner, "room", "ops", "a.txt", data)
        fid = commit(self.r, self.owner, sid)["file_id"]
        self.assertEqual(self.rows("intake_files"), 1)
        self.r.db.execute("UPDATE rooms SET e2ee=1 WHERE name='ops'")
        self.r.db.commit()
        with self.assertRaises(PermissionError):
            list_files(self.r, self.owner, "room", "ops")
        self.assertEqual(self.rows("intake_files"), 1)
        self.assertEqual(self.rows("intake_originals"), 1)
        with self.assertRaises(PermissionError):
            get_file(self.r, self.owner, fid)
        self.r.db.execute("UPDATE rooms SET e2ee=0 WHERE name='ops'")
        self.r.db.commit()
        self.assertIn(data.decode(), get_file(self.r, self.owner, fid)["text"])
        self.assertEqual(base64.b64decode(download_original(
            self.r, self.owner, fid)["data"]), data)

    # 2: RTF linear + parse outside room.lock
    def test_rtf_control_dense_is_linear(self):
        import time
        data = rb"{\rtf1" + rb"\par word " * 200_000 + rb"}"
        self.assertGreater(len(data), 2_000_000)
        t0 = time.time()
        r = parse("a.rtf", data)
        self.assertLess(time.time() - t0, 2.0)
        self.assertIn("word", r["text"])

    def test_parse_runs_outside_room_lock(self):
        import threading
        sid = upload(self.r, self.owner, "room", "ops", "a.txt",
                     b"Lock probe body text here.")
        real, seen = intake_mod.parse, {}
        def probe(name, data):
            def grab():
                seen["got"] = self.r.lock.acquire(timeout=2)
                if seen["got"]:
                    self.r.lock.release()
            th = threading.Thread(target=grab); th.start(); th.join(3)
            return real(name, data)
        intake_mod.parse = probe
        try:
            preview(self.r, self.owner, sid)
        finally:
            intake_mod.parse = real
        self.assertTrue(seen.get("got"),
                        "room.lock was held while parsing")

    # 3: XXE guard is whole-document
    def test_xxe_beyond_padding_refused(self):
        pad = b"<!--" + b"x" * 70_000 + b"-->"
        fb2 = (b'<?xml version="1.0"?>' + pad +
               b'<!DOCTYPE x [<!ENTITY e "boom">]><FictionBook/>')
        with self.assertRaises(IntakeError) as cm:
            parse("a.fb2", fb2)
        self.assertIn("XXE", str(cm.exception))

    # 4: surrogate pairs
    def test_rtf_emoji_commits_and_reads_back(self):
        data = rb"{\rtf1\ansi hi \u-10179?\u-8704? there, body text here}"
        sid = upload(self.r, self.owner, "room", "ops", "a.rtf", data)
        pv = preview(self.r, self.owner, sid)
        self.assertIn("\U0001F600", pv["preview"])
        out = commit(self.r, self.owner, sid, pv["sha256"])
        self.assertIn("\U0001F600",
                      get_file(self.r, self.owner, out["file_id"])["text"])
        lone = parse("a.rtf", rb"{\rtf1 lone \u-10179? surrogate body}")
        self.assertIn("\ufffd", lone["text"])

    # 5: rate limiter vs chunked upload
    def test_two_max_uploads_via_dispatch_do_not_429(self):
        from kevoroom.hardening import RateLimiter
        limiter = RateLimiter()
        payload = base64.b64encode(b"x" * (256 * 1024)).decode()
        for name in ("big1.txt", "big2.txt"):
            s = dispatch(self.r, self.token, "file_intake_begin",
                         {"target_kind": "room", "target_id": "ops",
                          "filename": name, "size": MAX_FILE},
                         limiter=limiter, client_key="phone")
            self.assertEqual(s["chunks"], 100)
            for i in range(s["chunks"]):
                dispatch(self.r, self.token, "file_intake_chunk",
                         {"session_id": s["session_id"], "idx": i,
                          "data": payload},
                         limiter=limiter, client_key="phone")
        self.assertIn("intake_body", limiter.limits)

    # 6: quotas + delete
    def test_session_and_inflight_quotas(self):
        for _ in range(4):
            begin(self.r, self.owner, "room", "ops", "a.txt", MAX_FILE)
        with self.assertRaises(ValueError) as cm:  # 100 MB declared cap
            begin(self.r, self.owner, "room", "ops", "a.txt", 1)
        self.assertIn("quota", str(cm.exception))
        for _ in range(8):
            begin(self.r, self.member, "room", "ops", "a.txt", 10)
        with self.assertRaises(ValueError) as cm:  # session count cap
            begin(self.r, self.member, "room", "ops", "a.txt", 10)
        self.assertIn("sessions", str(cm.exception))

    def test_delete_endpoint_and_committed_quota(self):
        sid = upload(self.r, self.owner, "room", "ops", "a.txt",
                     b"Delete me body text here.")
        fid = commit(self.r, self.owner, sid)["file_id"]
        with self.assertRaises(PermissionError):  # not the creator
            delete_file(self.r, self.member, fid)
        self.assertTrue(delete_file(self.r, self.owner, fid)["ok"])
        self.assertEqual(list_files(self.r, self.owner, "room", "ops"), [])
        with self.assertRaises(ValueError):
            delete_file(self.r, self.owner, fid)
        old = intake_mod.MAX_FILES_PER_TARGET
        intake_mod.MAX_FILES_PER_TARGET = 1
        try:
            commit(self.r, self.owner, upload(
                self.r, self.owner, "room", "ops", "a.txt",
                b"First quota body text here."))
            sid2 = upload(self.r, self.owner, "room", "ops", "b.txt",
                          b"Second quota body text here.")
            with self.assertRaises(ValueError) as cm:
                commit(self.r, self.owner, sid2)
            self.assertIn("quota", str(cm.exception))
        finally:
            intake_mod.MAX_FILES_PER_TARGET = old

    # 7: real-world EPUB/PDF shapes
    def test_epub_percent_and_dotdot_hrefs(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("META-INF/container.xml",
                       '<container xmlns="urn:oasis:names:tc:opendocument:'
                       'xmlns:container"><rootfiles><rootfile '
                       'full-path="OEBPS/content.opf"/></rootfiles>'
                       '</container>')
            z.writestr("OEBPS/content.opf",
                       '<package xmlns="http://www.idpf.org/2007/opf">'
                       '<metadata xmlns:dc="http://purl.org/dc/elements/'
                       '1.1/"><dc:title>Hrefs</dc:title></metadata>'
                       '<manifest>'
                       '<item id="c1" href="chapter%20one.xhtml"/>'
                       '<item id="c2" href="../Text/c2.xhtml"/>'
                       '</manifest><spine><itemref idref="c1"/>'
                       '<itemref idref="c2"/><itemref idref="c1"/>'
                       '</spine></package>')
            z.writestr("OEBPS/chapter one.xhtml",
                       "<html><body><p>Percent chapter body.</p>"
                       "</body></html>")
            z.writestr("Text/c2.xhtml",
                       "<html><body><p>Dotdot chapter body.</p>"
                       "</body></html>")
        r = parse("a.epub", buf.getvalue())
        self.assertIn("Percent chapter", r["text"])
        self.assertIn("Dotdot chapter", r["text"])
        self.assertEqual(r["text"].count("Percent chapter"), 1)  # dedupe

    def test_pdf_hex_strings_in_tj(self):
        content = (b"BT [<48656C6C6F> 10 <20576F726C64> -20 "
                   b"<2068657820544A20737472696E677320776F726B>] TJ ET")
        pdf = (b"%PDF-1.4\n1 0 obj\n<< /Length " +
               str(len(content)).encode() + b" >>\nstream\n" + content +
               b"\nendstream\nendobj\ntrailer\n<< /Root 1 0 R >>\n"
               b"startxref\n0\n%%EOF")
        self.assertIn("Hello World hex TJ strings work",
                      parse("a.pdf", pdf)["text"])

    def test_epub_chapter_over_8mb_splits_not_refuses(self):
        import random
        rng = random.Random(7)
        words = [f"word{i}" for i in range(5000)]
        body = " ".join(rng.choice(words) for _ in range(1_400_000))
        self.assertGreater(len(body), 8 * 1024 * 1024)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("META-INF/container.xml",
                       '<container xmlns="urn:oasis:names:tc:opendocument:'
                       'xmlns:container"><rootfiles><rootfile '
                       'full-path="content.opf"/></rootfiles></container>')
            z.writestr("content.opf",
                       '<package xmlns="http://www.idpf.org/2007/opf">'
                       '<metadata xmlns:dc="http://purl.org/dc/elements/'
                       '1.1/"><dc:title>Big</dc:title></metadata>'
                       '<manifest><item id="c1" href="c1.xhtml"/>'
                       '</manifest><spine><itemref idref="c1"/></spine>'
                       '</package>')
            z.writestr("c1.xhtml",
                       f"<html><body><p>{body}</p></body></html>")
        r = parse("a.epub", buf.getvalue())
        self.assertTrue(r["truncated"])
        self.assertGreater(r["chars"], 1_000_000)

    # 8: truncation flag honest
    def test_section_cut_sets_truncated(self):
        secs = "".join(
            f"<section><title><p>Ch {i}</p></title>"
            f"<p>Body {i} text.</p></section>" for i in range(600))
        fb2 = (f'<FictionBook xmlns="http://www.gribuser.ru/xml/'
               f'fictionbook/2.0"><body>{secs}</body></FictionBook>')
        r = parse("a.fb2", fb2.encode())
        self.assertEqual(len(r["sections"]), 500)
        self.assertTrue(r["truncated"])

    # 11: strict types + secret filename early
    def test_strict_types_and_secret_filename(self):
        bad = [
            lambda: begin(self.r, self.owner, "room", "ops", "a.txt", True),
            lambda: begin(self.r, self.owner, "room", ["ops"], "a.txt", 10),
            lambda: begin(self.r, self.owner, ["room"], "ops", "a.txt", 10),
            lambda: begin(self.r, self.owner, "room", "ops", 42, 10),
            lambda: chunk(self.r, self.owner, ["x"], 0, "AA=="),
            lambda: chunk(self.r, self.owner, "x", True, "AA=="),
            lambda: chunk(self.r, self.owner, "x", 0, 42),
            lambda: preview(self.r, self.owner, 42),
            lambda: commit(self.r, self.owner, "x", 42),
            lambda: get_file(self.r, self.owner, "x", offset=True),
            lambda: list_files(self.r, self.owner, "room", "ops",
                               limit="10"),
            lambda: delete_file(self.r, self.owner, ["x"]),
        ]
        for fn in bad:
            with self.assertRaises(ValueError):
                fn()
        with self.assertRaises(ValueError) as cm:
            begin(self.r, self.owner, "room", "ops",
                  "token=abcdefgh12345678.txt", 10)
        self.assertIn("secret", str(cm.exception))
        self.assertEqual(self.rows("intake_sessions"), 0)

    # should-fix probes
    def test_pdf_encrypt_word_in_text_not_refused(self):
        pdf = make_pdf(text="The /Encrypt dictionary is discussed "
                            "at length in this synthetic page.")
        self.assertIn("discussed", parse("a.pdf", pdf)["text"])
        with self.assertRaises(IntakeError):
            parse("a.pdf", make_pdf(encrypt=True))

    def test_epub_font_obfuscation_only_passes(self):
        r = parse("a.epub", make_epub(font_drm=True))
        self.assertIn("café", r["text"])
        with self.assertRaises(IntakeError):
            parse("a.epub", make_epub(drm=True))

    def test_mobi_offsets_and_txt_utf16_no_bom(self):
        mobi = bytearray(make_mobi())
        struct.pack_into(">I", mobi, 78 + 8, 10)  # rec1 before rec0
        with self.assertRaises(IntakeError):
            parse("a.mobi", bytes(mobi))
        r = parse("a.txt", "café body text here ok".encode("utf-16-le"))
        self.assertIn("café", r["text"])

    def test_fb2_nested_and_rtf_title_outside_info(self):
        fb2 = ('<FictionBook xmlns="http://www.gribuser.ru/xml/'
               'fictionbook/2.0"><body><section><title><p>Outer</p>'
               '</title><p>Outer body.</p><section><title><p>Inner</p>'
               '</title><p>Inner body.</p></section></section>'
               '</body></FictionBook>')
        r = parse("a.fb2", fb2.encode())
        self.assertEqual([s["title"] for s in r["sections"]],
                         ["Outer", "Inner"])
        self.assertEqual(r["text"].count("Inner body"), 1)
        rtf = rb"{\rtf1\ansi {\title Not Meta} Real body text here.\par}"
        r = parse("a.rtf", rtf)
        self.assertIn("Real body", r["text"])
        self.assertNotIn("title", r["metadata"])

    def test_list_paging_and_parse_cache(self):
        for i in range(3):
            commit(self.r, self.owner, upload(
                self.r, self.owner, "room", "ops", f"f{i}.txt",
                f"Paging body {i} text here.".encode()))
        page1 = list_files(self.r, self.owner, "room", "ops",
                           limit=2, offset=0)
        page2 = list_files(self.r, self.owner, "room", "ops",
                           limit=2, offset=2)
        self.assertEqual((len(page1), len(page2)), (2, 1))
        self.assertNotEqual(page1[0]["id"], page2[0]["id"])
        sid = upload(self.r, self.owner, "room", "ops", "c.txt",
                     b"Cache body text here.")
        real, calls = intake_mod.parse, []
        intake_mod.parse = lambda n, d: (calls.append(1), real(n, d))[1]
        try:
            pv = preview(self.r, self.owner, sid)
            commit(self.r, self.owner, sid, pv["sha256"])
        finally:
            intake_mod.parse = real
        self.assertEqual(len(calls), 1)  # preview parse reused

    # 9+10: Android + client guards (device/browser UNVERIFIED)
    def test_android_and_client_guards(self):
        java = (STATIC.parent.parent / "packaging" / "android" / "app" /
                "src" / "main" / "java" / "app" / "kevoroom" /
                "MainActivity.java").read_text()
        self.assertIn("setAllowContentAccess(false)", java)
        self.assertNotIn("setAllowContentAccess(true)", java)
        self.assertIn("application/octet-stream", java)
        self.assertIn("withExtension", java)
        self.assertIn("Toast", java)
        js = (STATIC / "intake.js").read_text()
        for needle in ("Retry-After", "readerMore", "reading.offset",
                       "item.target", "item.committing", "seen.delete",
                       "application/octet-stream", "file_intake_delete",
                       "file_intake_download", "file_intake_page",
                       "original_label", "createObjectURL",
                       "attachedMore", "sniffName"):
            self.assertIn(needle, js)
        self.assertIn("/intake.js", (STATIC / "sw.js").read_text())
        self.assertNotIn("innerHTML", js)


# --- expansion fixtures (synthetic, generated in-test) -----------------
import binascii
def _chunk(kind, body):
    return (struct.pack(">I", len(body)) + kind + body +
            struct.pack(">I", binascii.crc32(kind + body) & 0xFFFFFFFF))
def make_png(w=640, h=480, title="Synthetic PNG"):
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) +
            _chunk(b"tEXt", b"Title\x00" + title.encode()) +
            _chunk(b"tEXt", b"Author\x00Fixture Author") +
            _chunk(b"IEND", b""))
def make_jpg(w=800, h=600):
    # EXIF TIFF: II, IFD with Make + DateTime
    entries = [(0x010F, b"FixtureCam\x00"), (0x0132, b"2026:12:27 10:00:00\x00")]
    ifd_at, data_at = 8, 8 + 2 + len(entries) * 12 + 4
    tiff = bytearray(b"II*\x00" + struct.pack("<I", ifd_at))
    tiff += struct.pack("<H", len(entries))
    blobs = bytearray()
    for tag, val in entries:
        tiff += struct.pack("<HHI", tag, 2, len(val))
        if len(val) <= 4:
            tiff += val.ljust(4, b"\x00")
        else:
            tiff += struct.pack("<I", data_at + len(blobs)); blobs += val
    tiff += struct.pack("<I", 0) + blobs
    app1 = b"Exif\x00\x00" + bytes(tiff)
    sof = struct.pack(">BHHB", 8, h, w, 3) + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    return (b"\xff\xd8\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 +
            b"\xff\xc0" + struct.pack(">H", len(sof) + 2) + sof + b"\xff\xd9")
def make_webp(w=320, h=240):
    vp8x = b"\x00\x00\x00\x00" + (w - 1).to_bytes(3, "little") + \
        (h - 1).to_bytes(3, "little")
    body = b"WEBP" + b"VP8X" + struct.pack("<I", len(vp8x)) + vp8x
    return b"RIFF" + struct.pack("<I", len(body)) + body
def make_docx():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("docProps/core.xml",
                   '<cp:coreProperties xmlns:cp="x" xmlns:dc="y">'
                   '<dc:title>Synthetic DOCX</dc:title>'
                   '<dc:creator>Fixture Author</dc:creator>'
                   '</cp:coreProperties>')
        z.writestr("docProps/app.xml",
                   "<Properties><Pages>3</Pages><Words>42</Words>"
                   "</Properties>")
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        z.writestr("word/document.xml",
                   f"<w:document {w}><w:body>"
                   '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
                   "<w:r><w:t>Chapter One</w:t></w:r></w:p>"
                   "<w:p><w:r><w:t>Docx body café text.</w:t></w:r></w:p>"
                   '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
                   "<w:r><w:t>Chapter Two</w:t></w:r></w:p>"
                   "<w:p><w:r><w:t>Second docx chapter.</w:t></w:r></w:p>"
                   "</w:body></w:document>")
    return buf.getvalue()
def make_odt(encrypted=False):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        if encrypted:
            z.writestr("META-INF/manifest.xml",
                       "<manifest><file-entry><encryption-data/>"
                       "</file-entry></manifest>")
        z.writestr("meta.xml",
                   '<office:document-meta xmlns:office="x" xmlns:dc="y" '
                   'xmlns:meta="z"><office:meta><dc:title>Synthetic ODT'
                   '</dc:title><dc:creator>Fixture Author</dc:creator>'
                   '<meta:document-statistic meta:page-count="2" '
                   'meta:word-count="30"/></office:meta>'
                   '</office:document-meta>')
        z.writestr("content.xml",
                   '<office:document-content xmlns:office="x" '
                   'xmlns:text="y"><office:body><office:text>'
                   "<text:h>Chapter One</text:h>"
                   "<text:p>Odt body café text.</text:p>"
                   "<text:h>Chapter Two</text:h>"
                   "<text:p>Second odt chapter.</text:p>"
                   "</office:text></office:body>"
                   "</office:document-content>")
    return buf.getvalue()
HTML_DOC = ("<html><head><title>Synthetic HTML</title>"
            '<meta name="author" content="Fixture Author">'
            "<script>alert(1)</script></head><body>"
            "<h1>Chapter One</h1><p>Html body café text.</p>"
            "<h2>Chapter Two</h2><p>Second html chapter.</p>"
            "</body></html>")
MD_DOC = ("---\ntitle: Synthetic Markdown\nauthor: Fixture Author\n---\n"
          "# Chapter One\n\nMarkdown body **café** text with "
          "[a link](https://example.invalid).\n\n"
          "## Chapter Two\n\nSecond markdown chapter.\n")
def make_cbz():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("page2.png", make_png(100, 150))
        z.writestr("page10.png", make_png(100, 150))
        z.writestr("page1.png", make_png(200, 300))
    return buf.getvalue()
def _djvu_chunk(kind, body):
    return kind + struct.pack(">I", len(body)) + body + \
        (b"\x00" if len(body) & 1 else b"")
def make_djvu():
    info = struct.pack(">HHBBH", 2480, 3508, 0, 1, 300) + b"\x00\x00\x00"
    text = b"DjVu text layer body."
    txta = len(text).to_bytes(3, "big") + text
    page = b"DJVU" + _djvu_chunk(b"INFO", info) + _djvu_chunk(b"TXTa", txta)
    form = _djvu_chunk(b"FORM", page)
    return b"AT&T" + form
def make_mp3():
    frames = b""
    for fid, val in ((b"TIT2", "Synthetic MP3"), (b"TPE1", "Fixture Artist"),
                     (b"TALB", "Fixture Album"), (b"TRCK", "3/9")):
        body = b"\x03" + val.encode()
        frames += fid + struct.pack(">I", len(body)) + b"\x00\x00" + body
    id3 = b"ID3\x03\x00\x00" + bytes(
        [(len(frames) >> 21) & 0x7F, (len(frames) >> 14) & 0x7F,
         (len(frames) >> 7) & 0x7F, len(frames) & 0x7F]) + frames
    # MPEG-1 Layer III frame header: 128 kbps, 44100 Hz
    frame = b"\xff\xfb\x90\x00" + b"\x00" * 413
    return id3 + frame * 100
def _box(kind, body):
    return struct.pack(">I", len(body) + 8) + kind + body
def _ilst_item(kind, raw):
    return _box(kind, _box(b"data", struct.pack(">II", 1, 0) + raw))
def make_m4b():
    mvhd = b"\x00\x00\x00\x00" + struct.pack(">IIII", 0, 0, 1000, 3_600_000)
    ilst = b"".join([
        _ilst_item(b"\xa9nam", "Synthetic Audiobook".encode()),
        _ilst_item(b"\xa9ART", "Fixture Narrator".encode()),
        _ilst_item(b"\xa9alb", "Fixture Series".encode()),
        _box(b"trkn", _box(b"data", struct.pack(">II", 0, 0) +
                           struct.pack(">HHHH", 0, 2, 12, 0))),
    ])
    chapters = [(0, "Opening"), (1800, "Middle")]
    chpl = b"\x01\x00\x00\x00\x00" + struct.pack(">I", len(chapters))
    for start, title in chapters:
        chpl += struct.pack(">Q", start * 10_000_000) + \
            bytes([len(title)]) + title.encode()
    moov = _box(b"moov", _box(b"mvhd", mvhd) +
                _box(b"udta", _box(b"meta", b"\x00\x00\x00\x00" +
                                   _box(b"ilst", ilst) +
                                   _box(b"chpl", chpl))))
    return _box(b"ftyp", b"M4B \x00\x00\x00\x00M4B mp42") + moov
def _ogg_page(payload, granule, seq):
    segs = []
    n = len(payload)
    while n >= 255:
        segs.append(255); n -= 255
    segs.append(n)
    return (b"OggS\x00\x00" + struct.pack("<q", granule) +
            struct.pack("<I", 1) + struct.pack("<I", seq) +
            b"\x00\x00\x00\x00" + bytes([len(segs)]) + bytes(segs) +
            payload)
def _comments(pairs):
    out = struct.pack("<I", 6) + b"vendor" + struct.pack("<I", len(pairs))
    for k, v in pairs:
        item = f"{k}={v}".encode()
        out += struct.pack("<I", len(item)) + item
    return out
def make_ogg():
    ident = b"\x01vorbis" + struct.pack("<IBI", 0, 2, 44100) + b"\x00" * 10
    comment = b"\x03vorbis" + _comments(
        [("TITLE", "Synthetic OGG"), ("ARTIST", "Fixture Artist")])
    return (_ogg_page(ident, 0, 0) + _ogg_page(comment, 0, 1) +
            _ogg_page(b"\x00" * 10, 44100 * 125, 2))
def make_opus():
    head = b"OpusHead\x01\x02" + struct.pack("<HI", 312, 48000) + b"\x00\x00\x00"
    tags = b"OpusTags" + _comments([("TITLE", "Synthetic Opus")])
    return (_ogg_page(head, 0, 0) + _ogg_page(tags, 0, 1) +
            _ogg_page(b"\x00" * 10, 48000 * 65, 2))
def make_wav():
    rate, channels, bits, seconds = 44100, 2, 16, 3
    data = b"\x00\x00" * rate * channels * seconds
    fmt = struct.pack("<HHIIHH", 1, channels, rate,
                      rate * channels * bits // 8,
                      channels * bits // 8, bits)
    info = b"INFO"
    for kind, val in ((b"INAM", b"Synthetic WAV\x00"),
                      (b"IART", b"Fixture Artist\x00")):
        info += kind + struct.pack("<I", len(val)) + val + \
            (b"\x00" if len(val) & 1 else b"")
    body = (b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt +
            b"LIST" + struct.pack("<I", len(info)) + info +
            b"data" + struct.pack("<I", len(data)) + data)
    return b"RIFF" + struct.pack("<I", len(body)) + body
def make_flac():
    rate, total = 44100, 44100 * 200
    streaminfo = bytearray(34)
    packed = (rate << (3 + 5 + 36)) | (1 << (5 + 36)) | (15 << 36) | total
    streaminfo[10:18] = packed.to_bytes(8, "big")
    comment = _comments([("TITLE", "Synthetic FLAC"),
                         ("ARTIST", "Fixture Artist")])
    return (b"fLaC" + b"\x00" + len(streaminfo).to_bytes(3, "big") +
            bytes(streaminfo) + b"\x84" +
            len(comment).to_bytes(3, "big") + comment)
def make_archive():
    buf = io.BytesIO()
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("nested.txt", "Nested archive body text here.")
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("book.epub", make_epub())
        z.writestr("note.txt", "Archive note body text here.")
        z.writestr("song.mp3", make_mp3())
        z.writestr("inner.zip", inner.getvalue())
        z.writestr("mystery.xyz", b"???")
        z.writestr("../escape.txt", "Traversal body text here.")
        z.writestr("broken.epub", b"PK garbage")
    return buf.getvalue()


class ExpansionFormats(unittest.TestCase):
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("owner", "owner")
        self.owner, self.token = self.r.auth(k["token"]), k["token"]
        self.r.create_room(self.owner, "ops")

    def cases(self):
        return [
            ("book.azw3", make_mobi(), "Synthetic MOBI", "café"),
            ("book.azw", make_mobi(), "Synthetic MOBI", "café"),
            ("book.prc", make_mobi(), "Synthetic MOBI", "café"),
            ("a.docx", make_docx(), "Synthetic DOCX", "café"),
            ("a.odt", make_odt(), "Synthetic ODT", "café"),
            ("a.html", HTML_DOC.encode(), "Synthetic HTML", "café"),
            ("a.htm", HTML_DOC.encode(), "Synthetic HTML", "café"),
            ("a.md", MD_DOC.encode(), "Synthetic Markdown", "café"),
            ("a.markdown", MD_DOC.encode(), "Synthetic Markdown", "café"),
            ("a.cbz", make_cbz(), "", "3 pages"),
            ("a.djvu", make_djvu(), "", "DjVu text layer"),
            ("a.zip", make_archive(), "", "Archive contents"),
            ("a.mp3", make_mp3(), "Synthetic MP3", "Fixture Artist"),
            ("a.m4b", make_m4b(), "Synthetic Audiobook", "Opening"),
            ("a.m4a", make_m4b(), "Synthetic Audiobook", "Chapters"),
            ("a.ogg", make_ogg(), "Synthetic OGG", "2:05"),
            ("a.opus", make_opus(), "Synthetic Opus", "1:05"),
            ("a.wav", make_wav(), "Synthetic WAV", "0:03"),
            ("a.flac", make_flac(), "Synthetic FLAC", "3:20"),
            ("a.jpg", make_jpg(), "", "800 x 600"),
            ("a.jpeg", make_jpg(), "", "FixtureCam"),
            ("a.png", make_png(), "Synthetic PNG", "640 x 480"),
            ("a.webp", make_webp(), "", "320 x 240"),
        ]

    def test_every_new_format_metadata(self):
        for name, data, title, needle in self.cases():
            r = parse(name, data)
            self.assertIn(needle, r["text"], name)
            self.assertTrue(r["sections"], name)
            if title:
                self.assertEqual(r["metadata"]["title"], title, name)
        m4b = parse("a.m4b", make_m4b())
        self.assertEqual(m4b["metadata"]["chapters"], "2")
        self.assertIn("1:00:00", m4b["text"])  # duration
        self.assertIn("30:00", m4b["text"])    # chapter start
        cbz = parse("a.cbz", make_cbz())
        self.assertEqual(cbz["metadata"]["pages"], "3")
        self.assertLess(cbz["text"].index("page1"),
                        cbz["text"].index("page2"))
        self.assertLess(cbz["text"].index("page2"),
                        cbz["text"].index("page10"))  # natural sort
        img = parse("a.png", make_png())
        self.assertIn("not available", img["metadata"]["ocr"])
        arc = parse("a.zip", make_archive())
        for receipt in ("book.epub: attached", "note.txt: attached",
                        "song.mp3: attached", "inner.zip: attached",
                        "mystery.xyz: skipped",
                        "escape.txt: refused (unsafe path)",
                        "broken.epub: refused"):
            self.assertIn(receipt, arc["text"])
        self.assertIn("Nested archive body", arc["text"])
        self.assertNotIn("Traversal body", arc["text"])

    def test_drop_preview_attach_retrieve_every_format(self):
        for name, data, _title, needle in self.cases():
            sid = upload(self.r, self.owner, "room", "ops", name, data)
            pv = preview(self.r, self.owner, sid)
            out = commit(self.r, self.owner, sid, pv["sha256"])
            got = get_file(self.r, self.owner, out["file_id"])
            self.assertIn(needle, got["text"], name)
        rows = list_files(self.r, self.owner, "room", "ops", limit=100)
        # Alias formats with identical bytes dedupe per target (SHA).
        import hashlib
        unique = {hashlib.sha256(d).hexdigest()
                  for _n, d, _t, _x in self.cases()}
        self.assertEqual(len(rows), len(unique))

    def test_corrupt_drm_parked_guards(self):
        bad = [
            ("a.docx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64,
             "legacy/encrypted"),
            ("a.odt", make_odt(encrypted=True), "encrypted"),
            ("a.azw3", make_mobi(encryption=2), "DRM"),
            ("a.docx", b"PK garbage", "corrupt"),
            ("a.cbz", b"PK garbage", "corrupt"),
            ("a.djvu", b"not djvu at all", "not a DjVu"),
            ("a.mp3", b"not mp3 at all", "not an MP3"),
            ("a.m4b", b"not mp4 at all", "not an M4B"),
            ("a.ogg", b"not ogg at all", "not an OGG"),
            ("a.wav", b"not wav at all", "not a WAV"),
            ("a.flac", b"not flac at all", "not a FLAC"),
            ("a.jpg", b"not jpg at all", "corrupt"),
            ("a.png", b"not png at all", "corrupt"),
            ("a.webp", b"not webp at all", "corrupt"),
            ("a.zip", b"PK garbage", "corrupt"),
            ("a.html", b"plain text no tags", "not an HTML"),
        ]
        for name, data, needle in bad:
            with self.assertRaises(IntakeError, msg=name) as cm:
                parse(name, data)
            self.assertIn(needle, str(cm.exception), name)
        for parked in ("a.cbr", "a.cb7", "a.chm", "a.xps", "a.oxps",
                       "a.lit", "a.pdb", "a.doc", "a.kfx", "a.azw4"):
            with self.assertRaises(ValueError, msg=parked) as cm:
                begin(self.r, self.owner, "room", "ops", parked, 10)
            self.assertIn("parked", str(cm.exception), parked)
        # Archive with nothing readable fails honestly with receipts.
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("x.xyz", b"???")
        with self.assertRaises(IntakeError) as cm:
            parse("a.zip", buf.getvalue())
        self.assertIn("no readable", str(cm.exception))
        # Extensionless sniffing classifies containers and media.
        self.assertEqual(parse("shared", make_docx())["format"], "docx")
        self.assertEqual(parse("shared", make_png())["format"], "png")
        self.assertEqual(parse("shared", make_mp3())["format"], "mp3")
        self.assertEqual(parse("shared", make_archive())["format"], "zip")
        # Extensionless share name: begin defers, magic classifies.
        sid = upload(self.r, self.owner, "room", "ops", "shared-file",
                     make_docx())
        self.assertEqual(preview(self.r, self.owner, sid)["format"],
                         "docx")


class Lane2bRegressions(unittest.TestCase):
    """Re-review must/should-fixes: PNG bomb, purge authorization,
    FB2.ZIP, ZIP cumulative budget, originals store+serve, cache
    purge, cross-room cap, magic sniff, honest labelling."""
    def setUp(self):
        self.r = Room(":memory:")
        k = self.r.register_agent("owner", "owner")
        self.owner, self.token = self.r.auth(k["token"]), k["token"]
        o = self.r.register_agent("outsider", "builder", ["read", "post"])
        self.outsider = self.r.auth(o["token"])
        self.r.create_room(self.owner, "ops")

    def attach(self, name, data, target="ops"):
        sid = upload(self.r, self.owner, "room", target, name, data)
        pv = preview(self.r, self.owner, sid)
        return pv, commit(self.r, self.owner, sid, pv["sha256"])

    def counts(self):
        files = self.r.db.execute(
            "SELECT COUNT(*) FROM intake_files").fetchone()[0]
        originals = self.r.db.execute(
            "SELECT COUNT(*) FROM intake_originals").fetchone()[0]
        return files, originals

    def test_png_ztxt_and_itxt_bombs_capped(self):
        bomb = zlib.compress(b"A" * 30_000_000)
        png = (make_png()[:-12]
               + _chunk(b"zTXt", b"Description\x00\x00" + bomb)
               + _chunk(b"IEND", b""))
        self.assertLess(len(png), 100_000)
        r = parse("a.png", png)
        self.assertLessEqual(len(r["metadata"]["description"]),
                             intake_mod.MAX_PNG_TEXT)
        self.assertLess(len(r["text"]), 100_000)
        itxt = (make_png()[:-12]
                + _chunk(b"iTXt", b"Description\x00\x01\x00en\x00\x00"
                         + zlib.compress(b"B" * 5_000_000))
                + _chunk(b"IEND", b""))
        r = parse("a.png", itxt)
        self.assertLessEqual(len(r["metadata"]["description"]),
                             intake_mod.MAX_PNG_TEXT)
        self.assertIn("B", r["metadata"]["description"])

    def test_all_protected_intake_routes_preserve_committed_rows(self):
        import tempfile
        from unittest.mock import patch

        data = b"Private committed body text here."
        outsider_token = self.r.register_agent(
            "another-outside", "builder", ["read", "post"])["token"]
        task = self.r.create_task(self.owner, "ops", "Read", gate=GATE)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
                os.environ, {"KEVOROOM_WORKFLOWS_DIR": tmp}):
            wf = dispatch(self.r, self.token, "workflow_start",
                          {"room": "ops", "title": "Read documents",
                           "outcome": "notes", "required": [],
                           "provided": {}, "stages": None})
            targets = [("room", "ops"), ("task", task["task_id"]),
                       ("workflow", wf["workflow_id"])]
            files = []
            for kind, target in targets:
                for filename, content in (("note.txt", data),
                                          ("comic.cbz", make_cbz())):
                    sid = upload(self.r, self.owner, kind, target,
                                 filename, content)
                    pv = preview(self.r, self.owner, sid)
                    files.append((kind, target, filename, content,
                                  commit(self.r, self.owner, sid,
                                         pv["sha256"])["file_id"]))

            def committed():
                return tuple(tuple(tuple(row) for row in self.r.db.execute(
                    f"SELECT * FROM {table} ORDER BY 1"))
                    for table in ("intake_files", "intake_originals", "messages"))

            before = committed()
            self.assertEqual(self.counts(), (6, 6))
            for e2ee, visibility in ((0, "public-read"), (1, "private")):
                with self.subTest(e2ee=e2ee, visibility=visibility):
                    # All staged uploads are uncommitted; authorized boundary
                    # touch must still clear those plaintext chunks/cache.
                    sessions = [upload(self.r, self.owner, kind, target,
                                       "staged.txt", b"Uncommitted text.")
                                for kind, target in targets]
                    preview(self.r, self.owner, sessions[0])
                    self.r.db.execute(
                        "UPDATE rooms SET e2ee=?, visibility=? WHERE name='ops'",
                        (e2ee, visibility))
                    self.r.db.commit()
                    with self.assertRaises(PermissionError):
                        dispatch(self.r, outsider_token, "file_intake_get",
                                 {"file_id": files[0][-1]})
                    self.assertEqual(committed(), before)
                    self.assertEqual(self.r.db.execute(
                        "SELECT COUNT(*) FROM intake_sessions").fetchone()[0], 3)

                    for kind, target, filename, content, fid in files:
                        target_args = {"target_kind": kind, "target_id": target}
                        routes = [
                            ("file_intake_list", target_args),
                            ("file_intake_get", {"file_id": fid}),
                            ("file_intake_download", {"file_id": fid}),
                            ("file_intake_delete", {"file_id": fid}),
                            ("file_intake_begin", {**target_args,
                             "filename": "new.txt", "size": 10})]
                        if filename == "comic.cbz":
                            routes.append(("file_intake_page",
                                           {"file_id": fid, "page": 0}))
                        for method, args in routes:
                            with self.subTest(method=method, target=kind):
                                with self.assertRaises(PermissionError):
                                    dispatch(self.r, self.token, method, args)
                                self.assertEqual(committed(), before)

                    for table in ("intake_sessions", "intake_chunks"):
                        self.assertEqual(self.r.db.execute(
                            f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
                    self.assertFalse(any(key[0] in sessions
                                         for key in intake_mod._PARSE_CACHE))
                    self.r.db.execute(
                        "UPDATE rooms SET e2ee=0, visibility='private' "
                        "WHERE name='ops'")
                    self.r.db.commit()
                    for kind, target, filename, content, fid in files:
                        self.assertEqual(len(list_files(
                            self.r, self.owner, kind, target)), 2)
                        if filename == "note.txt":
                            self.assertIn(data.decode(), get_file(
                                self.r, self.owner, fid)["text"])
                        else:
                            self.assertEqual(cbz_page(
                                self.r, self.owner, fid, page=0)["content_type"],
                                "image/png")
                        self.assertEqual(base64.b64decode(download_original(
                            self.r, self.owner, fid)["data"]), content)

            # Explicit authorized deletion in an eligible room still removes
            # only the named attachment; ordinary reads remain available.
            fid = files[0][-1]
            self.assertTrue(dispatch(self.r, self.token, "file_intake_delete",
                                     {"file_id": fid})["ok"])
            self.assertEqual(self.counts(), (5, 5))
            with self.assertRaises(ValueError):
                get_file(self.r, self.owner, fid)
            self.assertEqual(base64.b64decode(download_original(
                self.r, self.owner, files[1][-1])["data"]), files[1][-2])

    def test_staged_fence_leaves_committed_attachment_intact(self):
        data = b"Already committed, never silently erase this."
        _, out = self.attach("keep.txt", data)
        fid = out["file_id"]
        for e2ee, visibility in ((0, "public-read"), (1, "private")):
            for method in ("file_intake_chunk", "file_intake_preview",
                           "file_intake_commit"):
                with self.subTest(method=method, visibility=visibility):
                    raw = b"Uncommitted synthetic text."
                    sid = upload(self.r, self.owner, "room", "ops",
                                 "staged.txt", raw)
                    pv = preview(self.r, self.owner, sid)
                    self.r.db.execute(
                        "UPDATE rooms SET e2ee=?, visibility=? WHERE name='ops'",
                        (e2ee, visibility))
                    self.r.db.commit()
                    args = {"session_id": sid}
                    if method == "file_intake_chunk":
                        args.update(idx=0, data=base64.b64encode(raw).decode())
                    elif method == "file_intake_commit":
                        args["sha256"] = pv["sha256"]
                    with self.assertRaises(PermissionError):
                        dispatch(self.r, self.token, method, args)
                    self.assertEqual(self.counts(), (1, 1))
                    for table in ("intake_sessions", "intake_chunks"):
                        self.assertEqual(self.r.db.execute(
                            f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
                    self.assertFalse(any(key[0] == sid
                                         for key in intake_mod._PARSE_CACHE))
                    self.r.db.execute(
                        "UPDATE rooms SET e2ee=0, visibility='private' "
                        "WHERE name='ops'")
                    self.r.db.commit()
                    self.assertIn(data.decode(), get_file(
                        self.r, self.owner, fid)["text"])
                    self.assertEqual(base64.b64decode(download_original(
                        self.r, self.owner, fid)["data"]), data)

    def test_fb2_zip_accepted(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("book.fb2", FB2)
        pv, out = self.attach("book.fb2.zip", buf.getvalue())
        self.assertEqual(pv["format"], "zip")
        self.assertIn("FB2 body", get_file(
            self.r, self.owner, out["file_id"])["text"])
        self.assertEqual(parse("book.fb2.zip", buf.getvalue())["format"],
                         "zip")

    def test_zip_cumulative_text_budget(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for i in range(20):
                z.writestr(f"doc{i}.txt",
                           f"MARKER{i} " + "x" * 300_000)
        r = parse("many.zip", buf.getvalue())
        self.assertLessEqual(len(r["text"]), intake_mod.MAX_TEXT)
        self.assertIn("archive text cap", r["text"])
        self.assertNotIn("MARKER19", r["text"])
        self.assertTrue(r["truncated"])

    def test_originals_playable_viewable_retrievable(self):
        # Audio: label before attach, ranged download reassembles.
        data = make_mp3()
        pv, out = self.attach("song.mp3", data)
        self.assertTrue(pv["has_original"])
        self.assertIn("playable", pv["original_label"])
        row = list_files(self.r, self.owner, "room", "ops")[0]
        self.assertTrue(row["has_original"])
        self.assertIn("playable", row["original_label"])
        got, offset = b"", 0
        while True:
            part = download_original(self.r, self.owner, out["file_id"],
                                     offset=offset, limit=1000)
            self.assertEqual(part["content_type"], "audio/mpeg")
            got += base64.b64decode(part["data"])
            offset += len(base64.b64decode(part["data"]))
            if not part["more"]:
                break
        self.assertEqual(got, data)
        via = dispatch(self.r, self.token, "file_intake_download",
                       {"file_id": out["file_id"], "offset": 0,
                        "limit": 10})
        self.assertEqual(base64.b64decode(via["data"]), data[:10])
        with self.assertRaises(PermissionError):
            download_original(self.r, self.outsider, out["file_id"])
        # Image viewable, DjVu retrievable, HTML octet-stream.
        pv, img = self.attach("pic.png", make_png())
        self.assertIn("viewable", pv["original_label"])
        self.assertEqual(download_original(
            self.r, self.owner, img["file_id"])["content_type"],
            "image/png")
        pv, dj = self.attach("doc.djvu", make_djvu())
        self.assertIn("downloadable", pv["original_label"])
        self.assertEqual(download_original(
            self.r, self.owner, dj["file_id"])["content_type"],
            "image/vnd.djvu")
        _pv, html = self.attach("page.html", HTML_DOC.encode())
        self.assertEqual(download_original(
            self.r, self.owner, html["file_id"])["content_type"],
            "application/octet-stream")
        # Delete removes the original too.
        delete_file(self.r, self.owner, img["file_id"])
        with self.assertRaises(ValueError):
            download_original(self.r, self.owner, img["file_id"])
        left = self.r.db.execute(
            "SELECT COUNT(*) FROM intake_originals WHERE file_id=?",
            (img["file_id"],)).fetchone()[0]
        self.assertEqual(left, 0)

    def test_cbz_pages_viewable_in_natural_order(self):
        pv, out = self.attach("comic.cbz", make_cbz())
        self.assertIn("viewable", pv["original_label"])
        names = [cbz_page(self.r, self.owner, out["file_id"], page=i)
                 ["filename"] for i in range(3)]
        self.assertEqual(names, ["page1.png", "page2.png", "page10.png"])
        first = cbz_page(self.r, self.owner, out["file_id"], page=0,
                         limit=10)
        self.assertEqual(first["content_type"], "image/png")
        self.assertEqual(first["pages"], 3)
        got, offset = b"", 0
        while True:
            part = cbz_page(self.r, self.owner, out["file_id"], page=0,
                            offset=offset, limit=64)
            chunk = base64.b64decode(part["data"])
            got += chunk; offset += len(chunk)
            if not part["more"]:
                break
        self.assertEqual(got, make_png(200, 300))
        with self.assertRaises(PermissionError):
            cbz_page(self.r, self.outsider, out["file_id"], page=0)
        with self.assertRaises(ValueError):
            cbz_page(self.r, self.owner, out["file_id"], page=99)

    def test_legacy_metadata_only_label_and_backfill(self):
        data = b"Legacy attachment body text here."
        _pv, out = self.attach("old.txt", data)
        self.r.db.execute("DELETE FROM intake_originals WHERE file_id=?",
                          (out["file_id"],))
        self.r.db.commit()
        row = list_files(self.r, self.owner, "room", "ops")[0]
        self.assertFalse(row["has_original"])
        self.assertIn("Metadata only", row["original_label"])
        self.assertIn("not playable/viewable", row["original_label"])
        with self.assertRaises(ValueError) as cm:
            download_original(self.r, self.owner, out["file_id"])
        self.assertIn("metadata only", str(cm.exception))
        _pv, again = self.attach("old.txt", data)
        self.assertTrue(again["duplicate"])
        self.assertTrue(again["has_original"])
        self.assertEqual(base64.b64decode(download_original(
            self.r, self.owner, out["file_id"])["data"]), data)

    def test_cross_room_global_cap(self):
        first = b"Global cap first body text here."
        self.attach("a.txt", first)
        self.r.create_room(self.owner, "ops2")
        old = intake_mod.MAX_GLOBAL_BYTES
        intake_mod.MAX_GLOBAL_BYTES = len(first) + 10
        try:
            with self.assertRaises(ValueError) as cm:
                self.attach("b.txt", b"Global cap second body, longer.",
                            target="ops2")
            self.assertIn("across all rooms", str(cm.exception))
        finally:
            intake_mod.MAX_GLOBAL_BYTES = old

    def test_parse_cache_never_outlives_purge(self):
        sid = upload(self.r, self.owner, "room", "ops", "c.txt",
                     b"Cache purge body text here.")
        real = intake_mod.parse
        def purging_parse(name, data):
            parsed = real(name, data)
            with self.r.lock:
                intake_mod._purge_session(self.r, sid)
            return parsed
        intake_mod.parse = purging_parse
        try:
            with self.assertRaises(ValueError):
                preview(self.r, self.owner, sid)
        finally:
            intake_mod.parse = real
        self.assertFalse([k for k in intake_mod._PARSE_CACHE
                          if k[0] == sid])

    def test_magic_sniff_wins_over_wrong_extension(self):
        self.assertEqual(parse("a.zip", make_docx())["format"], "docx")
        self.assertEqual(parse("a.zip", make_cbz())["format"], "cbz")
        self.assertEqual(parse("a.zip", make_epub())["format"], "epub")
        self.assertEqual(parse("a.txt", make_pdf())["format"], "pdf")
        self.assertEqual(parse("a.png", make_jpg())["format"], "jpg")
        self.assertEqual(parse("shared", b"Plain shared text body here.")
                         ["format"], "txt")
        # Alias labels survive sniffing.
        self.assertEqual(parse("book.azw3", make_mobi())["format"], "azw3")
        self.assertEqual(parse("song.m4a", make_m4b())["format"], "m4a")
        self.assertEqual(parse("song.m4b", make_m4b())["format"], "m4b")


if __name__ == "__main__":
    unittest.main()
