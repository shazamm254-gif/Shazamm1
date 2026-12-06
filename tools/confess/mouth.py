#!/usr/bin/env python3
"""Make the cast talk, without regenerating a single frame of art.

A hero still with a voice over it is a photograph with a voice over it.
What sells a talking object is the one thing the still cannot do: the
mouth moving on the words. Doing that by generating new art per episode
would cost money every episode and, worse, would let the face drift --
which is the one thing the series cannot afford.

So the mouth is animated out of the still itself. Each character has a
mouth line: an x-range and the y of the seam the model sculpted into it
-- Crisp's frown, Frank's door handle, Spin's drawer. To open the mouth,
the band of pixels just below that seam is squashed downward against its
own bottom edge, and the gap this opens at the seam is filled with dark.
Nothing outside the band moves, so the object does not wobble and the
counter underneath stays put.

Two details carry it. The drop is tapered across the x-range by a raised
cosine, so the mouth opens widest at its centre and not at all at the
corners, which is how a mouth actually opens; a flat drop reads as a
rectangle of image sliding down. And the opening is driven by the
rendered audio's own envelope rather than by a loop, so the mouth is
shut when the character is not speaking -- including in the pauses
inside a line, which is most of what makes it look deliberate.

Openness is smoothed with a short attack and a slower release. Jaws have
mass; following the raw envelope sample-for-sample chatters.
"""

from __future__ import annotations

import subprocess

import numpy as np
from PIL import Image

W, H = 1080, 1920
FPS = 25

# character -> (x0, x1, mouth seam y, band height, max drop in px)
# Measured off each fitted 1080x1920 still.
MOUTHS = {
    "crisp":    (265, 775, 1163, 150, 34),
    "frank":    (230, 735, 1032, 130, 26),   # the handle; he barely moves, and should not
    "spin":     (430, 900, 1395, 130, 26),
    "beeper":   (330, 760, 1120, 120, 26),
    "mike":     (560, 800,  985, 110, 22),
    "airfryer": None,                        # has no mouth, and must not grow one
}


def envelope(wav: str, n_frames: int, sr: int = 16000) -> np.ndarray:
    """Per-frame loudness, 0..1, from the beat's own audio."""
    raw = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", wav,
         "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"],
        capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32).astype(np.float64)
    if x.size == 0:
        return np.zeros(n_frames)
    per = max(1, int(sr / FPS))
    need = n_frames * per
    x = np.pad(x, (0, max(0, need - x.size)))[:need]
    rms = np.sqrt((x.reshape(n_frames, per) ** 2).mean(axis=1))

    loud = rms.max()
    if loud <= 1e-6:
        return np.zeros(n_frames)
    v = np.clip(rms / (loud * 0.62), 0, 1) ** 0.65   # lift the quiet consonants

    # A jaw has mass: quick to open, slower to close.
    out = np.zeros_like(v)
    cur = 0.0
    for i, t in enumerate(v):
        k = 0.55 if t > cur else 0.22
        cur += (t - cur) * k
        out[i] = cur
    return out


def _taper(width: int) -> np.ndarray:
    """Raised cosine across the mouth: full drop at the centre, none at
    the corners, so the lip curves open instead of sliding."""
    t = np.linspace(0.0, np.pi, width)
    return np.sin(t) ** 0.8


def open_mouth(base: np.ndarray, spec, amount: float) -> np.ndarray:
    """Return a copy of `base` with the mouth opened by `amount` (0..1)."""
    if spec is None or amount <= 0.004:
        return base
    x0, x1, y, band, max_drop = spec
    drop_col = (_taper(x1 - x0) * amount * max_drop)

    out = base.copy()
    region = base[y:y + band, x0:x1].astype(np.float32)   # (band, w, 3)
    bh = region.shape[0]

    rows = np.arange(bh, dtype=np.float32)[:, None]        # (band, 1)
    d = drop_col[None, :].astype(np.float32)               # (1, w)
    # squash the band into [drop, band]: source row for each output row
    denom = np.maximum(bh - d, 1.0)
    src = (rows - d) * (bh / denom)
    src_i = np.clip(np.rint(src), 0, bh - 1).astype(np.int32)

    cols = np.arange(region.shape[1])[None, :]
    moved = region[src_i, cols]                            # gather per column

    # above the squashed band is the opened mouth: dark, with a soft lip
    gap = rows < d
    shade = np.clip((d - rows) / np.maximum(d, 1.0), 0, 1)[..., None]
    dark = region * (1.0 - 0.93 * shade)
    moved = np.where(gap[..., None], dark, moved)

    out[y:y + band, x0:x1] = np.clip(moved, 0, 255).astype(np.uint8)
    return out


def animate(still: str, wav: str, seconds: float, character: str, out_mp4: str,
            zoom_to: float = 1.045) -> str:
    """Render the talking shot: mouth on the audio, plus a slow push in."""
    img = Image.open(still).convert("RGB").resize((W, H), Image.LANCZOS)
    base = np.asarray(img)
    n = max(1, int(round(seconds * FPS)))
    amp = envelope(wav, n)
    spec = MOUTHS.get(character)

    p = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18",
         "-pix_fmt", "yuv420p", out_mp4], stdin=subprocess.PIPE)

    for i in range(n):
        frame = open_mouth(base, spec, float(amp[i]))
        z = 1.0 + (zoom_to - 1.0) * (i / max(n - 1, 1))
        if z > 1.0005:
            cw, ch = int(W / z), int(H / z)
            ox, oy = (W - cw) // 2, (H - ch) // 2
            frame = np.asarray(
                Image.fromarray(frame[oy:oy + ch, ox:ox + cw])
                .resize((W, H), Image.LANCZOS))
        p.stdin.write(frame.astype(np.uint8).tobytes())

    p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError("ffmpeg failed encoding the talking shot")
    return out_mp4
