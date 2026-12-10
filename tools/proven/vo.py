#!/usr/bin/env python3
"""Cut the pictures to a voiceover that already exists.

PROVEN REMIX normally speaks each beat with edge-tts and measures what
comes back, so every image is held for exactly as long as its own line
takes. When the read is recorded by a person instead, that measurement
has to come from the recording, and there are two quite different cases:

  one file per beat   nothing to work out. Each file IS the beat, so its
                      length is the beat's length, measured not guessed.
                      This is the reliable path and the one to prefer.

  one file, whole read   the boundaries are somewhere inside it and have
                      to be found. That is a real inference, so it can be
                      wrong, and this module is built to say so rather
                      than return a plausible-looking answer.

The finding reuses the aligner written for Dreadline rather than a second
copy of the same idea: measure the energy envelope, find the runs of
actual speech and the gaps between them, then assign consecutive runs to
beats with a dynamic program whose cost is each beat's speaking rate
against the reader's own average rate, as a ratio. Scale-invariant on
purpose -- scored in seconds, a spare second is always cheapest to dump
on the shortest line, which is exactly where it is least likely to go.
Absorbed pauses are charged too, because a line that swallows a pause
longer than its neighbours is reading the waveform backwards.

One simplification over the sentence-level aligner: a beat is treated as
a single unit, however many sentences it holds. The question here is only
where one picture gives way to the next, and there are five or six of
those in a Short rather than twenty. Fewer joins to get right, over spans
the reader marks clearly, is a much easier problem than word timing -- so
when this refuses, the refusal is worth taking seriously.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BRIDGE = Path(__file__).resolve().parents[1] / "shortscaptioner_bridge"
if str(BRIDGE) not in sys.path:
    sys.path.insert(0, str(BRIDGE))

from align_from_splices import (PACE_HI, PACE_LO, assign,  # noqa: E402
                                envelope, stable_runs, syllables)

AUDIO_SUFFIXES = (".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus")


class CannotAlign(Exception):
    """The read and the script do not line up well enough to cut to.

    Raised instead of returning a best guess: a wrong boundary puts the
    picture on the wrong words for the whole beat, which is worse than a
    build that stops and says what it could not do.
    """


def normalise(src: str, dst: str) -> str:
    """One rate, one channel, 16-bit PCM, so every later measurement and
    the concat agree. Whatever the phone recorded in, this is what the
    rest of the pipeline sees."""
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src,
                    "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", dst],
                   check=True)
    return dst


def collect(path: str) -> list[str]:
    """Audio files under `path`, in sorted order, or the single file."""
    p = Path(path)
    if p.is_file():
        return [str(p)]
    files = sorted(f for f in p.iterdir()
                   if f.suffix.lower() in AUDIO_SUFFIXES)
    if not files:
        raise CannotAlign(f"no audio files in {path}")
    return [str(f) for f in files]


def per_beat(files: list[str], n_beats: int, build: Path) -> list[tuple]:
    """One file per beat: measure each, no inference anywhere."""
    if len(files) != n_beats:
        raise CannotAlign(
            f"{len(files)} audio files for {n_beats} beats. One file per "
            f"beat, named so they sort in beat order, or one single file "
            f"of the whole read."
        )
    out, t = [], 0.0
    for i, f in enumerate(files):
        norm = str(build / f"vo_{i:02d}.wav")
        normalise(f, norm)
        d = float(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", norm],
            capture_output=True, text=True, check=True).stdout.strip())
        out.append((norm, t, t + d, d))
        t += d
    return out


def split_single(audio: str, beats: list[dict], build: Path,
                 pause: float | None = None) -> list[tuple]:
    """Find the beat boundaries inside one continuous read."""
    norm = normalise(audio, str(build / "vo_full.wav"))
    db, hop, total = envelope(norm)

    if pause is not None:
        from align_from_splices import speech_runs
        runs = speech_runs(db, hop, below=35.0)
        thr_note = f"fixed pause {pause}s"
    else:
        count, thr, runs, spread = stable_runs(db, hop, min_count=len(beats))
        thr_note = (f"{count} speech runs, stable across the widest band of "
                    f"thresholds (chose {thr:.2f}); counts seen: "
                    f"{dict(sorted(spread.items()))}")

    print(f"    read is {total:.2f}s; {thr_note}")

    if len(runs) < len(beats):
        raise CannotAlign(
            f"the read has {len(runs)} separable stretches of speech but the "
            f"script has {len(beats)} beats. There is no pause to cut on "
            f"between every pair of beats. Record one file per beat, or "
            f"leave a clear breath between beats in a single take."
        )

    texts = [b["text"] for b in beats]
    cuts = assign(texts, runs, band=True)
    if cuts is None:
        # Score it again without the band purely so the refusal can say
        # which beat is impossible and by how much, rather than just no.
        loose = assign(texts, runs, band=False)
        detail = ""
        if loose:
            rows = []
            for t, (k, j) in zip(texts, loose):
                dur = runs[j - 1][1] - runs[k][0]
                syl = max(sum(syllables(w) for w in t.split()), 1)
                rows.append(f"      {dur / syl:.3f} s/syl  {t[:46]}")
            detail = ("\n    best fit ignoring the limits "
                      f"({PACE_LO}-{PACE_HI} s/syllable):\n" + "\n".join(rows))
        raise CannotAlign(
            "no way of splitting this read puts every beat at a speaking "
            "rate a person can actually produce. Either the recording is "
            "not this script, or a beat was read in a different order."
            + detail
        )

    spans, pace = [], []
    for t, (k, j) in zip(texts, cuts):
        start, end = runs[k][0], runs[j - 1][1]
        spans.append((start, end))
        syl = max(sum(syllables(w) for w in t.split()), 1)
        pace.append((end - start) / syl)

    # Hand each boundary the silence that follows it, so no audio is
    # dropped and the beat lengths still add up to the whole read.
    out = []
    for i, (start, end) in enumerate(spans):
        a = 0.0 if i == 0 else out[-1][2]
        b = total if i == len(spans) - 1 else spans[i + 1][0]
        out.append((norm, a, b, b - a))
        print(f"    beat {i + 1}/{len(beats)}  {b - a:5.2f}s  "
              f"{pace[i]:.3f} s/syl  {beats[i]['text'][:40]}")
    return out


def beat_audio(vo_path: str, beats: list[dict], build: Path,
               pause: float | None = None) -> list[str]:
    """Return one normalised wav per beat, cut from the supplied read.

    The returned files are what the renderer measures and concatenates, so
    whichever path produced them, everything downstream is identical to
    the synthesised case.
    """
    build.mkdir(parents=True, exist_ok=True)
    files = collect(vo_path)

    if len(files) > 1:
        print(f"    {len(files)} files supplied -- one per beat, measured directly")
        pieces = per_beat(files, len(beats), build)
        return [p[0] for p in pieces]

    print("    one file supplied -- finding the beat boundaries in the read")
    pieces = split_single(files[0], beats, build, pause)
    out = []
    for i, (src, a, b, _) in enumerate(pieces):
        cut = str(build / f"vo_cut_{i:02d}.wav")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src,
                        "-ss", f"{a:.3f}", "-to", f"{b:.3f}",
                        "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", cut],
                       check=True)
        out.append(cut)
    return out
