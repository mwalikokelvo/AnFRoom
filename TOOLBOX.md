# Toolbox — 92 tools, honestly labelled

Census: the 92 delphitools tools from the Dec 12 study (Audio & Video 16,
Calculators 7, Colour 11, Dev Tools 9, Images & Assets 16, Other 5, PDF 6,
Print & Production 2, Social Media 4, Turbo-nerd 5, Typography & Text 11).
Ideas only; all code here is original, stdlib-only, local, no network.

Functioning honesty (Dec 27 rule): a panel is show, not a feature.

- **49 functioning** — run in `kevoroom/toolbox.py` via
  `toolbox_catalog` / `toolbox_run` and the Toolbox section in the PWA:
  subtitle convert/studio (convert+shift), timecode, waveform (WAV),
  algebra/base/encoding/scientific/time/unit calculators, colour
  atlas/blindness-simulator (approximation)/converter/contrast/gradient/
  harmony/palette/tailwind shades, cron builder, HTTP status, JSON
  formatter, JWT decoder (decode only, signature NOT verified), meta tags,
  regex tester (nested quantifiers refused), UUID, base64 image encoder,
  favicon (SVG), metadata stripper (JPEG/PNG), placeholder, SVG optimiser,
  barcode (Code 39), cipher, password generator, text scratchpad,
  matte, social cropper (crop maths, no re-encode), braille (grade-1),
  morse, NATO, document converter (basic MD/HTML), glyph browser,
  large type, line height, paper sizes, px-to-rem, text diff, text editor,
  typography calculator, word counter.
- **7 manual** — planner/reference only, labelled as such in the UI:
  Palette Collection, Tailwind Cheat Sheet, Request Builder (sends
  nothing), IPA Transcription, Shavian Transliterator, Font File
  Explorer, Paste Image.
- **36 not built** — labelled with the reason (media/PDF/image engines,
  models, QR encoder, print imposition); running one returns an honest
  error, never a fake result.

Allocation: Kevo Room is the hub (dev/ops + shared core). Other apps ship
only their slice later; no app carries all 92. Heavy WASM/models stay out
until proven offline.

Orion/Morphe boundary: store patterns only where legal — provenance
display and notify-only update check already exist
(`kevoroom/update_check.py`); no patching, paywall bypass, spoofing, or
store submission. Package `app.kevoroom` is not listed in the Orion
catalog snapshot studied Dec 11, and nothing is submitted anywhere.
