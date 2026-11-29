#!/usr/bin/env python3
"""Build a format card from a Short someone hands over.

The discover path finds videos by searching and reads their numbers from
the API. When the videos arrive from a person instead -- a link, and what
the stats page said -- there is nothing to search and nothing to look up,
but the card is the same artefact and should be built by the same code.

So this only does three things: pull the video id out of whatever shape
the link came in, turn "8.9M" and "1.1K" into integers, and work out the
outlier score. Then it calls the ordinary build_card, which is what makes
a card from here comparable with a card from the search path.

Without a transcript, a card is built from the title and whatever
description is supplied, and records `transcript_source: none`. That is a
thinner card and it says so: beat count and per-beat seconds inferred
from a title are a guess, where the same fields from a transcript are a
reading. If the length and the beat structure are known by watching the
video, pass them in with --beats, and the card records that instead.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import format_card as fc  # noqa: E402

ID_PATTERNS = [
    r"(?:youtube\.com|youtu\.be).*?(?:shorts/|v=|be/|embed/)([A-Za-z0-9_-]{11})",
    r"^([A-Za-z0-9_-]{11})$",
]

SUFFIX = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}


def video_id(s: str) -> str:
    s = s.strip()
    for pat in ID_PATTERNS:
        m = re.search(pat, s)
        if m:
            return m.group(1)
    raise SystemExit(f"could not find a video id in {s!r} -- paste the "
                     f"full Short link, or just the 11-character id")


def count(s: str | int | float) -> int:
    """'8.9M' -> 8900000. Stats pages are read as they are written."""
    if isinstance(s, (int, float)):
        return int(s)
    t = str(s).strip().lower().replace(",", "").replace(" ", "")
    t = re.sub(r"(views?|subscribers?|subs?)$", "", t)
    mult = 1
    if t and t[-1] in SUFFIX:
        mult, t = SUFFIX[t[-1]], t[:-1]
    try:
        return int(round(float(t) * mult))
    except ValueError:
        raise SystemExit(f"could not read {s!r} as a number -- try 8.9M, "
                         f"8900000 or 8,900,000")


def seconds(s: str | int | float) -> float:
    """'0:59' or '59' or '1:18' -> seconds."""
    if isinstance(s, (int, float)):
        return float(s)
    t = str(s).strip()
    if ":" in t:
        parts = [float(p) for p in t.split(":")]
        out = 0.0
        for p in parts:
            out = out * 60 + p
        return out
    return float(t)


def to_video(url: str, title: str, views, subs, length,
             channel: str = "", description: str = "") -> dict:
    v, s = count(views), count(subs)
    return {
        "id": video_id(url),
        "title": title,
        "description": description,
        "channel": channel or "(not supplied)",
        "channel_id": "",
        "views": v,
        "subscribers": s,
        "seconds": seconds(length),
        # Guard the denominator: a tiny channel would otherwise produce a
        # score of several thousand and crowd out every real result.
        "outlier": round(v / max(s, 1000), 2),
        "published": "",
    }


def main():
    import argparse
    p = argparse.ArgumentParser(
        description="Make a format card from a Short you were given.")
    p.add_argument("url", help="Short link, or the 11-character video id")
    p.add_argument("--title", required=True)
    p.add_argument("--views", required=True, help="e.g. 8.9M")
    p.add_argument("--subs", required=True, help="e.g. 1.1M")
    p.add_argument("--length", required=True, help="e.g. 0:59")
    p.add_argument("--channel", default="")
    p.add_argument("--description", default="")
    p.add_argument("--beats", type=int, default=0,
                   help="beat count counted by watching it, if known")
    a = p.parse_args()

    video = to_video(a.url, a.title, a.views, a.subs, a.length,
                     a.channel, a.description)
    text, src = fc.fetch_transcript(video["id"])
    card = fc.build_card(video, text, src)

    if a.beats and src == "none":
        card["beat_count"] = a.beats
        per = round(card["total_seconds"] / a.beats, 2)
        card["beats"] = [{"text": "", "words": 0, "seconds": per}
                         for _ in range(a.beats)]
        card["transcript_source"] = "none (beat count counted by eye)"

    path = fc.save(card)
    print(f"  {card['video_id']}  outlier {card['outlier_score']}x  "
          f"hook={card['hook_type']}  beats={card['beat_count']}  "
          f"{card['total_seconds']}s  end={card['ending_type']}  "
          f"transcript={card['transcript_source']}")
    print(f"  -> {path}")
    if card["transcript_source"].startswith("none"):
        print("  NOTE: no transcript, so the beat shape is inferred from the "
              "title. Drop the spoken words into "
              f"data/transcripts/{card['video_id']}.txt and run this again "
              "for a card built on what was actually said.")
    print(json.dumps({"card": str(path)}, indent=2))


if __name__ == "__main__":
    main()
