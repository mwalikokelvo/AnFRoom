# File intake — drag, drop, read

Drop books, documents, archives, audio or images into a room, a
task/errand, or a workflow job (Work tab → "Drop a book or
document"). Files queue with progress, cancel and retry; text and
metadata are previewed before anything attaches; attached files
list under the target (paged) and their extracted text is readable
in-app with a More button past the first page. The picker (tap /
Enter on the drop zone) is the keyboard and Android route; Android
also accepts share-sheet sends and the system file chooser.
Attachments can be deleted by the member who attached them (or the
owner), which frees quota.

Formats (original stdlib-only parsers in `kevoroom/intake.py`, no
new dependency, parsed outside the room lock):

- Books/documents: PDF, MOBI/AZW/AZW3/PRC (DRM-free only), EPUB,
  TXT, RTF, FB2, DOCX, ODT, HTML/HTM, Markdown — metadata,
  chapters/sections and extracted text.
- CBZ (page inventory + dimensions) and DjVu (page metadata, plain
  TXTa text layer when present; bzz-compressed TXTz is not decoded
  yet and says so).
- ZIP archives of supported documents: safe in-memory extraction,
  per-item receipts (attached/skipped/refused with reason),
  traversal names and encrypted entries refused per item, one
  level of nested ZIP, 50-document cap, zip-bomb guards. Nothing
  is written to the filesystem.
- Audio MP3, M4A, M4B (chapters when tagged), OGG, Opus, WAV,
  FLAC: title/artist/album/track/year and duration metadata.
  Transcription is not available and is never pretended.
- Images JPG, PNG, WebP: dimensions and embedded metadata
  (EXIF/PNG text). OCR is not available; no text is claimed from
  the image itself.
- Intake keeps extracted text/metadata, not original bytes: audio
  is not playable and images/comics are not viewable from the
  attachment yet. That is the honest current boundary.
- Parked, refused by name: CBR, CB7, CHM, XPS/OXPS, LIT, PDB,
  legacy DOC, KFX, FB2.ZIP. DRM/KFX/encrypted variants of supported
  formats are refused, never bypassed (EPUB font obfuscation alone
  is not book DRM and reads normally).

How it works: bytes ride the existing JSON API as base64 chunks
(256 KB), so the HTTP surface stays JSON-only — multipart and
unknown routes are still refused. Chunked intake has its own
rate-limit bucket (360 requests/min per client; one 25 MB file is
~103 requests) and the client retries 429s honoring Retry-After;
non-intake traffic keeps its original buckets.

Limits: 25 MB per file (and per archive item), 2M extracted chars
(the `truncated` flag says when text, sections or spine entries
were cut), 8 intake sessions and 100 MB declared in flight per
member, 200 attachments per target, 512 MB of originals / 100M
extracted chars per room, zip entry/ratio and decompression caps,
whole-document XXE refusal, script/style stripping, DOM-safe text
rendering. Extracted intake text is not in room search, export or
retention sweeps yet; the delete endpoint is its removal path.

Boundaries, honestly:

- Encrypted (E2EE) rooms refuse intake: extracted text is
  plaintext and the server never holds the room key, so attaching
  would leak. Public rooms refuse too, like workflow jobs.
- Every chunk, preview and commit re-authorizes room, boundary
  generation and membership; any fence failure purges the session
  and its plaintext chunks immediately. Sessions belong to one
  member and expire in 1 h (expiry purges too).
- Sealed decision: if a room flips to E2EE or public after files
  were attached, its extracted plaintext and in-flight sessions are
  purged on the next intake touch of that room (every intake route
  refuses first, so the rows are unreadable in between).
- Scanned PDFs with no text layer fail honestly (no OCR here).
  MOBI HUFF/CDIC compression is not readable yet and says so.
- Duplicates (same SHA-256, same target) attach once; the same
  file may attach to a different target.
- Android chooser/share and the browser journey need device proof:
  `setAllowContentAccess(false)` stays (the chooser returns picked
  URIs via callback; no blanket content access), and whether the
  WebView read of a picked URI works with that guard on the target
  device is UNVERIFIED until tested there.
- `intake.js` is in the service-worker shell, so the drop section
  renders offline; attaching still needs the room server.
