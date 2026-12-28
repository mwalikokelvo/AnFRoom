# Toolbox — 92 tools, honestly labelled

Census: the 92 delphitools tools from the Dec 12 study (Audio & Video 16,
Calculators 7, Colour 11, Dev Tools 9, Images & Assets 16, Other 5, PDF 6,
Print & Production 2, Social Media 4, Turbo-nerd 5, Typography & Text 11).
Ideas only; all code here is original, stdlib-only, local, no network.

Functioning honesty (Dec 27 rule): a panel is show, not a feature.

- **85 functioning** — run in `kevoroom/toolbox.py` +
  `kevoroom/toolbox_engines.py` via `toolbox_catalog` / `toolbox_run`
  and the Toolbox section in the PWA (file picker loads a file as
  base64, Download saves result files, Record voice/screen and
  Auto-subtitle buttons use the browser's own capture/recogniser).
  The original 49 (subtitle, calculators, colour, dev, text, barcode…)
  plus the 36 that needed real engines, all original stdlib:
  - Audio/video: Audio Atlas/Extractor/Normaliser/Trimmer (WAV;
    extractor also AVI PCM/MP3), Video Atlas (GIF/AVI, MP4 metadata),
    Frame Extractor + Video Trimmer + Video to GIF (GIF / uncompressed
    AVI), Video Muter (AVI audio-stream removal), Voice/Screen
    Recorder (browser capture, server validates container),
    Auto Subtitle (browser speech recogniser → timed SRT/VTT;
    no server speech model, nothing faked).
  - Images: Palette Extractor, Pixel Picker, Image Clipper /
    Compressor / Converter / De-skewer / Splitter / Stitcher /
    Tracer (exact run-length SVG), Artwork Enhancer (classic
    autocontrast/unsharp, no AI), Background Remover (border
    flood-fill, solid backgrounds), Substrata (alpha layer
    compositor), Seamless Scroll Generator, Watermarker.
    Pixel formats: PNG/BMP/PPM/GIF decode+encode implemented here;
    JPEG is embedded into PDF but its pixels are not decoded.
  - QR Generator: byte mode, versions 1–10, levels L/M/Q/H, SVG.
  - Graph Calculator: sampled SVG plot + points.
  - PDF: Images to PDF, PDF Compressor (Flate recompression +
    orphan/metadata removal), Organiser, Page Numbers, Preflight
    (structural, not PDF/X), Rotate & Crop — reader handles classic
    xref, xref streams and object streams; encrypted PDFs refused.
  - Print/Zine Imposer: saddle-stitch booklet 2-up and 8-page
    mini-zine sheet, source pages placed as form XObjects.
  Every tool's catalogue note states its real scope; outside that
  scope it refuses with the reason instead of faking a result.
  Inputs are bounded (700 KB decoded, fits the 1 MB API body cap;
  pixel/frame/page caps against decompression bombs).
- **7 manual** — planner/reference only, labelled as such in the UI:
  Palette Collection, Tailwind Cheat Sheet, Request Builder (sends
  nothing), IPA Transcription, Shavian Transliterator, Font File
  Explorer, Paste Image.
- **0 not built.**

Allocation: Kevo Room is the hub (dev/ops + shared core). Other apps ship
only their slice later; no app carries all 92. Heavy WASM/models stay out
until proven offline.

Orion/Morphe boundary: store patterns only where legal — provenance
display and notify-only update check already exist
(`kevoroom/update_check.py`); no patching, paywall bypass, spoofing, or
store submission. Package `app.kevoroom` is not listed in the Orion
catalog snapshot studied Dec 11, and nothing is submitted anywhere.
