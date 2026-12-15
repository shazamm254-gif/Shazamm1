#!/usr/bin/env python3
"""Compose the two message beats instead of generating them.

Beats 4 and 5 are about a specific text message, and the viewer has to be
able to read it. An image model cannot do that: asked for a phone showing
a message, it draws convincing-looking glyphs that say nothing, which is
exactly the wrong thing for the one beat whose content IS the words. So
these two frames are composited -- a real photograph from the same shoot,
thrown out of focus and darkened, with a crisp message UI drawn over it.

That is also what the brief asks for: the on-screen text is an editor's
overlay, not text generated inside the picture.

Beat 4 is the message going out. Beat 5 is the reply coming back, which
is what "finding out they were never really gone" means. Both are drawn
in the same stylised UI rather than mimicking a real screenshot, so
nothing here can be mistaken for a photograph of a real conversation.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1920
ROOT = Path(__file__).resolve().parents[2]

FONT_DIR = Path("/usr/share/fonts/truetype/roboto/hinted")
F_BODY = FONT_DIR / "Roboto-Regular.ttf"
F_MED = FONT_DIR / "Roboto-Medium.ttf"

OUT_TINT = (10, 20, 24)
SENT_BG = (14, 111, 104)        # the kit's teal, so the brand holds across assets
SENT_FG = (255, 255, 255)
RECV_BG = (238, 240, 240)
RECV_FG = (22, 32, 31)
META = (150, 166, 168)


def font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


def backdrop(src: str) -> Image.Image:
    """The scene, pushed well out of focus and darkened, so the message
    sits in the same room as the rest of the film without competing."""
    im = Image.open(src).convert("RGB")
    # cover-fit to the canvas
    s = max(W / im.width, H / im.height)
    im = im.resize((int(im.width * s + 1), int(im.height * s + 1)), Image.LANCZOS)
    x, y = (im.width - W) // 2, (im.height - H) // 2
    im = im.crop((x, y, x + W, y + H))
    im = im.filter(ImageFilter.GaussianBlur(26))
    tint = Image.new("RGB", (W, H), OUT_TINT)
    return Image.blend(im, tint, 0.62)


def wrap(draw, text, fnt, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=fnt) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def bubble(img, draw, text, *, top, sent, fnt, max_w=740, pad=34, radius=40):
    """One message bubble. Returns the y it ends at."""
    lines = wrap(draw, text, fnt, max_w - 2 * pad)
    lh = int(fnt.size * 1.42)
    bw = max(draw.textlength(l, font=fnt) for l in lines) + 2 * pad
    bw = min(max(bw, 240), max_w)
    bh = lh * len(lines) + 2 * pad - int(fnt.size * 0.32)

    margin = 90
    x0 = W - margin - bw if sent else margin
    box = (x0, top, x0 + bw, top + bh)

    # a soft drop so the bubble lifts off the blurred plate
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (box[0], box[1] + 8, box[2], box[3] + 10), radius=radius,
        fill=(0, 0, 0, 115))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(18)))

    corners = (True, True, False, True) if sent else (True, True, True, False)
    draw.rounded_rectangle(box, radius=radius, corners=corners,
                           fill=SENT_BG if sent else RECV_BG)

    ty = top + pad - int(fnt.size * 0.16)
    for l in lines:
        draw.text((x0 + pad, ty), l, font=fnt, fill=SENT_FG if sent else RECV_FG)
        ty += lh
    return top + bh


def label(draw, text, y, *, right):
    f = font(F_MED, 30)
    w = draw.textlength(text, font=f)
    x = W - 90 - w if right else 90
    draw.text((x, y), text, font=f, fill=META)
    return y + 44


def frame_sent(bg_src: str, out: str):
    img = backdrop(bg_src).convert("RGBA")
    d = ImageDraw.Draw(img)
    f = font(F_BODY, 46)
    y = 620
    y = label(d, "YOU  ·  2 DAYS LATER", y, right=True)
    bubble(img, d, "Just making sure the quote came through — any "
                   "questions about what's included? I can hold Thursday "
                   "for you if that week still works.",
           top=y + 6, sent=True, fnt=f)
    img.convert("RGB").save(out, quality=95)
    print("wrote", out)


def frame_reply(bg_src: str, out: str):
    img = backdrop(bg_src).convert("RGBA")
    d = ImageDraw.Draw(img)
    f = font(F_BODY, 46)
    small = font(F_BODY, 42)

    y = 470
    y = label(d, "YOU", y, right=True)
    y = bubble(img, d, "Just making sure the quote came through — any "
                       "questions about what's included?",
               top=y + 6, sent=True, fnt=small)

    y = label(d, "THEM", y + 70, right=False)
    bubble(img, d, "Oh! Sorry, I meant to reply and it got away from me. "
                   "Thursday would be great.",
           top=y + 6, sent=False, fnt=f)
    img.convert("RGB").save(out, quality=95)
    print("wrote", out)


if __name__ == "__main__":
    img_dir = ROOT / "output" / "cleaning" / "img"
    plate = sys.argv[1] if len(sys.argv) > 1 else str(img_dir / "00.webp")
    frame_sent(plate, str(img_dir / "03.jpg"))
    frame_reply(plate, str(img_dir / "04.jpg"))
