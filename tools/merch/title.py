#!/usr/bin/env python3
"""Set the design's name into the design, in cracked screen-print type.

A monster made of envelopes is a good drawing and a bad joke, because the
joke is "rent is due" and the drawing cannot say so. Four of the five
designs have that problem: the one that reads at a glance is Low Battery,
and it reads because a drained battery is a symbol everyone already
knows. The others are a snarling face with a gold grill, five times.

Type fixes it, and type is the one thing an image model cannot be
trusted with -- ask for lettering and it invents letters. So the art is
generated without any, and the words are set here, from a real font, at
full print resolution. Correct spelling by construction.

The distressing is the point of doing it in pixels rather than just
drawing clean text on top. A 90s bootleg tee is cracked where the ink
has worn off the shirt, so the glyphs are eaten into by noise at two
scales -- coarse flakes and fine speckle -- and given the same heavy
black keyline the characters carry, so the lettering belongs to the same
print rather than sitting on it like a caption.
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy import ndimage

FONT = "/usr/share/fonts/truetype/roboto/hinted/RobotoCondensed-Bold.ttf"

GOLD = (232, 179, 60)
ART_SHARE = 0.72       # of the canvas height, before the title band
TRACK = 0.07           # letter-spacing, as a fraction of cap height
STROKE_FRAC = 0.0016   # the keyline: thinner than the art's, so the word stays gold


def _distress(mask: np.ndarray, seed: int, strength: float = 0.30
              ) -> np.ndarray:
    """Eat into a glyph mask the way worn plastisol breaks up.

    `strength` is the share of ink taken away, so 0 leaves the letter
    solid and 1 is the most the two noise fields can remove. The first
    version of this had the threshold the other way round and took away
    86% of every glyph at the lowest setting, then propped the remains up
    with a flat 45% floor. The letters survived, so it looked like a
    colour problem rather than a bug: gold, green and pink all came back
    as the same dull olive, because what the eye was averaging was mostly
    the black backing showing through.
    """
    rng = np.random.default_rng(seed)
    h, w = mask.shape
    out = mask.astype(np.float32)

    for scale, cut in ((28, 0.56), (7, 0.62)):
        small = rng.random((max(h // scale, 2), max(w // scale, 2)))
        field = np.asarray(Image.fromarray((small * 255).astype(np.uint8))
                           .resize((w, h), Image.BICUBIC)) / 255.0
        out *= np.where(field > cut * strength, 1.0, 0.0)

    return out


def _text_layer(word: str, size: tuple[int, int], cap: int,
                seed: int) -> Image.Image:
    w, h = size
    font = ImageFont.truetype(FONT, cap)
    track = int(cap * TRACK)

    widths = [font.getbbox(c)[2] - font.getbbox(c)[0] for c in word]
    total = sum(widths) + track * (len(word) - 1)
    if total > w * 0.92:                       # fit, never overflow
        cap = int(cap * (w * 0.92) / total)
        font = ImageFont.truetype(FONT, cap)
        track = int(cap * TRACK)
        widths = [font.getbbox(c)[2] - font.getbbox(c)[0] for c in word]
        total = sum(widths) + track * (len(word) - 1)

    flat = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(flat)
    x = (w - total) // 2
    top = (h - cap) // 2
    for ch, cw in zip(word, widths):
        d.text((x - font.getbbox(ch)[0], top), ch, font=font, fill=255)
        x += cw + track

    clean = np.asarray(flat) > 128
    worn = _distress(clean, seed)

    # The keyline is struck from the CLEAN letterform and the gold is
    # distressed on top of it. Distressing both together was the first
    # attempt and it read as muddy olive: the cracks let the heavy black
    # backing through everywhere at once, and the word lost its colour.
    # Done this way the letter keeps its shape and the cracks read as
    # black showing through worn gold, which is what they are.
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    layer.paste(Image.new("RGB", (w, h), (0, 0, 0)), (0, 0),
                Image.fromarray((clean * 255).astype(np.uint8)))
    layer.paste(Image.new("RGB", (w, h), GOLD), (0, 0),
                Image.fromarray((worn * 255).astype(np.uint8)))
    return layer


def _keyline(layer: Image.Image, width: int) -> Image.Image:
    a = np.asarray(layer.getchannel("A")) > 110
    grown = ndimage.binary_dilation(
        a, ndimage.generate_binary_structure(2, 2), iterations=width)
    edge = ndimage.uniform_filter(grown.astype(np.float32), size=3)
    back = Image.fromarray(
        np.dstack([np.zeros(a.shape + (3,), np.uint8),
                   (np.clip(edge, 0, 1) * 255).astype(np.uint8)]), "RGBA")
    back.alpha_composite(layer)
    return back


def add_title(src: str, word: str, out: str, seed: int = 7) -> dict:
    """Re-lay a finished transparent design with its name beneath it."""
    art = Image.open(src).convert("RGBA")
    side = max(art.size)

    box = art.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    if box:
        art = art.crop(box)

    band = int(side * (1 - ART_SHARE))
    room = side - band
    s = min(room * 0.96 / art.height, side * 0.96 / art.width)
    art = art.resize((round(art.width * s), round(art.height * s)),
                     Image.LANCZOS)

    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.alpha_composite(art, ((side - art.width) // 2,
                                 int(room * 0.5 - art.height * 0.5)))

    cap = int(band * 0.62)
    layer = _text_layer(word.upper(), (side, band), cap, seed)
    layer = _keyline(layer, max(1, round(side * STROKE_FRAC)))
    canvas.alpha_composite(layer, (0, room - int(band * 0.06)))

    canvas.save(out, dpi=(300, 300))
    return {"out": out, "word": word.upper(), "size": canvas.size}


if __name__ == "__main__":
    import sys
    add_title(sys.argv[1], sys.argv[2], sys.argv[3])
