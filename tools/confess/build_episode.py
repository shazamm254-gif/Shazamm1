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

import vo as vocut  # noqa: E402

import captions as cap  # noqa: E402
import liven as lv  # noqa: E402

CAST = {
    "crisp":    ("en-GB-SoniaNeural",       "-8%",  "-8Hz"),
    "frank":    ("en-US-ChristopherNeural", "-14%", "-18Hz"),
    "spin":     ("en-US-AndrewNeural",      "-12%", "-12Hz"),
    "beeper":   ("en-US-AnaNeural",         "+22%", "+30Hz"),
    "mike":     ("en-US-RogerNeural",       "+18%", "+12Hz"),
    "airfryer": ("en-US-AvaNeural",         "-8%",  "-2Hz"),
    # Not a character: the documentary narrator for the history channel,
    # measured and unhurried. Has no mouth line, so the builder renders
    # its shots through the plain Ken Burns path, which is what a film of
    # photographs wants anyway.
    "narrator": ("en-US-AndrewNeural",      "-5%",  "+0Hz"),
    # Heavier than the history narrator: this one is over an action cut,
    # and Andrew's warmth reads as the wrong genre against lightning.
    "announcer": ("en-US-ChristopherNeural", "-4%",  "-4Hz"),

    # Cats Confess. Spread for separability in the first second with the
    # sound low, same as the appliances: two male registers set apart, an
    # aristocrat, a child voice, and the dog the only warm thing in it.
    "mango":    ("en-US-RogerNeural",       "+12%", "+8Hz"),
    "duchess":  ("en-US-AriaNeural",        "-12%", "-14Hz"),
    "vincent":  ("en-US-ChristopherNeural", "-8%",  "-6Hz"),
    "biscuit":  ("en-US-AnaNeural",         "+25%", "+30Hz"),
    "terrence": ("en-US-AndrewNeural",      "-10%", "-14Hz"),
    "dog":      ("en-US-BrianNeural",       "+6%",  "+0Hz"),
}

CAST_DIR = ROOT / "output" / "confess" / "cast"


def still(name: str, cast_dir: Path | None = None) -> str:
    d = cast_dir or CAST_DIR
    for ext in (".webp", ".jpg", ".png"):
        p = d / f"{name}{ext}"
        if p.exists():
            return str(p)
    raise SystemExit(f"no still for {name!r} in {d}")


# Gentle compression ahead of loudnorm. Voices here differ in crest
# factor more than in level: Mike is pushed +18% rate and +12Hz, which
# makes him peaky, and he sat at -17.5 LUFS while already touching the
# -2 dBTP ceiling -- no amount of gain lifts that. Ratio 4 at -24dB takes
# him to -15.0. Ratio 5 made it WORSE, -15.5: flatten the peaks far
# enough and loudnorm has nothing left to find.
VOICE_CHAIN = ("acompressor=threshold=-24dB:ratio=4:attack=5:release=130:"
               "makeup=5,alimiter=limit=0.79,")


def normalise(src: str, dst: str, target: float = -14.0) -> str:
    """Measure, then correct. loudnorm in one pass only approaches the
    target; fed its own measurements it lands on it."""
    import json as _json
    import re as _re
    probe = subprocess.run(
        ["ffmpeg", "-nostats", "-v", "info", "-i", src, "-af",
         VOICE_CHAIN + f"loudnorm=I={target}:TP=-2.0:LRA=11:print_format=json",
         "-f", "null", "-"], capture_output=True, text=True).stderr
    m = _re.search(r"\{[^{}]*input_i[^{}]*\}", probe, _re.S)
    if not m:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-af",
                        VOICE_CHAIN + f"loudnorm=I={target}:TP=-2.0:LRA=11",
                        "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", dst],
                       check=True)
        return dst
    d = _json.loads(m.group(0))
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", src, "-af",
         VOICE_CHAIN + f"loudnorm=I={target}:TP=-2.0:LRA=11:"
         f"measured_I={d['input_i']}:measured_TP={d['input_tp']}:"
         f"measured_LRA={d['input_lra']}:measured_thresh={d['input_thresh']}:"
         f"offset={d['target_offset']}:linear=true",
         "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", dst], check=True)
    return dst


def build(spec_path: str) -> dict:
    spec = json.loads(Path(spec_path).read_text())
    cfg = Config()
    # A spec may name its own image folder and output root, so a second
    # channel reuses this builder instead of forking it.
    cast_dir = Path(spec["cast_dir"]) if spec.get("cast_dir") else None
    out_dir = ROOT / spec.get("out_root", "output/confess") / spec["slug"]
    build_dir = out_dir / "_build"
    build_dir.mkdir(parents=True, exist_ok=True)

    # A real voice instead of the cast, when one has been recorded. The
    # beats are then cut from the read rather than spoken into existence,
    # which means the picture lengths come from a measurement of what the
    # reader actually did -- including the pauses, so nothing is padded on
    # top of them here. CAST is still consulted for `who`, and ignored.
    supplied = None
    if spec.get("voiceover"):
        vp = Path(spec["voiceover"])
        if not vp.is_absolute():
            vp = ROOT / vp
        if not vp.exists():
            raise SystemExit(f"no voiceover at {vp}")
        print(f"  voiceover: {vp}")
        supplied = vocut.beat_audio(str(vp), spec["beats"], build_dir,
                                    pause=spec.get("vo_pause"))

    parts, durations, segs = [], [], []
    words, clock = [], 0.0
    for i, b in enumerate(spec["beats"]):
        who = b.get("who", spec["character"])
        shot = b.get("shot", who)          # who is on screen, if not the speaker
        voice, rate, pitch = CAST[who]

        if supplied:
            pad = supplied[i]
        else:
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
        fit_image_to_canvas(still(shot, cast_dir), fitted, cfg.WIDTH, cfg.HEIGHT,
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
        if b.get("caption", True):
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

    # Two passes, because one cannot hit the target and these are binged.
    # Single-pass loudnorm landed the five episodes between -13.9 and
    # -17.5 LUFS: a 3.6 dB jump between one episode and the next, which a
    # viewer hears as the next one being broken.
    narr = normalise(narr, str(build_dir / "narr_n.wav"))

    out = out_dir / "final.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", silent, "-i", narr,
                    "-map", "0:v", "-map", "1:a",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "19",
                    "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                    "-shortest", "-movflags", "+faststart", str(out)], check=True)

    total = round(sum(durations), 2)
    print(f"\n{out}  {total}s")
    return {"out": str(out), "seconds": total}


if __name__ == "__main__":
    build(sys.argv[1])
