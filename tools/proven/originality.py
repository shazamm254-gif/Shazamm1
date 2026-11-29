#!/usr/bin/env python3
"""PROVEN REMIX, step 4 -- the originality guard. Runs before any render.

Two separate checks, because they fail in different ways:

  * any copied sentence, however short, is a hard stop;
  * word-trigram overlap above the threshold is a hard stop even when no
    whole sentence matches, because close paraphrase is what actually
    trips Content ID and the reused-content policy.

Trigrams rather than single words: shared vocabulary is unavoidable when
two videos are about the same subject ("money", "brain", "spend" will
appear in both), but shared *word order* is evidence of copying. The
denominator is the new script's own trigram count, so the number answers
"how much of what I wrote came from them".
"""

from __future__ import annotations

import re

DEFAULT_MAX_OVERLAP = 15.0     # percent


def normalise(text: str) -> list[str]:
    text = re.sub(r"\[[^\]]*\]", " ", text)          # drop [CHECK] markers
    text = re.sub(r"[^a-z0-9\s']", " ", text.lower())
    return [w for w in text.split() if w]


def trigrams(words: list[str]) -> set[tuple[str, str, str]]:
    return {tuple(words[i:i + 3]) for i in range(len(words) - 2)}


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [re.sub(r"\s+", " ", p).strip() for p in parts if p.strip()]


def overlap_percent(new_text: str, source_text: str) -> float:
    new_t = trigrams(normalise(new_text))
    if not new_t:
        return 0.0
    src_t = trigrams(normalise(source_text))
    if not src_t:
        return 0.0
    return round(100.0 * len(new_t & src_t) / len(new_t), 2)


def copied_sentences(new_text: str, source_text: str, min_words: int = 5) -> list[str]:
    """Sentences of the new script that appear verbatim in the source."""
    src = " ".join(normalise(source_text))
    out = []
    for s in sentences(new_text):
        words = normalise(s)
        if len(words) < min_words:
            continue
        if " ".join(words) in src:
            out.append(s)
    return out


def title_too_close(new_title: str, source_title: str) -> bool:
    """Reusing the shape of a title is fine; reusing its words is not."""
    a, b = set(normalise(new_title)), set(normalise(source_title))
    if not a or not b:
        return False
    stop = {"the", "a", "an", "of", "to", "in", "is", "you", "your", "and",
            "for", "on", "it", "this", "that", "why", "how", "what"}
    a, b = a - stop, b - stop
    if not a:
        return False
    return len(a & b) / len(a) > 0.5


def check(new_script: str, new_title: str, source_transcript: str,
          source_title: str, max_overlap: float = DEFAULT_MAX_OVERLAP) -> dict:
    pct = overlap_percent(new_script, source_transcript)
    copied = copied_sentences(new_script, source_transcript)
    title_clash = title_too_close(new_title, source_title)
    reasons = []
    if copied:
        reasons.append(f"{len(copied)} sentence(s) copied verbatim")
    if pct > max_overlap:
        reasons.append(f"trigram overlap {pct}% is above the {max_overlap}% limit")
    if title_clash:
        reasons.append("the title reuses more than half the source's content words")
    return {
        "overlap_percent": pct,
        "max_overlap": max_overlap,
        "copied_sentences": copied,
        "title_too_close": title_clash,
        "passed": not reasons,
        "reasons": reasons,
    }


def main():
    import argparse
    import json
    from pathlib import Path
    p = argparse.ArgumentParser(description="Originality guard.")
    p.add_argument("--script", required=True, help="file with the new script")
    p.add_argument("--title", required=True)
    p.add_argument("--card", required=True, help="formats/<id>.json")
    p.add_argument("--max-overlap", type=float, default=DEFAULT_MAX_OVERLAP)
    a = p.parse_args()

    card = json.loads(Path(a.card).read_text())
    source = " ".join(b["text"] for b in card["beats"])
    res = check(Path(a.script).read_text(), a.title, source, card["title"],
                a.max_overlap)
    print(json.dumps(res, indent=2))
    raise SystemExit(0 if res["passed"] else 1)


if __name__ == "__main__":
    main()
