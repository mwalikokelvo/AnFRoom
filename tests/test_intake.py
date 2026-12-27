"""Drag-drop intake: parsers, guards, room boundary, journey.
Synthetic fixtures only, generated in-test."""
import base64, os, unittest

from kevoroom import Room
from kevoroom.intake import (IntakeError, MAX_FILE, begin, cancel, chunk,
                             commit, get_file, list_files, parse, preview)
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
def make_epub(title="Synthetic EPUB", bomb=False, drm=False, script=False):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype","application/epub+zip")
        z.writestr("META-INF/container.xml",'<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf"/></rootfiles></container>')
        if drm: z.writestr("META-INF/encryption.xml","<encryption/>")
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


if __name__ == "__main__":
    unittest.main()
