# File intake — drag, drop, read

Drop PDF, MOBI, TXT, EPUB, RTF or FB2 files into a room, a
task/errand, or a workflow job (Work tab → "Drop a book or
document"). Files queue with progress, cancel and retry; text and
metadata are previewed before anything attaches; attached files
list under the target and their extracted text is readable in-app.
The picker (tap / Enter on the drop zone) is the keyboard and
Android route; Android also accepts share-sheet sends and the
system file chooser.

How it works: original stdlib-only parsers in `kevoroom/intake.py`
(no new dependency). Bytes ride the existing JSON API as base64
chunks (256 KB), so the HTTP surface stays JSON-only — multipart
and unknown routes are still refused. Limits: 25 MB per file,
2M extracted chars, zip entry/ratio and decompression caps, XXE
refusal, script/style stripping, DOM-safe text rendering.

Boundaries, honestly:

- Encrypted (E2EE) rooms refuse intake: extracted text is
  plaintext and the server never holds the room key, so attaching
  would leak. Public rooms refuse too, like workflow jobs.
- DRM/encrypted PDF, EPUB and MOBI are refused, never bypassed.
  MOBI HUFF/CDIC compression is not readable yet and says so;
  PalmDOC and uncompressed MOBI work.
- Scanned PDFs with no text layer fail honestly (no OCR here).
- A room boundary change (visibility/E2EE/key version) mid-intake
  fences the session: preview/commit refuse and the file must be
  dropped again. Sessions belong to one member and expire in 1 h.
- Duplicates (same SHA-256, same target) attach once.
