#!/usr/bin/env python3
"""PROVEN REMIX, step 3 (render) -- one image per beat, held for exactly
that beat's own spoken length.

The existing assemble_video() voices the whole script in one pass and then
divides the runtime between images by their declared *weight*. That is a
good default and is left exactly as it is. This path is different on
purpose: every beat is voiced on its own, its real duration is measured
from the rendered audio, and its image is held for that measured length.
A beat that runs long therefore holds its own image longer instead of
pushing the picture out of sync with the voice, which is what a
proportional split does as soon as one beat over- or under-runs.

Everything else is borrowed from the existing pipeline rather than
reimplemented: the Ken Burns move, the canvas fit, the caption renderer,
the concat and the loudness pass all come from pipeline.assemble.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

PIPE = Path(__file__).resolve().parents[1] / "render_pipeline"
if str(PIPE) not in sys.path:
    sys.path.insert(0, str(PIPE))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from pipeline.assemble import (concat_segments, ffprobe_duration,  # noqa: E402
                               fit_image_to_canvas, ken_burns_segment,
                               overlay_caption, render_caption_png)
from pipeline.config import Config  # noqa: E402

MOTIONS = ["push_in", "pull_out", "pan_right_left", "push_in",
           "pan_left_right", "pull_out"]


def concat_audio(parts: list[str], out_path: str) -> str:
    listing = Path(out_path).with_suffix(".txt")
    listing.write_text("".join(f"file '{os.path.abspath(p)}'\n" for p in parts))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                    "-i", str(listing), "-ar", "48000", "-ac", "1",
                    "-c:a", "pcm_s16le", out_path], check=True)
    return out_path


def render(beats: list[dict], images: list[str], out_path: str,
           tts, build_dir: str, config: Config | None = None,
           captions: bool = True, voiceover: str | None = None,
           pause: float | None = None) -> dict:
    """beats: [{"text": ..., "caption": ...}], images: one path per beat.

    With `voiceover`, a recorded read is used instead of synthesising one:
    either a folder of one file per beat, or a single file of the whole
    read whose beat boundaries are found by vo.split_single. Either way
    the result is one audio file per beat, measured, so the rest of this
    function does not care which produced it -- the image is held for the
    beat's real length in both cases.
    """
    cfg = config or Config()
    build = Path(build_dir)
    build.mkdir(parents=True, exist_ok=True)
    if len(images) != len(beats):
        raise ValueError(f"{len(beats)} beats but {len(images)} images -- "
                         f"this mode needs exactly one image per beat")

    if voiceover:
        import vo
        audio_parts = vo.beat_audio(voiceover, beats, build, pause)
        durations = [ffprobe_duration(p) for p in audio_parts]
    else:
        audio_parts, durations = [], []
        for i, b in enumerate(beats):
            wav = str(build / f"beat_{i:02d}.wav")
            tts.synthesize(b["text"], wav)
            # Normalise every beat to the same rate/layout so concat is exact
            norm = str(build / f"beat_{i:02d}_n.wav")
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", wav,
                            "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le",
                            norm], check=True)
            d = ffprobe_duration(norm)
            audio_parts.append(norm)
            durations.append(d)
            print(f"    beat {i + 1}/{len(beats)}  {d:5.2f}s  {b['text'][:44]}")

    narration = concat_audio(audio_parts, str(build / "narration.wav"))
    total = sum(durations)

    segments = []
    for i, (img, dur) in enumerate(zip(images, durations)):
        fitted = str(build / f"fit_{i:02d}.png")
        fit_image_to_canvas(img, fitted, cfg.WIDTH, cfg.HEIGHT,
                            mode=getattr(cfg, "FIT_MODE", "cover"))
        kb = str(build / f"kb_{i:02d}.mp4")
        # A beat may name its own move. A frame whose content is text the
        # viewer has to read wants "hold": any drift resamples every glyph
        # every frame and makes small type crawl.
        ken_burns_segment(fitted, dur, kb, cfg,
                          motion=beats[i].get("motion")
                          or MOTIONS[i % len(MOTIONS)],
                          build_dir=str(build), tag=f"kb_{i:02d}")
        if captions:
            cap_png = str(build / f"cap_{i:02d}.png")
            render_caption_png(beats[i].get("caption") or beats[i]["text"],
                               cap_png, cfg.WIDTH, cfg.HEIGHT, cfg)
            seg = str(build / f"seg_{i:02d}.mp4")
            overlay_caption(kb, cap_png, seg)
        else:
            seg = kb
        segments.append(seg)

    silent = str(build / "concat.mp4")
    concat_segments(segments, silent, str(build / "filelist.txt"))

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", silent, "-i", narration,
                    "-map", "0:v", "-map", "1:a",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "19",
                    "-pix_fmt", "yuv420p",
                    "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                    "-shortest", "-movflags", "+faststart", out_path], check=True)

    return {"out": out_path, "seconds": round(total, 2),
            "beat_seconds": [round(d, 2) for d in durations],
            "voice": f"supplied read ({voiceover})" if voiceover
                     else "edge-tts en-US-GuyNeural"}
