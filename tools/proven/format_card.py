#!/usr/bin/env python3
"""PROVEN REMIX, step 2 -- work out why a Short worked, and write it down.

A format card is the *skeleton* of a video with the content stripped out:
what the hook does, how many beats there are and how long each one runs,
where the payoff lands, how it ends. That is the part worth copying, and
the part that carries no copyright.

Transcripts come from youtube-transcript-api where it is reachable. When
it is not, the card is built from the title and description alone and says
so in `transcript_source`, because a card built from less evidence should
never be mistaken for one built from the words actually spoken.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FORMATS = ROOT / "formats"

HOOK_PATTERNS = [
    ("question",        r"^\s*(why|what|how|when|where|who|did you|do you|can you|is it|are you)\b"),
    ("negation",        r"\b(you'?re doing .* wrong|stop (doing|eating|using)|never (do|eat|use)|don'?t)\b"),
    ("shocking_stat",   r"\b\d[\d,.]*\s*(%|percent|times|x|million|billion|thousand|years|days)\b"),
    ("countdown",       r"\b(top \d|\d things|\d ways|\d reasons|\d signs|number \d)\b"),
    ("pov",             r"^\s*(pov|imagine|picture this|you wake up)\b"),
    ("secret_reveal",   r"\b(nobody tells you|no one talks about|the truth about|secret|hidden)\b"),
    ("direct_address",  r"^\s*(if you|when you|here'?s)\b"),
]

END_PATTERNS = [
    ("loop",       r"\b(which is why|and that'?s why|back to|so next time)\b"),
    ("cliffhanger", r"\b(part \d|follow for|next video|stay tuned|wait for it)\b"),
    ("cta",        r"\b(follow|subscribe|comment|like this|share this|save this|link in bio)\b"),
    ("question_out", r"\?\s*$"),
]


TRANSCRIPTS = ROOT / "data" / "transcripts"


def fetch_transcript(video_id: str) -> tuple[str, str]:
    """Return (text, source). Never raises -- a missing transcript is a
    documented condition, not a failure of the run.

    Three sources, in order of preference and cost:

      1. a file already sitting in data/transcripts/<id>.txt. That is
         where a transcript pulled through the vidIQ MCP gets dropped,
         since MCP tools cannot be called from inside this process;
      2. youtube-transcript-api, which is free but is refused outright
         from datacentre IPs -- YouTube answers the bot wall at
         google.com/sorry rather than the captions;
      3. nothing, in which case the card is built from the title and
         description and says so, so a thin card is never mistaken for a
         card built on the words actually spoken.
    """
    cached = TRANSCRIPTS / f"{video_id}.txt"
    if cached.exists():
        text = re.sub(r"\s+", " ", cached.read_text()).strip()
        if text:
            return text, "vidiq-mcp"

    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        kwargs = {}
        proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
        if proxy:
            try:
                from youtube_transcript_api.proxies import GenericProxyConfig
                kwargs["proxy_config"] = GenericProxyConfig(http_url=proxy,
                                                            https_url=proxy)
            except ImportError:
                pass
        api = YouTubeTranscriptApi(**kwargs)
        try:
            fetched = api.fetch(video_id, languages=["en", "en-US", "en-GB"])
            parts = [s.text for s in fetched]
        except AttributeError:                       # older library layout
            parts = [s["text"] for s in
                     YouTubeTranscriptApi.get_transcript(video_id)]
        text = " ".join(p.strip() for p in parts if p and p.strip())
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            return text, "youtube-transcript-api"
    except Exception as e:                            # noqa: BLE001
        print(f"    no free transcript ({type(e).__name__}) -- "
              f"use the vidIQ transcript tool, or title + description")
    return "", "none"


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text)
    return [p.strip() for p in parts if p.strip()]


def classify(text: str, patterns, default: str) -> str:
    low = text.lower()
    for name, pat in patterns:
        if re.search(pat, low):
            return name
    return default


def build_card(video: dict, transcript: str, source: str) -> dict:
    """Describe the skeleton. Beats are apportioned by word count across
    the measured runtime, which is the best available reading when the
    transcript carries no timings."""
    total = float(video["seconds"])
    body = transcript or f"{video['title']}. {video.get('description', '')[:400]}"
    sents = split_sentences(body) or [video["title"]]

    # Group sentences into 4-7 beats -- the range Shorts of this length
    # actually use. Fewer reads as a monologue, more as a list.
    target = max(4, min(7, round(total / 6)))
    per = max(1, round(len(sents) / target))
    groups = [" ".join(sents[i:i + per]) for i in range(0, len(sents), per)][:target]
    if not groups:
        groups = [video["title"]]

    words = [max(len(g.split()), 1) for g in groups]
    tw = sum(words)
    beats = []
    for g, w in zip(groups, words):
        beats.append({
            "text": g[:300],
            "words": w,
            "seconds": round(total * w / tw, 2),
        })

    hook = groups[0][:200]
    ending = groups[-1][:200]
    wps = round(tw / total, 2) if total else 0.0

    return {
        "video_id": video["id"],
        "source_url": f"https://youtube.com/watch?v={video['id']}",
        "title": video["title"],
        "channel": video["channel"],
        "views": video["views"],
        "subscribers": video["subscribers"],
        "outlier_score": video["outlier"],
        "total_seconds": total,
        "words_per_second": wps,
        "transcript_source": source,
        "hook_line": hook,
        "hook_type": classify(hook, HOOK_PATTERNS, "statement"),
        "beat_count": len(beats),
        "beats": beats,
        "payoff": groups[-2][:200] if len(groups) > 1 else hook,
        "ending_type": classify(ending, END_PATTERNS, "hard_stop"),
        "title_pattern": title_pattern(video["title"]),
        "why_it_went_viral": why(video, hook, len(beats), wps),
    }


def title_pattern(title: str) -> str:
    """Abstract the title into its shape, so the shape can be reused
    without any of the words being reused."""
    t = re.sub(r"#\w+", "", title).strip()
    t = re.sub(r"\b\d[\d,.]*\b", "[NUMBER]", t)
    t = re.sub(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+\b", "[PROPER NOUN]", t)
    return re.sub(r"\s+", " ", t).strip()[:120]


def why(video: dict, hook: str, beats: int, wps: float) -> str:
    bits = []
    if video["outlier"] >= 10:
        bits.append(f"{video['outlier']}x its subscriber count, so the format "
                    f"carried it rather than the audience")
    elif video["outlier"] >= 2:
        bits.append(f"{video['outlier']}x its subscriber count")
    if video["seconds"] <= 35:
        bits.append(f"{int(video['seconds'])}s, short enough to loop before "
                    f"attention breaks")
    if wps >= 2.8:
        bits.append(f"dense delivery at {wps} words/sec -- no dead air to swipe on")
    bits.append(f"{beats} beats, so something changes every "
                f"{video['seconds'] / max(beats, 1):.1f}s")
    return "; ".join(bits)


def save(card: dict) -> Path:
    FORMATS.mkdir(parents=True, exist_ok=True)
    path = FORMATS / f"{card['video_id']}.json"
    path.write_text(json.dumps(card, indent=2))
    return path


def main():
    import argparse
    p = argparse.ArgumentParser(description="Build format cards from discovered Shorts.")
    p.add_argument("--videos", required=True, help="JSON from discover.py --out")
    p.add_argument("--top", type=int, default=5)
    a = p.parse_args()

    rows = json.loads(Path(a.videos).read_text())[:a.top]
    for v in rows:
        print(f"  {v['id']}  {v['title'][:52]}")
        text, src = fetch_transcript(v["id"])
        card = build_card(v, text, src)
        path = save(card)
        print(f"    hook={card['hook_type']}  beats={card['beat_count']}  "
              f"{card['total_seconds']}s  end={card['ending_type']}  "
              f"src={src}  -> {path.name}")


if __name__ == "__main__":
    main()
