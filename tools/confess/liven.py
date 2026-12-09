#!/usr/bin/env python3
"""Bring a hero still to life, without regenerating a frame of art.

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

The smoke gets the same treatment, for a harder reason. Everything else
in these frames is allowed to be still -- a toaster at rest looks like a
toaster at rest -- but smoke cannot be. A frozen plume is the one thing
in the picture the eye refuses, because nothing it knows about smoke
permits it. So the plume is warped by a wave that travels up it: the
sway is zero where it leaves the slot and widest at the top, and its
phase lags with height, which is what makes it read as rising rather
than wagging. It is sampled with linear interpolation, since smoke
shifted in whole pixels judders.
"""

from __future__ import annotations

import subprocess

import numpy as np
from PIL import Image

W, H = 1080, 1920
FPS = 25

# character -> (x0, x1, (y at left, y at middle, y at right), band, max drop)
#
# Three y values, not one, because most of these mouths are not level.
# Spin's smile climbs 130px from left to right and Mike's handle is a
# dome; a flat seam on either cuts a straight dark line across solid
# bodywork, which is what the first pass did. The seam is a quadratic
# through the three points, so it follows the mouth the model drew.
#
# Every value measured off a grid laid over that character's own fitted
# 1080x1920 still. Guessing these from memory is what broke three of
# them: a seam 30px above Beeper's vent slot opened its gap on blank
# plastic, and read as a ruled line across his face.
MOUTHS = {
    "crisp":    (265, 775, (1175, 1152, 1172), 150, 34),
    "frank":    (230, 735, (1032, 1030, 1032), 130, 26),  # dead level, and he should barely move
    "spin":     (420, 800, (1448, 1400, 1315), 120, 24),  # climbs hard to the right
    "beeper":   (275, 740, (1168, 1142, 1158), 110, 22),
    "mike":     (385, 790, (1015,  986, 1038), 120, 24),  # the handle's dome
    "airfryer": None,                        # has no mouth, and must not grow one

    # Cats Confess. Measured on a grid over each cat's own fitted still,
    # one at a time, as the still arrives. A cat's seam bows upward in the
    # middle -- the "m" under the nose -- so the middle y is the highest
    # of the three, the opposite of Crisp's frown.
    "vincent":  (428, 633, (1153, 1121, 1150), 95, 22),
}

# character -> (x0, x1, y_top, y_base, max sway px, seconds per cycle)
# The plume only. y_base is where it leaves the object and must not move.
SMOKE = {
    "crisp": (540, 880, 20, 605, 15.0, 5.5),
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


def _seam(x0: int, x1: int, ys) -> np.ndarray:
    """One y per column: the quadratic through the three measured points."""
    yl, ym, yr = ys
    t = np.linspace(0.0, 1.0, max(x1 - x0, 1))
    return (yl * (1 - 3 * t + 2 * t * t)
            + ym * (4 * t - 4 * t * t)
            + yr * (-t + 2 * t * t))


def open_mouth(base: np.ndarray, spec, amount: float) -> np.ndarray:
    """Return a copy of `base` with the mouth opened by `amount` (0..1).

    The band follows the seam column by column, so a mouth that climbs or
    domes is opened along its own line instead of along a ruler.
    """
    if spec is None or amount <= 0.004:
        return base
    x0, x1, ys, band, max_drop = spec
    seam = _seam(x0, x1, ys)
    drop = _taper(x1 - x0) * amount * max_drop          # (w,)

    top = int(np.floor(seam.min()))
    bot = int(np.ceil(seam.max())) + band + 1
    top, bot = max(top, 0), min(bot, base.shape[0])
    win = base[top:bot, x0:x1].astype(np.float32)       # (hw, w, 3)
    hw, w = win.shape[0], win.shape[1]

    off = (seam - top)[None, :]                          # seam, window-local
    rows = np.arange(hw, dtype=np.float32)[:, None]
    local = rows - off                                   # row within the band

    inside = (local >= 0) & (local < band)
    gap = inside & (local < drop[None, :])

    denom = np.maximum(band - drop[None, :], 1.0)
    src = (local - drop[None, :]) * (band / denom) + off
    src_i = np.clip(np.rint(src), 0, hw - 1).astype(np.int32)
    cols = np.arange(w)[None, :]
    moved = win[src_i, cols]

    shade = np.clip((drop[None, :] - local) / np.maximum(drop[None, :], 1.0), 0, 1)
    dark = win * (1.0 - 0.85 * shade[..., None])

    out_win = np.where(gap[..., None], dark,
                       np.where(inside[..., None], moved, win))
    out = base.copy()
    out[top:bot, x0:x1] = np.clip(out_win, 0, 255).astype(np.uint8)
    return out


def animate(still: str, wav: str, seconds: float, character: str, out_mp4: str,
            zoom_to: float = 1.045, talk: bool = True) -> str:
    """Render the shot: mouth on the audio, smoke adrift, slow push in.

    `talk` is False on a cutaway -- the character is on screen while
    someone else speaks, so their mouth stays shut while their smoke,
    which answers to physics rather than to dialogue, keeps moving."""
    img = Image.open(still).convert("RGB").resize((W, H), Image.LANCZOS)
    base = np.asarray(img)
    n = max(1, int(round(seconds * FPS)))
    amp = envelope(wav, n)
    spec = MOUTHS.get(character) if talk else None
    smoke = SMOKE.get(character)

    p = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18",
         "-pix_fmt", "yuv420p", out_mp4], stdin=subprocess.PIPE)

    for i in range(n):
        frame = open_mouth(base, spec, float(amp[i]))
        if smoke is not None:
            frame = drift_smoke(frame, smoke, i / FPS)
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


def _feather(n: int, edge: int) -> np.ndarray:
    """1 in the middle, easing to 0 over `edge` samples at each end, so a
    warped region has no seam against the untouched pixels around it."""
    m = np.ones(n, dtype=np.float32)
    e = max(1, min(edge, n // 2))
    ramp = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, e, dtype=np.float32))
    m[:e] = ramp
    m[-e:] = ramp[::-1]
    return m


def drift_smoke(base: np.ndarray, spec, t: float) -> np.ndarray:
    """Sway the plume. Horizontal displacement only, growing with height."""
    if spec is None:
        return base
    x0, x1, y_top, y_base, max_amp, period = spec
    out = base.copy()
    region = base[y_top:y_base, x0:x1].astype(np.float32)
    rh, rw = region.shape[:2]

    # height 0 at the slot, 1 at the top of the plume
    y = np.arange(rh, dtype=np.float32)[:, None]
    h = 1.0 - (y / max(rh - 1, 1))
    amp = max_amp * (h ** 1.4)

    # phase lags with height, so the wave travels upward instead of wagging
    ph = 2 * np.pi * (t / period) - 2.2 * np.pi * h
    dx = amp * np.sin(ph) + 0.45 * amp * np.sin(ph * 0.47 + 1.1)

    cols = np.arange(rw, dtype=np.float32)[None, :]
    src = np.clip(cols + dx, 0, rw - 1.001)
    i0 = src.astype(np.int32)
    frac = (src - i0)[..., None]
    rows = np.arange(rh)[:, None]
    warped = region[rows, i0] * (1 - frac) + region[rows, i0 + 1] * frac

    mask = (_feather(rw, 60)[None, :] * _feather(rh, 50)[:, None])[..., None]
    blended = region * (1 - mask) + warped * mask
    out[y_top:y_base, x0:x1] = np.clip(blended, 0, 255).astype(np.uint8)
    return out
