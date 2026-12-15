#!/usr/bin/env python3
"""Turn a generated design into files a print-on-demand service will take.

Two things stand between an image generator's output and a printable
garment file, and neither is cosmetic.

The background. The art is drawn on black because black makes the neon
read, but a PNG with a black square in it prints a black square. On a
black shirt nobody notices; on heather grey it is a disaster, and that is
the garment that sells. So the background has to become transparent --
and the obvious way to do it, keying out every dark pixel, destroys the
design. This style is built on thick black outlines. Key by colour and
the outlines go with the background, leaving a monster made of floating
coloured shapes.

What distinguishes the background from the outlines is not colour but
position: the background is the dark region that reaches the edge of the
frame. So the dark pixels are labelled into connected regions and only
the regions touching the border are cut. An outline enclosed by the
drawing keeps every pixel. The cut is also a ramp rather than a switch,
because these designs glow: the halo around a character fades into the
black over tens of pixels, and a hard threshold would slice it off at a
visible contour line. Alpha rises with luminance across that band, so the
glow fades out the way it was drawn.

The size. A 1024px design printed 12 inches wide is 85 DPI, and POD
services want 150 minimum. Upscaling cannot add detail that was never
generated -- the honest fix is to generate larger -- but flat art with
heavy outlines survives it far better than a photograph does, so long as
it is done in 2x steps with a little sharpening between them rather than
one jump. One big resample turns crisp outlines into grey mush; stepping
keeps the edges. The output is still an upscale and is marked as such.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage

# Distance from the background's own colour, over which the background
# fades out. Below LO is certainly background; above HI is certainly
# drawing; between them is the glow, and alpha ramps across it. In RGB
# units, so a flat grey step of n reads as about 1.7n here.
LO, HI = 10.0, 78.0

TARGET = 4500          # px on the long edge: 15in at 300 DPI
PAD_FRAC = 0.02        # breathing room around the art in the final file
STROKE_FRAC = 0.004    # outer contour, as a fraction of the long edge


def background_alpha(rgb: np.ndarray) -> np.ndarray:
    """Alpha for one design: 0 on the frame's own background, 255 on the
    drawing, ramped across the glow or paper grain between them.

    Keyed on distance from the background's own colour rather than on
    darkness. The first designs were drawn on black and luminance was the
    same measurement, but a vintage screen-print look often arrives on
    cream or flat grey instead, and a darkness test keys those exactly
    backwards -- it would cut the artwork and keep the paper. The colour
    is read from the frame's border, which is background by construction
    whatever it happens to be.
    """
    border = np.concatenate([rgb[0, :], rgb[-1, :], rgb[:, 0], rgb[:, -1]])
    bg = np.median(border, axis=0)
    dist = np.sqrt(((rgb - bg) ** 2).sum(axis=2))

    near = dist < HI
    labels, n = ndimage.label(near)           # 4-connectivity: a diagonal
    if n == 0:                                # touch is not a leak path
        return np.full(dist.shape, 255, np.uint8)

    edge = np.concatenate([labels[0, :], labels[-1, :],
                           labels[:, 0], labels[:, -1]])
    outer = np.isin(labels, np.unique(edge[edge > 0]))

    ramp = np.clip((dist - LO) / (HI - LO), 0.0, 1.0)
    alpha = np.where(outer, ramp, 1.0)
    return (alpha * 255).round().astype(np.uint8)


def despeckle(alpha: np.ndarray, min_frac: float = 0.0002) -> np.ndarray:
    """Drop stray opaque specks before anything is drawn around them.

    Halftone shading puts bright dots inside the glow, out beyond the
    character's silhouette. Each is too bright to read as background, so
    each survives the key as its own tiny island -- harmless until the
    contour pass wraps every one of them in black and the design arrives
    fringed with blocky noise. Anything below a fraction of the frame is
    shading, not drawing, and goes.
    """
    solid = alpha > 110
    labels, n = ndimage.label(solid, ndimage.generate_binary_structure(2, 2))
    if n == 0:
        return alpha
    areas = np.bincount(labels.ravel())
    areas[0] = 0
    keep = np.isin(labels, np.flatnonzero(areas >= min_frac * solid.size))
    return np.where(keep | ~solid, alpha, 0).astype(np.uint8)


def contour(im: Image.Image, width: int) -> Image.Image:
    """Put a black outline back around the silhouette.

    Keying by connected region is right, and it costs one thing: the
    outline drawn around the outside of the character is itself dark and
    does touch the frame, so it leaves with the background. Nothing is
    lost on a black shirt -- that outline was black on black and no one
    could see it -- but on heather grey the design arrives as flat
    coloured shapes with nothing holding them in, which is not what was
    drawn.

    So it is drawn again, as a solid contour of the silhouette. Black,
    which means it is invisible on a dark garment and does the work on a
    light one, so a single file is correct on every colour the shop
    sells. This is also simply how the style is built: a sticker sits in
    a heavy keyline.
    """
    a = np.asarray(im.getchannel("A")) > 110
    grown = ndimage.binary_dilation(
        a, ndimage.generate_binary_structure(2, 2), iterations=width)
    # Soften by one pixel so the contour does not come out stair-stepped
    # at this size; it is about to be enlarged several times over.
    edge = ndimage.uniform_filter(grown.astype(np.float32), size=3)
    back = Image.fromarray(
        np.dstack([np.zeros(a.shape + (3,), np.uint8),
                   (np.clip(edge, 0, 1) * 255).astype(np.uint8)]), "RGBA")
    back.alpha_composite(im)
    return back


def trim(im: Image.Image) -> Image.Image:
    """Crop to the drawing, then pad it back to square. A design centred
    by the generator is rarely centred in its own bounding box, and a POD
    template places the file's edges, not the character."""
    box = im.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    if box:
        im = im.crop(box)
    side = int(max(im.size) * (1 + 2 * PAD_FRAC))
    out = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    out.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    return out


def upscale(im: Image.Image, target: int) -> Image.Image:
    """Double, sharpen, repeat. See the module docstring."""
    while max(im.size) * 2 <= target:
        im = im.resize((im.width * 2, im.height * 2), Image.LANCZOS)
        im = im.filter(ImageFilter.UnsharpMask(radius=1.6, percent=55,
                                               threshold=2))
    if max(im.size) != target:
        s = target / max(im.size)
        im = im.resize((round(im.width * s), round(im.height * s)),
                       Image.LANCZOS)
        im = im.filter(ImageFilter.UnsharpMask(radius=1.2, percent=40,
                                               threshold=2))
    return im


def prepare(src: str, out_dir: str, target: int = TARGET) -> dict:
    name = Path(src).stem
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    im = Image.open(src).convert("RGB")
    rgb = np.asarray(im).astype(np.float32)

    cut = Image.fromarray(
        np.dstack([np.asarray(im), despeckle(background_alpha(rgb))]), "RGBA")
    cut = contour(cut, max(1, round(max(im.size) * STROKE_FRAC)))
    cut = upscale(trim(cut), target)

    tp = out / f"{name}_transparent.png"
    cut.save(tp, dpi=(300, 300))

    # Same file flattened back onto black, for dark garments and for the
    # shop listing, so the two can never drift apart.
    flat = Image.new("RGBA", cut.size, (0, 0, 0, 255))
    flat.alpha_composite(cut)
    bp = out / f"{name}_black.png"
    flat.convert("RGB").save(bp, dpi=(300, 300))

    opaque = int((np.asarray(cut.getchannel("A")) > 8).sum())
    return {"transparent": str(tp), "black": str(bp), "size": cut.size,
            "coverage": round(100 * opaque / (cut.width * cut.height), 1)}


if __name__ == "__main__":
    dst = sys.argv[-1]
    for s in sys.argv[1:-1]:
        r = prepare(s, dst)
        print(f"{Path(s).name:<22} -> {r['size'][0]}x{r['size'][1]}  "
              f"{r['coverage']}% ink  {Path(r['transparent']).name}")
