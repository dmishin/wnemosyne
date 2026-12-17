"""Draws the app icon (two stacked flashcards on a blue tile) as SVG, PNG and ICO.
Run: python tools/make_icons.py
"""
import os
from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
BG, BACK, FRONT, MARK = "#3b6ea8", "#c9d9ec", "#ffffff", "#3b6ea8"

SVG = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
  <rect width="512" height="512" rx="112" fill="{BG}"/>
  <rect x="150" y="96" width="250" height="300" rx="28" fill="{BACK}" transform="rotate(10 275 246)"/>
  <rect x="112" y="124" width="250" height="300" rx="28" fill="{FRONT}"/>
  <rect x="156" y="190" width="162" height="26" rx="13" fill="{MARK}"/>
  <rect x="156" y="250" width="118" height="26" rx="13" fill="{MARK}" opacity=".55"/>
  <rect x="156" y="310" width="140" height="26" rx="13" fill="{MARK}" opacity=".55"/>
</svg>
"""


def png(size):
    s = 4  # supersample
    n = 512 * s
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, n - 1, n - 1), 112 * s, fill=BG)
    back = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    ImageDraw.Draw(back).rounded_rectangle((150 * s, 96 * s, 400 * s, 396 * s), 28 * s, fill=BACK)
    back = back.rotate(-10, center=(275 * s, 246 * s), resample=Image.BICUBIC)
    im.alpha_composite(back)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((112 * s, 124 * s, 362 * s, 424 * s), 28 * s, fill=FRONT)
    light = (59, 110, 168, 140)
    d.rounded_rectangle((156 * s, 190 * s, 318 * s, 216 * s), 13 * s, fill=MARK)
    d.rounded_rectangle((156 * s, 250 * s, 274 * s, 276 * s), 13 * s, fill=light)
    d.rounded_rectangle((156 * s, 310 * s, 296 * s, 336 * s), 13 * s, fill=light)
    return im.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    with open(os.path.join(OUT, "icon.svg"), "w", encoding="utf-8") as f:
        f.write(SVG)
    big = png(512)
    big.save(os.path.join(OUT, "icon-512.png"))
    png(192).save(os.path.join(OUT, "icon-192.png"))
    big.save(os.path.join(OUT, "favicon.ico"), sizes=[(n, n) for n in (16, 32, 48, 256)])
