"""Build the Vocabist brand assets from the approved logo. Nothing is drawn: every output is
the approved artwork itself, losslessly re-encoded, with only background pixels removed, or
scaled uniformly onto a plain canvas of the logo's own background colour.

Input (never modified):
  frontend/assets/brand/source/vocabist-logo-original.jpg   the exact file the owner supplied

Outputs:
  frontend/assets/brand/vocabist-logo-master.png   lossless PNG of the original pixels (1536 x 512)
  frontend/assets/brand/vocabist-logo.png           background removed, empty margin trimmed
  frontend/assets/icon.png                          1024 launcher icon (logo on its background)
  frontend/assets/adaptive-icon.png                 1024 adaptive-icon foreground (transparent)
  frontend/assets/splash-icon.png                   splash image (transparent, full resolution)
  frontend/assets/favicon.png                       48 web favicon
  frontend/assets/brand/manifest.json               hashes, sizes, background colour, checks
  previews in --preview-dir (not committed): the launcher icon at real sizes

Run: python scripts/brand/make_brand_assets.py [--preview-dir DIR]   (needs Pillow)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from statistics import median

from PIL import Image, ImageChops, ImageDraw

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ASSETS = os.path.join(ROOT, "frontend", "assets")
BRAND = os.path.join(ASSETS, "brand")
ORIGINAL = os.path.join(BRAND, "source", "vocabist-logo-original.jpg")
ORIGINAL_SHA256 = "19624da906dd9985eb09838e62264fefb8cad4643cfa1b770735dbff59c751e0"

# A pixel is background when every channel is within this distance of the background colour.
# Logo strokes (navy, gold) are far outside it; only the plain ivory field and JPEG noise in it match.
BG_TOLERANCE = 14
TRIM_MARGIN = 0.04            # empty border kept around the artwork after trimming, of its height
ADAPTIVE_WIDTH = 0.58         # adaptive foreground: logo width / canvas (fits the 66 dp safe circle)
LEGACY_WIDTH = 0.86           # legacy square icon: logo width / canvas


def sha(path: str) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def background_colour(img: Image.Image) -> tuple[int, int, int]:
    w, h = img.size
    px = img.load()
    border = [px[x, y] for x in range(w) for y in (0, 1, 2, h - 3, h - 2, h - 1)]
    border += [px[x, y] for y in range(h) for x in (0, 1, 2, w - 3, w - 2, w - 1)]
    return tuple(int(median(c[i] for c in border)) for i in range(3))


def is_bg(c, bg) -> bool:
    return max(abs(c[0] - bg[0]), abs(c[1] - bg[1]), abs(c[2] - bg[2])) <= BG_TOLERANCE


def content_box(img: Image.Image, bg) -> tuple[int, int, int, int]:
    w, h = img.size
    px = img.load()
    xs, ys = [], []
    for y in range(h):
        for x in range(w):
            if not is_bg(px[x, y], bg):
                xs.append(x)
                ys.append(y)
    x0, x1, y0, y1 = min(xs), max(xs) + 1, min(ys), max(ys) + 1
    m = round((y1 - y0) * TRIM_MARGIN)
    return max(0, x0 - m), max(0, y0 - m), min(w, x1 + m), min(h, y1 + m)


def without_background(img: Image.Image, bg) -> Image.Image:
    """Background pixels become fully transparent; every other pixel keeps its exact colour."""
    out = img.convert("RGBA")
    px = out.load()
    w, h = out.size
    for y in range(h):
        for x in range(w):
            r, g, b, _ = px[x, y]
            if is_bg((r, g, b), bg):
                px[x, y] = (r, g, b, 0)
    return out


def scaled(img: Image.Image, width: int) -> Image.Image:
    """Uniform scale (aspect ratio kept)."""
    h = round(img.height * width / img.width)
    return img.resize((width, h), Image.LANCZOS)


def on_canvas(art: Image.Image, size: int, frac: float, fill) -> Image.Image:
    canvas = Image.new("RGBA", (size, size), fill)
    a = scaled(art, round(size * frac))
    canvas.alpha_composite(a, ((size - a.width) // 2, (size - a.height) // 2))
    return canvas


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview-dir")
    args = ap.parse_args()

    assert sha(ORIGINAL) == ORIGINAL_SHA256, "the original logo file has changed"
    original = Image.open(ORIGINAL)
    original.load()
    rgb = original.convert("RGB")
    assert rgb.size == (1536, 512), rgb.size

    # 1. lossless master: exactly the decoded original pixels
    master_path = os.path.join(BRAND, "vocabist-logo-master.png")
    rgb.save(master_path, optimize=True)
    assert ImageChops.difference(Image.open(master_path).convert("RGB"), rgb).getbbox() is None

    bg = background_colour(rgb)
    box = content_box(rgb, bg)
    crop = rgb.crop(box)  # only empty background is trimmed; the artwork is whole

    # 2. background-only removal; check that no non-background pixel changed
    clear = without_background(crop, bg)
    cpx, opx = clear.load(), crop.load()
    changed = sum(1 for y in range(crop.height) for x in range(crop.width)
                  if cpx[x, y][3] == 255 and cpx[x, y][:3] != opx[x, y])
    removed = sum(1 for y in range(crop.height) for x in range(crop.width) if cpx[x, y][3] == 0)
    assert changed == 0
    logo_path = os.path.join(BRAND, "vocabist-logo.png")
    clear.save(logo_path, optimize=True)

    bg_rgba = (*bg, 255)
    # 3. launcher and web icons: the artwork scaled uniformly onto its own background colour
    icon = on_canvas(clear, 1024, LEGACY_WIDTH, bg_rgba)
    icon.convert("RGB").save(os.path.join(ASSETS, "icon.png"), optimize=True)
    adaptive = on_canvas(clear, 1024, ADAPTIVE_WIDTH, (0, 0, 0, 0))
    adaptive.save(os.path.join(ASSETS, "adaptive-icon.png"), optimize=True)
    splash = clear.copy()
    splash.save(os.path.join(ASSETS, "splash-icon.png"), optimize=True)
    fav = on_canvas(clear, 48, 0.92, bg_rgba)
    fav.convert("RGB").save(os.path.join(ASSETS, "favicon.png"), optimize=True)

    manifest = {
        "approved": "Final approved Vocabist logo, supplied by the owner. Locked: only the owner can change it.",
        "original": {"path": "frontend/assets/brand/source/vocabist-logo-original.jpg", "sha256": ORIGINAL_SHA256,
                     "format": original.format, "size": list(rgb.size)},
        "background_rgb": list(bg),
        "background_hex": "#%02X%02X%02X" % bg,
        "background_tolerance": BG_TOLERANCE,
        "trim_box": list(box),
        "checks": {"master_pixels_identical": True, "non_background_pixels_changed": changed,
                   "background_pixels_removed": removed},
        "outputs": {},
    }
    for rel in ["brand/vocabist-logo-master.png", "brand/vocabist-logo.png", "icon.png", "adaptive-icon.png",
                "splash-icon.png", "favicon.png"]:
        p = os.path.join(ASSETS, rel)
        im = Image.open(p)
        manifest["outputs"][rel] = {"size": list(im.size), "mode": im.mode, "sha256": sha(p)}
    with open(os.path.join(BRAND, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")

    if args.preview_dir:
        os.makedirs(args.preview_dir, exist_ok=True)
        full = Image.new("RGBA", (1024, 1024), bg_rgba)
        full.alpha_composite(adaptive)
        # what the launcher shows: the middle 72 of 108 dp, in a circle mask
        inner = full.crop((171, 171, 853, 853))
        mask = Image.new("L", inner.size, 0)
        ImageDraw.Draw(mask).ellipse((0, 0, inner.width - 1, inner.height - 1), fill=255)
        shown = Image.new("RGBA", inner.size, (0, 0, 0, 0))
        shown.paste(inner, (0, 0), mask)
        sheet = Image.new("RGBA", (48 + 72 + 144 + 192 + 50, 200), (40, 40, 40, 255))
        x = 10
        for s in (48, 72, 144, 192):
            sheet.alpha_composite(shown.resize((s, s), Image.LANCZOS), (x, 4))
            x += s + 10
        sheet.save(os.path.join(args.preview_dir, "launcher-icon-sizes.png"))
        shown.resize((48, 48), Image.LANCZOS).save(os.path.join(args.preview_dir, "launcher-48dp.png"))
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
