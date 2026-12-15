#!/usr/bin/env python3
"""Title cards and graded variants for the history channel.

Two things made this necessary and one made it right. Image quota ran out
after two generations, and a fabricated 1930s export document -- the
obvious third image -- is exactly the kind of asset that gets
screenshotted and passed off as archival. A typographic card cannot be
mistaken for a photograph of anything, which is the point.

The cards carry the same grain and vignette as the photographs, so they
read as part of one film rather than slides dropped into it. The graded
variant is the opening frame pushed dark and cold: the same airship, the
same shot, after the story turns. Reusing it deliberately says more than
cutting to a different ship would.
"""

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
F = Path("/usr/share/fonts/truetype/roboto/hinted")
GOLD = (190, 160, 90)


def grain(img, amount=7.0):
    a = np.asarray(img).astype(np.float32)
    n = np.random.default_rng(4).normal(0, amount, a.shape[:2])[..., None]
    return Image.fromarray(np.clip(a + n, 0, 255).astype(np.uint8))


def vignette(img, strength=0.55):
    a = np.asarray(img).astype(np.float32)
    y, x = np.mgrid[0:H, 0:W]
    r = np.sqrt(((x - W / 2) / (W / 2)) ** 2 + ((y - H / 2) / (H / 2)) ** 2)
    m = np.clip(1 - strength * np.clip(r - 0.45, 0, None) ** 1.6, 0, 1)[..., None]
    return Image.fromarray(np.clip(a * m, 0, 255).astype(np.uint8))


def card(text, out, size=150, sub=None):
    img = Image.new("RGB", (W, H), (9, 9, 10))
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(str(F / "RobotoCondensed-Bold.ttf"), size)
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= W - 180:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)

    lh = int(size * 1.08)
    top = H // 2 - (lh * len(lines)) // 2
    rw = 150
    d.line([(W // 2 - rw // 2, top - 70), (W // 2 + rw // 2, top - 70)],
           fill=GOLD, width=4)
    for i, l in enumerate(lines):
        tw = d.textlength(l, font=f)
        d.text(((W - tw) / 2, top + i * lh), l, font=f, fill=(242, 240, 236))
    bot = top + lh * len(lines) + 40
    d.line([(W // 2 - rw // 2, bot), (W // 2 + rw // 2, bot)], fill=GOLD, width=4)

    if sub:
        fs = ImageFont.truetype(str(F / "RobotoCondensed-Regular.ttf"), 46)
        sw = d.textlength(sub, font=fs)
        d.text(((W - sw) / 2, bot + 44), sub, font=fs, fill=(140, 140, 146))

    grain(vignette(img, 0.35), 5.0).save(out, quality=95)
    print("card  ->", out)


def grade(src, out, dark=0.42, cool=(0.86, 0.94, 1.12)):
    im = Image.open(src).convert("RGB")
    s = max(W / im.width, H / im.height)
    im = im.resize((int(im.width * s + 1), int(im.height * s + 1)), Image.LANCZOS)
    x, y = (im.width - W) // 2, (im.height - H) // 2
    a = np.asarray(im.crop((x, y, x + W, y + H))).astype(np.float32) * dark
    a *= np.array(cool)[None, None, :]
    img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    grain(vignette(img, 0.7), 7.0).save(out, quality=95)
    print("grade ->", out)


if __name__ == "__main__":
    d = Path("output/history/img2")
    card("NOT FOR SALE", d / "card_strategic.jpg", 168,
         "helium: a United States strategic material")
    card("AND IT BURNS", d / "card_burns.jpg", 164)
    grade(d / "ship.webp", d / "ship_dark.jpg")
