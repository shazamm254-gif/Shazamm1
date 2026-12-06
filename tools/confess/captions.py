#!/usr/bin/env python3
"""Word-synced captions for Confess episodes.

The first cut put one static caption on each beat, which was wrong twice
over. It left three of five beats with no caption at all, and on the beat
that mattered it printed the punchline -- TOAST. -- four seconds before
the line reached it. A caption that arrives early does not just fail to
help; it spends the joke before the voice gets there.

So captions are built per word. edge-tts advertises a WordBoundary event
stream that would give exact timings, but this build emits none for any
voice tried, with or without rate and pitch, so the timings are measured
from the rendered audio instead, with the aligner written for Dreadline:
energy envelope, runs of actual speech, then words laid across those runs
by syllable count, because "purpose" takes longer to say than "on".

That inference is much safer here than it was on a long human read. Each
beat is its own file, so its start and end are known rather than found;
the text is known exactly; and the span is four seconds, not forty, so
there is nowhere for an error to accumulate to.

Three words on screen at a time, the spoken one lit. Groups break at
punctuation, so a line never splits across a full stop.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BRIDGE = ROOT / "tools" / "shortscaptioner_bridge"
if str(BRIDGE) not in sys.path:
    sys.path.insert(0, str(BRIDGE))

from align_from_splices import envelope, lay_words, speech_runs  # noqa: E402

# 1080x1920. The bottom 320px is Shorts interface, so the caption sits
# clear of it rather than under the title strip and the Subscribe button.
PLAY_W, PLAY_H = 1080, 1920
MARGIN_V = 380

FONT = "Roboto Condensed"
SIZE = 108
IDLE = "&HFFFFFF&"          # white. \\c takes 6 hex digits, BGR order:
LIVE = "&H46C8F0&"          # warm amber for the word being spoken.
                            # Eight digits here (an AABBGGRR value) is what
                            # \\1c takes, not \\c, and libass spilled the
                            # extra pair into the line as stray glyphs.
OUTLINE = "&H000000&"
MAX_PER_LINE = 3


def ass_time(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def word_times(wav: str, text: str, t0: float = 0.0) -> list[tuple[str, float, float]]:
    """Per-word (word, start, end) for one beat's audio, offset by t0."""
    words = [w for w in re.split(r"\s+", text.strip()) if w]
    if not words:
        return []
    db, hop, total = envelope(wav)
    try:
        runs = speech_runs(db, hop)
    except (IndexError, ValueError):
        runs = []
    if not runs:
        # Silence, or nothing the detector would call speech: spread evenly
        # rather than drop the captions for this beat.
        step = total / len(words)
        return [(w, t0 + i * step, t0 + (i + 1) * step)
                for i, w in enumerate(words)]

    laid = lay_words(words, [tuple(r) for r in runs])
    out = []
    for w in laid:
        out.append((w["text"], t0 + w["start"], t0 + w["end"]))
    # never let a word run past the beat
    return [(w, s, min(e, t0 + total)) for w, s, e in out]


def chunk(words: list[tuple[str, float, float]]) -> list[list]:
    """Group into lines of at most MAX_PER_LINE, breaking after punctuation
    so a sentence end never sits mid-line."""
    lines, cur = [], []
    for item in words:
        cur.append(item)
        ends_clause = re.search(r"[.!?,;:]$", item[0])
        if len(cur) >= MAX_PER_LINE or ends_clause:
            lines.append(cur)
            cur = []
    if cur:
        lines.append(cur)
    return lines


def build_ass(all_words: list[tuple[str, float, float]], out_path: str) -> str:
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {PLAY_W}
PlayResY: {PLAY_H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{FONT},{SIZE},&H00FFFFFF,&H00000000,&HA0000000,-1,0,0,0,100,100,0.5,0,1,6,4,2,70,70,{MARGIN_V},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = chunk(all_words)
    rows = []
    for li, line in enumerate(lines):
        # A line stays on screen until the next one replaces it. Timing each
        # event to its own word's end instead leaves a hole between words --
        # at 25fps even a 20ms hole is a visible blink, and the hole between
        # two lines is long enough to read as the caption falling out.
        nxt = lines[li + 1][0][1] if li + 1 < len(lines) else line[-1][2] + 0.45
        for i, (_, ws, _) in enumerate(line):
            parts = []
            for j, (w, _, _) in enumerate(line):
                txt = w.upper().replace("{", "").replace("}", "")
                if j == i:
                    parts.append(r"{\c" + LIVE + r"\fscx108\fscy108}" + txt
                                 + r"{\c" + IDLE + r"\fscx100\fscy100}")
                else:
                    parts.append(txt)
            start = line[0][1] if i == 0 else ws
            end = line[i + 1][1] if i + 1 < len(line) else nxt
            if end <= start:
                end = start + 0.08
            rows.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},"
                        f"Cap,,0,0,0,,{' '.join(parts)}")
    Path(out_path).write_text(head + "\n".join(rows) + "\n")
    return out_path


def burn(video: str, ass: str, out: str) -> str:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", video,
                    "-vf", f"subtitles={ass}:fontsdir=/usr/share/fonts",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "19",
                    "-pix_fmt", "yuv420p", "-c:a", "copy", out], check=True)
    return out
