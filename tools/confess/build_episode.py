#!/usr/bin/env python3
"""Build one episode of Household Objects Confess.

An episode is a handful of lines spoken by one character, over that
character's single hero still, with one cut away to whoever they are
talking about. Nothing here regenerates art: the cast stills in
output/confess/cast/ are the whole visual budget for the series, which is
what keeps a face identical in episode 1 and episode 40.

Per-beat voices, because the cast is the point. CAST holds each
character's voice and the rate and pitch that push it off its default;
a beat names a character and gets that voice, so a cross-talk line (the
last beat of episode 10, where Crisp answers the air fryer) is just a
beat with a different name on it.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "proven"))
sys.path.insert(0, str(ROOT / "tools" / "render_pipeline"))

from pipeline.assemble import (concat_segments, ffprobe_duration,  # noqa: E402
                               fit_image_to_canvas, ken_burns_segment)
from pipeline.config import Config  # noqa: E402
from voice import EdgeTTSProvider  # noqa: E402

import captions as cap  # noqa: E402
import liven as lv  # noqa: E402

CAST = {
    "crisp":    ("en-GB-SoniaNeural",       "-8%",  "-8Hz"),
    "frank":    ("en-US-ChristopherNeural", "-14%", "-18Hz"),
    "spin":     ("en-US-AndrewNeural",      "-12%", "-12Hz"),
    "beeper":   ("en-US-AnaNeural",         "+22%", "+30Hz"),
    "mike":     ("en-US-RogerNeural",       "+18%", "+12Hz"),
    "airfryer": ("en-US-AvaNeural",         "-8%",  "-2Hz"),
}

CAST_DIR = ROOT / "output" / "confess" / "cast"


def still(name: str) -> str:
    for ext in (".webp", ".jpg", ".png"):
        p = CAST_DIR / f"{name}{ext}"
        if p.exists():
            return str(p)
    raise SystemExit(f"no hero still for {name!r} in {CAST_DIR}")


def build(spec_path: str) -> dict:
    spec = json.loads(Path(spec_path).read_text())
    cfg = Config()
    out_dir = ROOT / "output" / "confess" / spec["slug"]
    build_dir = out_dir / "_build"
    build_dir.mkdir(parents=True, exist_ok=True)

    parts, durations, segs = [], [], []
    words, clock = [], 0.0
    for i, b in enumerate(spec["beats"]):
        who = b.get("who", spec["character"])
        shot = b.get("shot", who)          # who is on screen, if not the speaker
        voice, rate, pitch = CAST[who]

        wav = str(build_dir / f"a{i}.wav")
        EdgeTTSProvider(voice, rate, pitch).synthesize(b["text"], wav)
        # a short tail so lines do not run into each other
        pad = str(build_dir / f"a{i}p.wav")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", wav,
                        "-af", f"apad=pad_dur={b.get('pause', 0.35)}",
                        "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", pad],
                       check=True)
        d = ffprobe_duration(pad)
        parts.append(pad)
        durations.append(d)

        fitted = str(build_dir / f"f{i}.png")
        fit_image_to_canvas(still(shot), fitted, cfg.WIDTH, cfg.HEIGHT,
                            mode=getattr(cfg, "FIT_MODE", "cover"))
        kb = str(build_dir / f"k{i}.mp4")
        # The speaker's mouth moves on their own audio. A cutaway does not:
        # on beat 3 Crisp is still talking while we look at the air fryer,
        # and an air fryer that mouthed along would give away that it can.
        if lv.MOUTHS.get(shot) or lv.SMOKE.get(shot):
            lv.animate(fitted, pad, d, shot, kb, talk=(shot == who))
        else:
            ken_burns_segment(fitted, d, kb, cfg,
                              motion=b.get("motion", "static_drift"),
                              build_dir=str(build_dir), tag=f"k{i}")

        # Captions are word-synced across the whole episode, burned in one
        # pass at the end, so a beat contributes its words and their times
        # rather than a card of its own.
        words.extend(cap.word_times(pad, b["text"], t0=clock))
        clock += d
        segs.append(kb)
        print(f"  {i+1}/{len(spec['beats'])}  {who:<9} {d:5.2f}s  {b['text'][:46]}")

    lst = build_dir / "a.txt"
    lst.write_text("".join(f"file '{Path(p).resolve()}'\n" for p in parts))
    narr = str(build_dir / "narr.wav")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-ar", "48000", "-ac", "1",
                    "-c:a", "pcm_s16le", narr], check=True)

    silent = str(build_dir / "v.mp4")
    concat_segments(segs, silent, str(build_dir / "v.txt"))

    if words and spec.get("captions", True):
        ass = cap.build_ass(words, str(build_dir / "caps.ass"))
        capped = str(build_dir / "vcap.mp4")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", silent,
                        "-vf", f"subtitles={ass}:fontsdir=/usr/share/fonts",
                        "-c:v", "libx264", "-preset", "medium", "-crf", "19",
                        "-pix_fmt", "yuv420p", "-an", capped], check=True)
        silent = capped
        print(f"  captions: {len(words)} words synced")

    out = out_dir / "final.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", silent, "-i", narr,
                    "-map", "0:v", "-map", "1:a",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "19",
                    "-pix_fmt", "yuv420p",
                    "-af", "loudnorm=I=-14:TP=-2.0:LRA=11",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                    "-shortest", "-movflags", "+faststart", str(out)], check=True)

    total = round(sum(durations), 2)
    print(f"\n{out}  {total}s")
    return {"out": str(out), "seconds": total}


if __name__ == "__main__":
    build(sys.argv[1])
