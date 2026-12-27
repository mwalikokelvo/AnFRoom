"""Generate Kevo Room icons (original deep-green/gold arch + key).

Draws the same mark as kevoroom/static/icon.svg with Pillow so every
platform gets real raster sizes: Windows .ico, Linux/AppImage PNGs,
Android launcher mipmaps. Run in CI; outputs are build artifacts,
never committed. Usage: make_icons.py <output-dir>
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

GREEN = (11, 61, 46, 255)
GOLD = (232, 207, 138, 255)
CREAM = (247, 241, 227, 255)


def draw(size, maskable=False):
    """Arch doorway with a key ring, centred, safe-zone aware."""
    scale = 4
    img = Image.new("RGBA", (size * scale, size * scale), GREEN)
    d = ImageDraw.Draw(img)
    s = size * scale
    pad = s * (0.20 if maskable else 0.10)
    # Rounded-square feel comes from platform masks; keep full bleed
    # so maskable/adaptive crops never show transparent corners.
    arch_w = s - 2 * pad
    left, right = pad, s - pad
    top = pad + arch_w * 0.08
    bottom = s - pad
    width = max(2, int(s * 0.035))
    # Arch: two posts + semicircle top.
    d.line([(left, bottom), (left, top + arch_w / 2)], fill=GOLD,
           width=width)
    d.line([(right, bottom), (right, top + arch_w / 2)], fill=GOLD,
           width=width)
    d.arc([left, top, right, top + arch_w], start=180, end=360,
          fill=GOLD, width=width)
    d.line([(left, bottom), (right, bottom)], fill=GOLD, width=width)
    # Key: ring + stem + tooth, centred in the doorway.
    cx, cy = s / 2, s * 0.52
    r = s * 0.085
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=CREAM,
              width=width)
    stem_end = cy + s * 0.20
    d.line([(cx, cy + r), (cx, stem_end)], fill=CREAM, width=width)
    d.line([(cx, stem_end - s * 0.05),
            (cx + s * 0.07, stem_end - s * 0.05)], fill=CREAM,
           width=width)
    d.line([(cx, stem_end), (cx + s * 0.07, stem_end)], fill=CREAM,
           width=width)
    return img.resize((size, size), Image.LANCZOS)


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "icons")
    out.mkdir(parents=True, exist_ok=True)
    for size in (16, 32, 48, 64, 128, 192, 256, 512, 1024):
        draw(size).save(out / ("icon-%d.png" % size))
    draw(512, maskable=True).save(out / "icon-maskable-512.png")
    ico_sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128),
                 (256, 256)]
    draw(256).save(out / "kevoroom.ico", sizes=ico_sizes)
    # Android legacy mipmaps (adaptive icon uses the vector drawable).
    for name, size in (("mdpi", 48), ("hdpi", 72), ("xhdpi", 96),
                       ("xxhdpi", 144), ("xxxhdpi", 192)):
        folder = out / ("mipmap-%s" % name)
        folder.mkdir(exist_ok=True)
        draw(size).save(folder / "ic_launcher.png")
        draw(size, maskable=True).save(folder / "ic_launcher_round.png")
    print("icons written to %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
